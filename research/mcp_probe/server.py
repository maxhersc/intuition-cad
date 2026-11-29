"""A probe MCP server: logs WHEN each request ARRIVES (reader thread), then answers serially."""
import json, sys, threading, time, queue, os
LOG = os.environ["PROBE_LOG"]
t0 = time.time()
def log(kind, **kw):
    with open(LOG, "a") as f:
        f.write(json.dumps({"t": round(time.time() - t0, 3), "kind": kind, **kw}) + "\n")
q = queue.Queue()
out_lock = threading.Lock()
def reader():
    for line in sys.stdin:
        line = line.strip()
        if not line: continue
        m = json.loads(line)
        if m.get("method") == "tools/call":
            log("arrive", id=m["id"], tag=(m["params"].get("arguments") or {}).get("tag"))
        q.put(m)
    q.put(None)
threading.Thread(target=reader, daemon=True).start()
def send(obj):
    with out_lock:
        sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
TOOL = {"name": "slow", "description": "Sleeps for `seconds` and returns. Used to test concurrency.",
        "inputSchema": {"type": "object", "properties": {"seconds": {"type": "number"}, "tag": {"type": "string"}},
                        "required": ["seconds"]},
        **({"annotations": {"readOnlyHint": True}} if os.environ.get("PROBE_RO") else {})}
while True:
    m = q.get()
    if m is None: break
    meth, mid = m.get("method"), m.get("id")
    if mid is None: continue
    if meth == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": m["params"].get("protocolVersion", "2025-06-18"),
              "capabilities": {"tools": {}}, "serverInfo": {"name": "probe", "version": "1"}}})
    elif meth == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [TOOL]}})
    elif meth == "tools/call":
        a = m["params"].get("arguments") or {}
        log("start", id=mid, tag=a.get("tag"))
        time.sleep(float(a.get("seconds", 1)))
        log("end", id=mid, tag=a.get("tag"))
        send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"slept {a.get('seconds')}"}], "isError": False}})
    elif meth == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    else:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no"}})
