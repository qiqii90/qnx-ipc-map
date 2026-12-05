#!/usr/bin/env python3
"""Tests for qnx-ipc-map. Run:  python3 -m unittest discover -s tests -v"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "qnxipcmap.py")

spec = importlib.util.spec_from_file_location("qnxipcmap", TOOL)
qim = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qim)


def write_tree(files):
    """files: {relpath: content} -> temp dir path."""
    td = tempfile.mkdtemp(prefix="ipcmap-test-")
    for rel, content in files.items():
        path = os.path.join(td, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(content)
    return td


def run_cli(*argv):
    return subprocess.run([sys.executable, TOOL, *argv],
                          capture_output=True, text=True)


SERVER = r'''
#include <sys/neutrino.h>
#include <sys/dispatch.h>
int main(void) {
    name_attach_t *a = name_attach(NULL, "svc/echo", 0);
    struct { int x; } m; int r;
    for (;;) { r = MsgReceive(a->chid, &m, sizeof(m), NULL);
               if (r > 0) MsgReply(r, 0, &m, sizeof(m)); }
}
'''

CLIENT = r'''
#include <sys/neutrino.h>
#include <sys/dispatch.h>
int main(void) {
    int c = name_open("svc/echo", 0);
    int m = 1, r;
    MsgSend(c, &m, sizeof(m), &r, sizeof(r));
    return 0;
}
'''


class ParserTests(unittest.TestCase):
    def test_strip_comments_keeps_strings(self):
        src = 'name_open("a//b", 0); // name_open("nope", 0)\n/* MsgSend */'
        out = qim.strip_comments(src)
        self.assertIn('"a//b"', out)
        self.assertNotIn("nope", out)
        self.assertNotIn("MsgSend", out)

    def test_split_args_nested(self):
        text = 'name_attach(NULL, f(1, 2), 0)'
        args, _ = qim.split_args(text, text.index("(") + 1)
        self.assertEqual(args, ["NULL", "f(1, 2)", "0"])

    def test_resolve_literal_and_define(self):
        self.assertEqual(qim.resolve_expr('"x/y"', {}, {}), ("x/y", True))
        self.assertEqual(qim.resolve_expr("MYNAME", {"MYNAME": "x/y"}, {}),
                         ("x/y", True))
        self.assertEqual(qim.resolve_expr("get_name()", {}, {}), (None, False))

    def test_header_defines_are_shared(self):
        td = write_tree({
            "names.h": '#define ECHO_NAME "svc/echo"\n',
            "srv.c": '#include "names.h"\n'
                     'int main(void){ name_attach_t *a = name_attach(NULL, ECHO_NAME, 0);'
                     ' int r = MsgReceive(a->chid, 0, 0, 0); MsgReply(r, 0, 0, 0); }',
            "cli.c": '#include "names.h"\n'
                     'int main(void){ int c = name_open(ECHO_NAME, 0); int m; MsgSend(c, &m, 4, &m, 4); }',
        })
        files = qim.scan_project(td)
        endpoints, edges = qim.build_graph(files)
        self.assertIn(("name", "svc/echo"), endpoints)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["to"], "srv.c")

    def test_commented_out_calls_are_ignored(self):
        td = write_tree({
            "srv.c": SERVER + '\n/* name_open("ghost", 0); */\n',
        })
        files = qim.scan_project(td)
        self.assertEqual(files[0].name_opens, [])


class AuditRuleTests(unittest.TestCase):
    def audit(self, files, **kw):
        td = write_tree(files)
        return qim.audit(qim.scan_project(td), **kw)

    def rules(self, findings):
        return {f.rule for f in findings}

    def test_clean_system_has_no_findings(self):
        findings = self.audit({"srv.c": SERVER, "cli.c": CLIENT})
        self.assertEqual([f for f in findings if f.level == "FAIL"], [])

    def test_dangling_name_open(self):
        bad = CLIENT.replace("svc/echo", "svc/ehco")
        findings = self.audit({"srv.c": SERVER, "cli.c": bad})
        self.assertIn("DANGLING_NAME_OPEN", self.rules(findings))

    def test_external_name_suppresses_dangling(self):
        bad = CLIENT.replace("svc/echo", "svc/ehco")
        findings = self.audit({"srv.c": SERVER, "cli.c": bad},
                              external_names=("svc/ehco",))
        self.assertNotIn("DANGLING_NAME_OPEN", self.rules(findings))

    def test_receive_without_reply(self):
        noreply = SERVER.replace("MsgReply(r, 0, &m, sizeof(m));", "")
        findings = self.audit({"srv.c": noreply, "cli.c": CLIENT})
        self.assertIn("RECEIVE_WITHOUT_REPLY", self.rules(findings))

    def test_msgerror_counts_as_reply(self):
        err = SERVER.replace("MsgReply(r, 0, &m, sizeof(m));",
                             "MsgError(r, 22);")
        findings = self.audit({"srv.c": err, "cli.c": CLIENT})
        self.assertNotIn("RECEIVE_WITHOUT_REPLY", self.rules(findings))

    def test_duplicate_attach(self):
        findings = self.audit({"a.c": SERVER, "b.c": SERVER,
                               "cli.c": CLIENT})
        self.assertIn("DUPLICATE_ATTACH", self.rules(findings))

    def test_orphan_attach_warns(self):
        findings = self.audit({"srv.c": SERVER})
        self.assertIn("ORPHAN_NAME_ATTACH", self.rules(findings))
        self.assertIn("SEND_WITHOUT_RECEIVER", self.rules(
            self.audit({"cli.c": CLIENT})))

    def test_channel_never_destroyed_warns(self):
        src = ('int main(void){ int ch = ChannelCreate(0);'
               ' MsgReceivePulse(ch, 0, 0, 0); return 0; }')
        findings = self.audit({"h.c": src})
        self.assertIn("CHANNEL_NEVER_DESTROYED", self.rules(findings))

    def test_channel_destroyed_is_quiet(self):
        src = ('int main(void){ int ch = ChannelCreate(0);'
               ' ChannelDestroy(ch); return 0; }')
        findings = self.audit({"h.c": src})
        self.assertNotIn("CHANNEL_NEVER_DESTROYED", self.rules(findings))

    def test_pulse_code_reuse_warns(self):
        a = ('#define CODE_A 9\nint main(void){ struct sigevent e;'
             ' SIGEV_PULSE_INIT(&e, 0, 0, CODE_A, 0); }')
        b = ('int main(void){ struct sigevent e;'
             ' SIGEV_PULSE_INIT(&e, 0, 0, 9, 0); }')
        findings = self.audit({"a.c": a, "b.c": b})
        self.assertIn("PULSE_CODE_REUSE", self.rules(findings))

    def test_unresolved_name_warns(self):
        src = ('int main(void){ const char *n = pick();'
               ' int c = name_open(n, 0); int m; MsgSend(c, &m, 4, &m, 4); }')
        findings = self.audit({"cli.c": src})
        self.assertIn("UNRESOLVED_NAME", self.rules(findings))


class ExampleTreeTests(unittest.TestCase):
    def test_good_example_is_connected(self):
        files = qim.scan_project(os.path.join(ROOT, "examples", "good"))
        findings = qim.audit(files)
        self.assertEqual(findings, [])

    def test_broken_example_finds_the_planted_faults(self):
        files = qim.scan_project(os.path.join(ROOT, "examples", "broken"))
        rules = {f.rule for f in qim.audit(files)}
        self.assertEqual(rules, {"DANGLING_NAME_OPEN", "DUPLICATE_ATTACH",
                                 "RECEIVE_WITHOUT_REPLY",
                                 "ORPHAN_NAME_ATTACH"})


class CliTests(unittest.TestCase):
    def test_map_json_shape(self):
        r = run_cli("map", os.path.join(ROOT, "examples", "good"), "--json")
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        names = {e["name"] for n in data["nodes"] for e in n["registers"]}
        self.assertEqual(names, {"plant/sensor", "plant/logger"})
        self.assertTrue(any(e["to"] for e in data["edges"]))

    def test_audit_exit_codes(self):
        ok = run_cli("audit", os.path.join(ROOT, "examples", "good"))
        bad = run_cli("audit", os.path.join(ROOT, "examples", "broken"))
        self.assertEqual(ok.returncode, 0)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("VERDICT: BROKEN", bad.stdout)
        self.assertIn("VERDICT: CONNECTED", ok.stdout)

    def test_audit_json_verdict(self):
        r = run_cli("audit", os.path.join(ROOT, "examples", "broken"),
                    "--json")
        data = json.loads(r.stdout)
        self.assertEqual(data["verdict"], "BROKEN")
        self.assertEqual(sum(1 for f in data["findings"]
                             if f["level"] == "FAIL"), 3)

    def test_dot_output(self):
        r = run_cli("map", os.path.join(ROOT, "examples", "good"), "--dot")
        self.assertIn("digraph qnx_ipc", r.stdout)
        self.assertIn("plant/sensor", r.stdout)

    def test_missing_dir_is_an_error(self):
        r = run_cli("map", "/nonexistent-dir-xyz")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
