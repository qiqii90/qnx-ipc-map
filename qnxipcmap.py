#!/usr/bin/env python3
"""qnx-ipc-map — map and audit the native message-passing topology of a QNX codebase.

QNX systems are not one program; they are a graph of processes wired together
by native message passing: servers register names with name_attach() or
device paths with resmgr_attach(), clients find them with name_open() or
open(), and the actual conversation runs over MsgSend / MsgReceive /
MsgReply on channels. When the wiring is wrong — a client opens a name no
server registered, a server receives but never replies, two servers register
the same global name — the failure shows up on the target, at runtime,
usually as a hang that is painful to debug.

qnx-ipc-map reads the C source of a QNX project on the host, extracts the
message-passing topology, and audits the wiring deterministically:

  map    print the topology: endpoints, clients, edges (text, JSON or DOT)
  audit  run the wiring rules; PASS / WARN / FAIL per finding and a final
         CONNECTED or BROKEN verdict (exit 1 on BROKEN, for CI)

Python 3 standard library only. No installation, no network, no QNX SDK
needed to run the tool itself: it analyzes source that targets QNX 8.0.

The parser is deliberately honest about its limits: it resolves endpoint
names that are string literals or simple #define macros, and reports every
name it could not resolve as an UNRESOLVED finding instead of guessing.
"""

import argparse
import json
import os
import re
import sys

VERSION = "1.0.0"

SOURCE_EXTS = (".c", ".h", ".cc", ".cpp", ".hpp")

# Calls whose presence we count in every file.
COUNTED_CALLS = (
    "ChannelCreate", "ChannelDestroy", "ConnectAttach",
    "MsgSend", "MsgSendPulse", "MsgReceive", "MsgReceivePulse",
    "MsgReply", "MsgError",
)

CALL_RE = re.compile(
    r"\b(name_attach|name_open|resmgr_attach|ChannelCreate|ChannelDestroy|"
    r"ConnectAttach|MsgSend|MsgSendPulse|MsgReceive|MsgReceivePulse|"
    r"MsgReply|MsgError)\s*\(")
DEFINE_STR_RE = re.compile(r'^\s*#\s*define\s+([A-Za-z_]\w*)\s+"((?:[^"\\]|\\.)*)"', re.M)
DEFINE_NUM_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\s+\(?\s*(0x[0-9a-fA-F]+|\d+)\s*\)?\s*$", re.M)
OPEN_RE = re.compile(r'\bopen\s*\(\s*"(/dev/[^"]*)"')
MAIN_RE = re.compile(r"\bint\s+main\s*\(")
PULSE_INIT_RE = re.compile(r"\bSIGEV_PULSE_INIT\s*\(")
SIGEV_CODE_RE = re.compile(r"\.sigev_code\s*=\s*([A-Za-z_]\w*|\d+)")


def strip_comments(text):
    """Remove // and /* */ comments while preserving string/char literals
    and line numbers (comment bytes become spaces, newlines are kept)."""
    out = []
    i, n = 0, len(text)
    state = "code"  # code | str | chr | line | block
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state == "code":
            if c == '"':
                state = "str"; out.append(c)
            elif c == "'":
                state = "chr"; out.append(c)
            elif c == "/" and nxt == "/":
                state = "line"; out.append("  "); i += 1
            elif c == "/" and nxt == "*":
                state = "block"; out.append("  "); i += 1
            else:
                out.append(c)
        elif state == "str":
            out.append(c)
            if c == "\\" and nxt:
                out.append(nxt); i += 1
            elif c == '"':
                state = "code"
        elif state == "chr":
            out.append(c)
            if c == "\\" and nxt:
                out.append(nxt); i += 1
            elif c == "'":
                state = "code"
        elif state == "line":
            if c == "\n":
                state = "code"; out.append(c)
            else:
                out.append(" ")
        elif state == "block":
            if c == "*" and nxt == "/":
                state = "code"; out.append("  "); i += 1
            elif c == "\n":
                out.append(c)
            else:
                out.append(" ")
        i += 1
    return "".join(out)


def split_args(text, start):
    """Given text and the index just after an opening '(', return
    (list_of_arg_strings, index_after_closing_paren)."""
    args, depth, cur = [], 0, []
    i = start
    in_str = in_chr = False
    while i < len(text):
        c = text[i]
        if in_str:
            cur.append(c)
            if c == "\\" and i + 1 < len(text):
                cur.append(text[i + 1]); i += 1
            elif c == '"':
                in_str = False
        elif in_chr:
            cur.append(c)
            if c == "\\" and i + 1 < len(text):
                cur.append(text[i + 1]); i += 1
            elif c == "'":
                in_chr = False
        elif c == '"':
            in_str = True; cur.append(c)
        elif c == "'":
            in_chr = True; cur.append(c)
        elif c == "(":
            depth += 1; cur.append(c)
        elif c == ")":
            if depth == 0:
                args.append("".join(cur).strip())
                return args, i + 1
            depth -= 1; cur.append(c)
        elif c == "," and depth == 0:
            args.append("".join(cur).strip()); cur = []
        else:
            cur.append(c)
        i += 1
    args.append("".join(cur).strip())
    return args, i


def line_of(text, idx):
    return text.count("\n", 0, idx) + 1


class Endpoint:
    def __init__(self, kind, name, file, line):
        self.kind = kind      # "name" (name_attach) or "path" (resmgr_attach)
        self.name = name
        self.file = file
        self.line = line

    def key(self):
        return (self.kind, self.name)

    def label(self):
        return ("name:" if self.kind == "name" else "path:") + self.name

    def to_json(self):
        return {"kind": self.kind, "name": self.name,
                "file": self.file, "line": self.line}


class FileInfo:
    def __init__(self, path):
        self.path = path                # project-relative path
        self.is_process = False         # has main()
        self.registers = []             # Endpoint list
        self.name_opens = []            # (name, line, resolved)
        self.path_opens = []            # (path, line)
        self.unresolved = []            # (call, expr, line)
        self.counts = {c: 0 for c in COUNTED_CALLS}
        self.pulse_codes = []           # (expr, resolved_value_or_None, line)


def resolve_expr(expr, str_defines, num_defines):
    """Resolve an endpoint-name or pulse-code expression.
    Returns (value, True) or (None, False)."""
    expr = expr.strip()
    m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', expr)
    if m:
        return m.group(1), True
    if re.fullmatch(r"[A-Za-z_]\w*", expr):
        if expr in str_defines:
            return str_defines[expr], True
        if expr in num_defines:
            return num_defines[expr], True
    if re.fullmatch(r"0x[0-9a-fA-F]+|\d+", expr):
        return expr, True
    return None, False


def collect_defines(text):
    str_defines = {m.group(1): m.group(2) for m in DEFINE_STR_RE.finditer(text)}
    num_defines = {m.group(1): m.group(2) for m in DEFINE_NUM_RE.finditer(text)}
    return str_defines, num_defines


def parse_file(full_path, rel_path, shared_str=None, shared_num=None):
    with open(full_path, "r", encoding="utf-8", errors="replace") as fh:
        raw = fh.read()
    text = strip_comments(raw)
    info = FileInfo(rel_path)
    info.is_process = bool(MAIN_RE.search(text))

    # Project headers carry the shared endpoint names (#define X "a/b");
    # file-local defines win over the shared table.
    str_defines = dict(shared_str or {})
    num_defines = dict(shared_num or {})
    local_str, local_num = collect_defines(text)
    str_defines.update(local_str)
    num_defines.update(local_num)

    for m in CALL_RE.finditer(text):
        call = m.group(1)
        line = line_of(text, m.start())
        if call in info.counts:
            info.counts[call] += 1
        if call not in ("name_attach", "name_open", "resmgr_attach"):
            continue
        args, _ = split_args(text, m.end())
        if call == "name_attach" and len(args) >= 2:
            value, ok = resolve_expr(args[1], str_defines, num_defines)
            if ok:
                info.registers.append(Endpoint("name", value, rel_path, line))
            else:
                info.unresolved.append((call, args[1], line))
        elif call == "name_open" and len(args) >= 1:
            value, ok = resolve_expr(args[0], str_defines, num_defines)
            if ok:
                info.name_opens.append((value, line))
            else:
                info.unresolved.append((call, args[0], line))
                info.name_opens.append((None, line))
        elif call == "resmgr_attach" and len(args) >= 3:
            value, ok = resolve_expr(args[2], str_defines, num_defines)
            if ok:
                info.registers.append(Endpoint("path", value, rel_path, line))
            else:
                info.unresolved.append((call, args[2], line))

    for m in OPEN_RE.finditer(text):
        info.path_opens.append((m.group(1), line_of(text, m.start())))

    for m in PULSE_INIT_RE.finditer(text):
        args, _ = split_args(text, m.end())
        if len(args) >= 4:
            value, ok = resolve_expr(args[3], str_defines, num_defines)
            info.pulse_codes.append((args[3].strip(), value if ok else None,
                                     line_of(text, m.start())))
    for m in SIGEV_CODE_RE.finditer(text):
        value, ok = resolve_expr(m.group(1), str_defines, num_defines)
        info.pulse_codes.append((m.group(1), value if ok else None,
                                 line_of(text, m.start())))
    return info


def scan_project(root):
    paths = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git",)]
        for fn in sorted(filenames):
            if fn.endswith(SOURCE_EXTS):
                full = os.path.join(dirpath, fn)
                paths.append((full, os.path.relpath(full, root)))
    shared_str, shared_num = {}, {}
    for full, rel in paths:
        if rel.endswith((".h", ".hpp")):
            with open(full, "r", encoding="utf-8", errors="replace") as fh:
                s, n = collect_defines(strip_comments(fh.read()))
            shared_str.update(s)
            shared_num.update(n)
    return [parse_file(full, rel, shared_str, shared_num)
            for full, rel in paths]


def build_graph(files):
    """Return (endpoints, edges). endpoints: dict key -> Endpoint (first
    registrant wins; duplicates are an audit finding, not a parse error).
    edges: list of dicts {from, to, kind, name} meaning 'from' is a client
    of the endpoint registered by 'to' (to is None when unregistered)."""
    endpoints = {}
    for f in files:
        for ep in f.registers:
            endpoints.setdefault(ep.key(), ep)
    edges = []
    for f in files:
        for name, _line in f.name_opens:
            if name is None:
                continue
            ep = endpoints.get(("name", name))
            edges.append({"from": f.path, "to": ep.file if ep else None,
                          "kind": "name", "name": name})
        for path, _line in f.path_opens:
            ep = endpoints.get(("path", path))
            if ep is not None:
                edges.append({"from": f.path, "to": ep.file,
                              "kind": "path", "name": path})
    return endpoints, edges


def graph_to_json(files, endpoints, edges):
    nodes = []
    for f in files:
        nodes.append({
            "file": f.path,
            "process": f.is_process,
            "registers": [ep.to_json() for ep in f.registers],
            "name_opens": [n for n, _ in f.name_opens],
            "path_opens": [p for p, _ in f.path_opens],
            "calls": {k: v for k, v in f.counts.items() if v},
            "pulse_codes": [{"expr": e, "value": v} for e, v, _ in f.pulse_codes],
        })
    return {"tool": "qnx-ipc-map", "version": VERSION,
            "nodes": nodes, "edges": edges}


def render_map_text(files, endpoints, edges):
    lines = []
    procs = [f for f in files if f.is_process]
    lines.append("QNX IPC TOPOLOGY")
    lines.append("================")
    lines.append("files scanned: %d (%d with main())" % (len(files), len(procs)))
    lines.append("")
    lines.append("ENDPOINTS (registered servers)")
    if endpoints:
        for ep in sorted(endpoints.values(), key=lambda e: e.label()):
            lines.append("  %-28s <- %s:%d" % (ep.label(), ep.file, ep.line))
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("EDGES (client -> server)")
    if edges:
        for e in sorted(edges, key=lambda x: (x["name"], x["from"])):
            target = e["to"] if e["to"] else "UNREGISTERED"
            lines.append("  %s --%s--> %s" % (e["from"], e["name"], target))
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("PER-FILE IPC SUMMARY")
    for f in files:
        calls = ", ".join("%s=%d" % (k, v) for k, v in f.counts.items() if v)
        tag = " [process]" if f.is_process else ""
        lines.append("  %s%s" % (f.path, tag))
        if calls:
            lines.append("    %s" % calls)
        for expr, value, _ln in f.pulse_codes:
            lines.append("    pulse code %s%s" % (expr, " = " + value if value else ""))
    return "\n".join(lines) + "\n"


def render_dot(files, endpoints, edges):
    def node_id(path):
        return '"' + path.replace('"', "") + '"'
    out = ["digraph qnx_ipc {", '  rankdir=LR;', '  node [shape=box];']
    for f in files:
        shape = "box" if f.is_process else "ellipse"
        out.append("  %s [shape=%s];" % (node_id(f.path), shape))
    for ep in endpoints.values():
        out.append('  %s [shape=diamond, label="%s"];' % (
            node_id("ep:" + ep.label()), ep.label()))
        out.append("  %s -> %s [style=dashed];" % (node_id(ep.file),
                                                   node_id("ep:" + ep.label())))
    for e in edges:
        ep_label = ("name:" if e["kind"] == "name" else "path:") + e["name"]
        if e["to"]:
            out.append("  %s -> %s;" % (node_id(e["from"]),
                                        node_id("ep:" + ep_label)))
        else:
            out.append('  %s -> "UNREGISTERED" [color=red, label="%s"];' % (
                node_id(e["from"]), e["name"]))
    out.append("}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- audit ---

class Finding:
    def __init__(self, level, rule, file, line, message):
        self.level = level      # FAIL | WARN
        self.rule = rule
        self.file = file
        self.line = line
        self.message = message

    def to_json(self):
        return {"level": self.level, "rule": self.rule, "file": self.file,
                "line": self.line, "message": self.message}


def audit(files, external_names=(), external_paths=()):
    findings = []
    endpoints, _edges = build_graph(files)
    ext_names = set(external_names)
    ext_paths = set(external_paths)

    # R8 DUPLICATE_ATTACH: same endpoint registered by 2+ files.
    registrants = {}
    for f in files:
        for ep in f.registers:
            registrants.setdefault(ep.key(), []).append(ep)
    for key, eps in sorted(registrants.items()):
        owners = {e.file for e in eps}
        if len(owners) > 1:
            ep = eps[0]
            findings.append(Finding(
                "FAIL", "DUPLICATE_ATTACH", ep.file, ep.line,
                "endpoint %s is registered by more than one file: %s — in "
                "the QNX global namespace the registrations collide at "
                "runtime" % (ep.label(), ", ".join(sorted(owners)))))

    # R1 DANGLING_OPEN: a client opens an endpoint nobody registers.
    opened_names = set()
    for f in files:
        for name, line in f.name_opens:
            if name is None:
                continue
            opened_names.add(name)
            if ("name", name) not in endpoints and name not in ext_names:
                findings.append(Finding(
                    "FAIL", "DANGLING_NAME_OPEN", f.path, line,
                    "name_open(\"%s\") has no matching name_attach(\"%s\") "
                    "anywhere in the project — the client will block or "
                    "fail at runtime" % (name, name)))
        for path, line in f.path_opens:
            ep = endpoints.get(("path", path))
            if ep is None and path not in ext_paths:
                # Only report device paths under a prefix some resmgr in
                # the project serves, to avoid flagging OS devices.
                prefixes = {e.name.rsplit("/", 1)[0] for e in endpoints.values()
                            if e.kind == "path"}
                if any(path.startswith(p + "/") or p == path for p in prefixes):
                    findings.append(Finding(
                        "FAIL", "DANGLING_PATH_OPEN", f.path, line,
                        "open(\"%s\") matches no resmgr_attach() path in "
                        "the project" % path))

    # R2 ORPHAN_ATTACH: registered name endpoint no client opens.
    for ep in endpoints.values():
        if ep.kind == "name" and ep.name not in opened_names:
            findings.append(Finding(
                "WARN", "ORPHAN_NAME_ATTACH", ep.file, ep.line,
                "name_attach(\"%s\") is registered but no file in the "
                "project opens it — dead server, or a client that lives "
                "outside this tree" % ep.name))

    # R3 RECEIVE_WITHOUT_REPLY / R4 SEND_WITHOUT_RECEIVER.
    any_receive = any(f.counts["MsgReceive"] or f.counts["MsgReceivePulse"]
                      for f in files)
    any_send = any(f.counts["MsgSend"] for f in files)
    for f in files:
        receives = f.counts["MsgReceive"]
        replies = f.counts["MsgReply"] + f.counts["MsgError"]
        if receives and not replies:
            findings.append(Finding(
                "FAIL", "RECEIVE_WITHOUT_REPLY", f.path, 0,
                "file calls MsgReceive %d time(s) but never MsgReply or "
                "MsgError — every client that sends will block forever "
                "waiting for a reply" % receives))
    if any_send and not any_receive:
        findings.append(Finding(
            "FAIL", "SEND_WITHOUT_RECEIVER", "", 0,
            "the project calls MsgSend but no file calls MsgReceive — "
            "there is no server side to this conversation"))

    # R5 CHANNEL_NEVER_DESTROYED.
    for f in files:
        created = f.counts["ChannelCreate"]
        destroyed = f.counts["ChannelDestroy"]
        if f.is_process and created > destroyed:
            findings.append(Finding(
                "WARN", "CHANNEL_NEVER_DESTROYED", f.path, 0,
                "process creates %d channel(s) but destroys %d — channels "
                "leak for the life of the process (fine for a daemon that "
                "never exits, a bug in anything else)" % (created, destroyed)))

    # R6 PULSE_CODE_REUSE across files.
    by_code = {}
    for f in files:
        for _expr, value, line in f.pulse_codes:
            if value is not None:
                by_code.setdefault(value, []).append((f.path, line))
    for value, uses in sorted(by_code.items()):
        owners = {u[0] for u in uses}
        if len(owners) > 1:
            f0, l0 = uses[0]
            findings.append(Finding(
                "WARN", "PULSE_CODE_REUSE", f0, l0,
                "pulse code %s is used in %d files (%s) — if these "
                "processes ever share a channel, the pulses are "
                "indistinguishable" % (value, len(owners),
                                       ", ".join(sorted(owners)))))

    # R7 UNRESOLVED_NAME.
    for f in files:
        for call, expr, line in f.unresolved:
            findings.append(Finding(
                "WARN", "UNRESOLVED_NAME", f.path, line,
                "%s(%s) — the endpoint name is not a string literal or a "
                "#define this tool can resolve; check this wiring by hand"
                % (call, expr)))

    findings.sort(key=lambda x: (0 if x.level == "FAIL" else 1,
                                 x.rule, x.file, x.line))
    return findings


def render_audit_text(files, findings):
    fails = [f for f in findings if f.level == "FAIL"]
    warns = [f for f in findings if f.level == "WARN"]
    lines = ["QNX IPC WIRING AUDIT", "===================="]
    lines.append("files scanned: %d" % len(files))
    lines.append("")
    if findings:
        for f in findings:
            loc = "%s:%d" % (f.file, f.line) if f.file else "(project)"
            lines.append("[%s] %s %s" % (f.level, f.rule, loc))
            lines.append("       %s" % f.message)
    else:
        lines.append("no findings")
    lines.append("")
    lines.append("findings: %d FAIL, %d WARN" % (len(fails), len(warns)))
    lines.append("VERDICT: %s" % ("BROKEN" if fails else "CONNECTED"))
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ CLI ---

def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="qnxipcmap",
        description="Map and audit the native message-passing topology "
                    "of a QNX codebase (host tool, Python stdlib only).")
    ap.add_argument("--version", action="version",
                    version="qnx-ipc-map " + VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_map = sub.add_parser("map", help="print the IPC topology")
    p_map.add_argument("root", help="project source directory")
    p_map.add_argument("--json", action="store_true", help="JSON output")
    p_map.add_argument("--dot", action="store_true",
                       help="Graphviz DOT output")

    p_audit = sub.add_parser("audit", help="audit the IPC wiring")
    p_audit.add_argument("root", help="project source directory")
    p_audit.add_argument("--json", action="store_true", help="JSON output")
    p_audit.add_argument("--external-name", action="append", default=[],
                         help="endpoint name provided outside this tree "
                              "(repeatable)")
    p_audit.add_argument("--external-path", action="append", default=[],
                         help="device path provided outside this tree "
                              "(repeatable)")

    args = ap.parse_args(argv)
    if not os.path.isdir(args.root):
        print("error: %s is not a directory" % args.root, file=sys.stderr)
        return 2
    files = scan_project(args.root)
    if not files:
        print("error: no C/C++ sources found under %s" % args.root,
              file=sys.stderr)
        return 2

    if args.cmd == "map":
        endpoints, edges = build_graph(files)
        if args.json:
            print(json.dumps(graph_to_json(files, endpoints, edges),
                             indent=2))
        elif args.dot:
            sys.stdout.write(render_dot(files, endpoints, edges))
        else:
            sys.stdout.write(render_map_text(files, endpoints, edges))
        return 0

    findings = audit(files, args.external_name, args.external_path)
    fails = [f for f in findings if f.level == "FAIL"]
    if args.json:
        print(json.dumps({
            "tool": "qnx-ipc-map", "version": VERSION,
            "files_scanned": len(files),
            "findings": [f.to_json() for f in findings],
            "verdict": "BROKEN" if fails else "CONNECTED",
        }, indent=2))
    else:
        sys.stdout.write(render_audit_text(files, findings))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
