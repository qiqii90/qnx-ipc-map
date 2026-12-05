# Examples

Two complete QNX-style source trees used by the tool, the tests, and
the codelab. Both describe the same plant-monitoring cell; they
differ only in their wiring.

## good/ — a correctly wired system

Five processes sharing the contract in `plant.h`: two servers
(`plant/sensor`, `plant/logger`), two clients, one raw-channel
heartbeat process.

- `expected-map.txt` — exact output of `qnxipcmap.py map examples/good`
- `expected-map.dot` — exact output of `--dot`
- `expected-audit.txt` — `VERDICT: CONNECTED`, exit code 0

## broken/ — the same system, four planted faults

1. `control_client.c` opens a typo'd name → `DANGLING_NAME_OPEN`
2. `sensor_server.c` never replies → `RECEIVE_WITHOUT_REPLY`
3. `rogue_server.c` re-registers `plant/sensor` → `DUPLICATE_ATTACH`
4. nobody opens `plant/logger` → `ORPHAN_NAME_ATTACH` (warning)

- `expected-audit.txt` — `VERDICT: BROKEN`, exit code 1
- `expected-audit.json` — the same audit as JSON

The `.c` files are written against the real QNX 8.0 APIs
(`<sys/neutrino.h>`, `<sys/dispatch.h>`). They are source fixtures
for the host tool; compiling them needs the QNX SDP 8.0 toolchain
(`qcc`), which the tool itself does not require. Codelab step 6 in
`docs/codelab.md` walks through building and running them on a real
QNX 8.0 QEMU target.
