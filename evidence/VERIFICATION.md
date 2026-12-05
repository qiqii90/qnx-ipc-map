# Verification log

All runs below were executed on the build host (Linux, Python 3.12.3)
on 2026-12-05. The tool is host-side; no QNX SDK is involved in these runs.

## Test suite
```
----------------------------------------------------------------------
Ran 23 tests in 1.268s

OK
```

## audit examples/good (exit 0 expected)
```
QNX IPC WIRING AUDIT
====================
files scanned: 6

no findings

findings: 0 FAIL, 0 WARN
VERDICT: CONNECTED
exit=0
```

## audit examples/broken (exit 1 expected)
```
QNX IPC WIRING AUDIT
====================
files scanned: 6

[FAIL] DANGLING_NAME_OPEN control_client.c:21
       name_open("plant/senosr") has no matching name_attach("plant/senosr") anywhere in the project — the client will block or fail at runtime
[FAIL] DUPLICATE_ATTACH rogue_server.c:23
       endpoint name:plant/sensor is registered by more than one file: rogue_server.c, sensor_server.c — in the QNX global namespace the registrations collide at runtime
[FAIL] RECEIVE_WITHOUT_REPLY sensor_server.c:0
       file calls MsgReceive 1 time(s) but never MsgReply or MsgError — every client that sends will block forever waiting for a reply
[WARN] ORPHAN_NAME_ATTACH logger_server.c:27
       name_attach("plant/logger") is registered but no file in the project opens it — dead server, or a client that lives outside this tree

findings: 3 FAIL, 1 WARN
VERDICT: BROKEN
exit=1
```
