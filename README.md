# qnx-ipc-map

**See the message-passing wiring of a QNX system before it hangs on the target.**

A QNX system is not one program. It is a graph of processes wired together
by native message passing: a server registers a name with `name_attach()`
(or a device path with `resmgr_attach()`), a client finds it with
`name_open()`, and the conversation itself runs over `MsgSend` /
`MsgReceive` / `MsgReply` on channels. That wiring lives in string
literals and `#define`s scattered across every source file in the tree —
and when it is wrong, nothing fails at build time. It fails on the
target, at runtime, as a hang:

- a client opens `plant/senosr` while the server registered
  `plant/sensor` — one typo, one blocked client;
- a server's receive loop never calls `MsgReply` — every client that
  sends to it blocks forever in the REPLY state;
- two processes register the same global name — which server a client
  reaches becomes an accident of start order;
- a server registers a name no client ever opens — dead code running
  on a safety-critical target.

**qnx-ipc-map** reads the C source of a QNX project on the host,
extracts the message-passing topology, and audits the wiring
deterministically — before the image is ever built, let alone booted.

## The tool

A single file, `qnxipcmap.py`. Python 3 standard library only: no
installation, no dependencies, no network, no QNX SDK needed to run it.

```bash
python3 qnxipcmap.py map   <source-dir>            # the topology
python3 qnxipcmap.py map   <source-dir> --json     # machine-readable
python3 qnxipcmap.py map   <source-dir> --dot      # Graphviz graph
python3 qnxipcmap.py audit <source-dir>            # the wiring audit
python3 qnxipcmap.py audit <source-dir> --json     # for CI tooling
```

`audit` exits 0 when the wiring is CONNECTED and 1 when it is BROKEN,
so it drops straight into a CI gate.

### The audit rules

| Rule | Level | What it catches |
|---|---|---|
| `DANGLING_NAME_OPEN` | FAIL | `name_open()` of a name no file registers with `name_attach()` |
| `DANGLING_PATH_OPEN` | FAIL | `open()` of a project device path no `resmgr_attach()` registers |
| `DUPLICATE_ATTACH` | FAIL | the same global name registered by two different files |
| `RECEIVE_WITHOUT_REPLY` | FAIL | a file that `MsgReceive`s but never `MsgReply`s/`MsgError`s — its clients block forever |
| `SEND_WITHOUT_RECEIVER` | FAIL | the project sends messages but nothing anywhere receives |
| `ORPHAN_NAME_ATTACH` | WARN | a registered name no client in the tree ever opens |
| `CHANNEL_NEVER_DESTROYED` | WARN | a process creates channels it never destroys |
| `PULSE_CODE_REUSE` | WARN | the same pulse code value used in more than one file |
| `UNRESOLVED_NAME` | WARN | an endpoint name the tool cannot resolve to a literal or `#define` — flagged for a human, never guessed |

Names that legitimately live outside the tree (an OS service, another
binary) are declared with `--external-name` / `--external-path` instead
of being silently ignored.

## How it uses and supports QNX 8.0

qnx-ipc-map is a host tool in the **Developer Tooling & Host Tools**
category. It does not run on the target; it supports software that
does, by checking the one thing that makes QNX software QNX software:
native message passing.

| QNX 8.0 evidence | Where to look |
|---|---|
| `name_attach` / `name_open` global name space | `qnxipcmap.py` → `parse_file`, `build_graph` |
| `resmgr_attach` device paths, matched against `open()` | `qnxipcmap.py` → `parse_file`, audit rule `DANGLING_PATH_OPEN` |
| Channel lifecycle (`ChannelCreate`/`ChannelDestroy`) | counts in `FileInfo.counts`, rule `CHANNEL_NEVER_DESTROYED` |
| Send/receive/reply protocol (`MsgSend`, `MsgReceive`, `MsgReply`, `MsgError`) | rule `RECEIVE_WITHOUT_REPLY`, `SEND_WITHOUT_RECEIVER` |
| Pulses (`SIGEV_PULSE_INIT`, `sigev_code`, `MsgReceivePulse`) | rule `PULSE_CODE_REUSE` |
| Realistic QNX target code as fixtures | `examples/good/*.c` — `name_attach` dispatch loop, timer pulses via `TimerCreate`, `qcc`-style sources |

The examples are written against the real QNX 8.0 APIs
(`<sys/neutrino.h>`, `<sys/dispatch.h>`) and are meant to be compiled
with the SDP 8.0 toolchain (`qcc -Vgcc_ntox86_64` or
`qcc -Vgcc_ntoaarch64le`) and run on a QNX 8.0 target or QEMU image.
The host tool itself needs nothing but Python.

## A different question than the other tools ask

The QNX tooling space already has excellent buildfile linters, image
auditors and SBOM generators, porting scanners, kernel-trace
analyzers, and log analyzers. All of them inspect an *artifact*: a
buildfile, an image, a trace, a log, a single file's API usage.
qnx-ipc-map inspects the *system*: it follows endpoint names across
every file in the tree and checks that the processes actually connect
to each other the way the author intended. A project can pass every
buildfile lint and still hang on first boot because two files disagree
about a name. That disagreement is what this tool finds.

## Verification

Everything below runs on a bare Linux host with Python 3.10+:

```bash
python3 -m unittest discover -s tests     # 23 tests, all passing
python3 qnxipcmap.py map   examples/good    # matches examples/good/expected-map.txt
python3 qnxipcmap.py audit examples/good    # VERDICT: CONNECTED, exit 0
python3 qnxipcmap.py audit examples/broken  # VERDICT: BROKEN, exit 1
```

`examples/good` is a complete, correctly wired plant-cell system
(sensor server, logger server, two clients, a raw-channel heartbeat
process) sharing one wiring contract in `plant.h`. `examples/broken`
is the same system with four planted faults — a typo'd name, a server
that never replies, a duplicate registration, an orphaned server — and
the audit finds all four, with file and line for each. The expected
outputs are committed next to the examples
(`expected-map.txt`, `expected-audit.txt`, `expected-audit.json`,
`expected-map.dot`), and the test suite asserts the broken tree
produces exactly the planted rule set. Raw run logs are in
`evidence/VERIFICATION.md`.

## The codelab

`docs/codelab.md` — **"Wire-check your first QNX message-passing
system"** — takes a reader from a bare Linux host to a mapped,
audited, deliberately broken, and repaired IPC topology in about 30
minutes, with no QNX installation required; an optional final step
builds the example system with the real SDP 8.0 and runs it under
QEMU. It is this project's entry for the Best Codelab/Tutorial bonus.

## Build and run instructions

- **Host tool**: any Linux/macOS/Windows host, Python 3.10+, no
  dependencies. `python3 qnxipcmap.py map|audit <dir>`.
- **Analyzed code**: C/C++ source targeting **QNX 8.0** (SDP 8.0,
  `qcc`), any QNX-supported target including QEMU. The tool only
  reads the source; it never builds or runs it.
- **Optional target step** (codelab step 6): QNX SDP 8.0 from QNX
  Everywhere (free, non-commercial), `qcc -Vgcc_ntox86_64`, QEMU
  x86_64 target image from the QNX Quick Start.

## Honest limits

- The parser resolves endpoint names that are string literals or
  `#define` macros (file-local or in a project header). Anything else
  is reported as `UNRESOLVED_NAME` for a human to check — the tool
  never guesses a wiring.
- It is a static wiring check, not a runtime debugger: it proves the
  names and the reply discipline line up, not that the protocol logic
  inside each message is correct.
- `resmgr_attach` paths built by string concatenation at runtime
  cannot be resolved statically and surface as `UNRESOLVED_NAME`.

## Layout

```text
qnxipcmap.py          the tool (single file, stdlib only)
tests/                23 unit + CLI + example-tree tests
examples/good/        a correctly wired QNX system + expected outputs
examples/broken/      the same system, 4 planted faults + expected outputs
docs/codelab.md       the step-by-step codelab (Best Codelab entry)
evidence/             verification log of the runs above
```

## Status

Built new during the QNX Global Hackathon 2026 submission period
(December 2026). Category: Developer Tooling & Host Tools.
MIT licensed — see `LICENSE`.
