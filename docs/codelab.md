# Codelab: Wire-check your first QNX message-passing system

**What you will do:** take a small multi-process QNX system, draw its
message-passing topology from source, audit the wiring, break it the
way real systems break, watch the audit catch each fault, and fix it
back to green.

**What you will learn:** how QNX native message passing is wired —
`name_attach` / `name_open`, channels, `MsgSend` / `MsgReceive` /
`MsgReply`, pulses — and how to check that wiring on the host, before
an image is built, with a deterministic tool.

**Time:** about 30 minutes (plus an optional 45-minute SDP step).
**Cost:** free. Steps 1–5 need no QNX installation at all.
**You need:** a Linux (or macOS) machine with Python 3.10+ and git.

---

## Step 0 — The idea in one paragraph

On QNX, processes talk by message passing. A server *registers* an
endpoint; a client *opens* it by name and sends messages; the server
replies and the client unblocks. The registration and the open live in
different files, often written weeks apart. Nothing in the build
checks that the two sides agree — the first test is the first boot.
This codelab checks the agreement statically, in seconds.

## Step 1 — Get the tool

```bash
git clone https://github.com/qiqii90/qnx-ipc-map qnx-ipc-map
cd qnx-ipc-map
python3 qnxipcmap.py --version
python3 -m unittest discover -s tests   # 23 tests, all passing
```

No installation step: the tool is one Python file, standard library
only.

## Step 2 — Meet the system

`examples/good/` is a small plant-monitoring cell, five processes
sharing one wiring contract in `plant.h`:

| File | Role |
|---|---|
| `sensor_server.c` | registers `plant/sensor`, serves readings, replies to every request |
| `logger_server.c` | registers `plant/logger`, stores log lines, replies |
| `control_client.c` | opens `plant/sensor`, sends a read request |
| `monitor_client.c` | opens both endpoints: reads the sensor, reports to the logger |
| `heartbeat.c` | a raw channel + timer pulses, no name registration |

Open `plant.h` first: every endpoint name and pulse code in the
system is defined there, once. That is the contract the tool checks
the rest of the tree against.

## Step 3 — Draw the map

```bash
python3 qnxipcmap.py map examples/good
```

You should see both endpoints, three client→server edges, and a
per-file summary of IPC calls. Compare with
`examples/good/expected-map.txt` — they are identical.

For a picture, generate the graph and render it with any Graphviz
viewer:

```bash
python3 qnxipcmap.py map examples/good --dot > topology.dot
```

Processes are boxes, library files are ellipses, endpoints are
diamonds. Every edge is a promise one file makes about another.

## Step 4 — Audit the wiring

```bash
python3 qnxipcmap.py audit examples/good
echo "exit code: $?"
```

Expected: `no findings`, `VERDICT: CONNECTED`, exit code 0. Every
registered name has a client, every client has a server, every
receiver replies, every channel is accounted for.

## Step 5 — Break it, catch it, fix it

`examples/broken/` is the same cell after four realistic accidents.
Audit it:

```bash
python3 qnxipcmap.py audit examples/broken
```

You will get three FAILs and one WARN:

1. **`DANGLING_NAME_OPEN`** — `control_client.c` opens
   `"plant/senosr"`. Find the typo. Notice it is a raw literal, not
   the `SENSOR_NAME` macro: that is how it drifted.
2. **`RECEIVE_WITHOUT_REPLY`** — `sensor_server.c` receives and
   drops requests. On the target, its clients would block forever.
3. **`DUPLICATE_ATTACH`** — `rogue_server.c` registers
   `plant/sensor` a second time. Start order would decide which
   server clients reach.
4. **`ORPHAN_NAME_ATTACH`** (warning) — nobody opens `plant/logger`
   in this tree, so the logger serves no one.

**Your turn:** copy `examples/broken` to a scratch directory and fix
all four faults yourself — correct the name (use the macro), add the
missing reply, remove the rogue registration, and give the logger a
client (or delete it). Re-run the audit after each fix and watch the
findings fall, until:

```bash
python3 qnxipcmap.py audit <your-fixed-tree>
# findings: 0 FAIL, 0 WARN
# VERDICT: CONNECTED
```

## Step 6 (optional) — Run the system on real QNX 8.0

The example sources are real QNX code. With the free QNX Everywhere
license:

1. Create a myQNX account at **qnx.com/getqnx**, accept the free
   non-commercial QNX Everywhere license, and **deploy** it to your
   account.
2. Download the **QNX Software Center** (Linux hosts) from myQNX,
   run the installer, sign in, and install **QNX SDP 8.0** into
   `~/qnx800`.
3. Build the cell:
   ```bash
   source ~/qnx800/qnxsdp-env.sh
   cd examples/good
   for f in sensor_server logger_server control_client monitor_client heartbeat; do
       qcc -Vgcc_ntox86_64 -o $f $f.c
   done
   ```
4. Add the binaries to a QEMU x86_64 image (the QNX SDP 8.0 Quick
   Start image and `mkqnximage` are the fastest route), boot it, and
   run `sensor_server`, `logger_server`, then `control_client`:
   the client prints the reading the server replied with — the same
   wiring the audit verified, now alive on the target.

## Step 7 — Wire-check your own project

```bash
python3 qnxipcmap.py audit ~/your-qnx-project
```

If your clients open endpoints provided by another binary (an OS
service, a vendor server), declare them instead of letting them fail
the audit:

```bash
python3 qnxipcmap.py audit ~/your-qnx-project \
    --external-name vendor/telemetry --external-path /dev/vendor0
```

And as a CI gate, the exit code is the whole integration:

```bash
python3 qnxipcmap.py audit src/ || { echo "IPC wiring is BROKEN"; exit 1; }
```

Unresolved names are reported as `UNRESOLVED_NAME` warnings, never
guessed: if the tool cannot prove a wire, it says so and points at
the line. That honesty is deliberate — a wiring checker that guesses
is worse than one that asks.

## What you built

You can now read a QNX system's IPC topology from its source, name
the four classic wiring faults on sight, and gate a build on the
wiring being CONNECTED. The same audit that took seconds here is the
one that saves the multi-hour target session where five processes
hang and `pidin` shows everyone politely blocked on everyone else.
