"""A small MCP server over stdin/stdout (JSON-RPC, one message per line). Only Python's own library is used.

MCP is an open standard, so Claude and any other agent that supports it can use the tools."""
import json
import os
import sys
import threading
import time
import traceback

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


class Problem(Exception):
    """Something to tell the person in plain words (not a fault in the program)."""


def tool(fn, name, description, properties, required=(), read_only=False, idempotent=False, title=None):
    return dict(fn=fn, spec=dict(
        name=name, description=description,
        inputSchema=dict(type="object", properties=properties, required=list(required)),
        annotations=dict(title=title or name.replace("_", " ").capitalize(), readOnlyHint=read_only,
                         destructiveHint=False, idempotentHint=read_only or idempotent, openWorldHint=False)))


def serve(name, version, instructions, tools):
    # Keep the real stdout for messages only: anything a library prints goes to stderr instead.
    out = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    lock = threading.Lock()
    table, working = {t["spec"]["name"]: t for t in tools}, []

    def send(msg):
        data = memoryview((json.dumps({"jsonrpc": "2.0", **msg}, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
        with lock:
            try:
                while data:
                    data = data[out.write(data):]
            except OSError:
                os._exit(0)  # the agent has gone

    def call(mid, params):
        t = table.get(str(params.get("name")))
        if t is None:
            send({"id": mid, "error": {"code": -32602, "message": "Unknown tool"}})
            return
        args = params.get("arguments")
        args = args if isinstance(args, dict) else {}
        known = t["spec"]["inputSchema"]["properties"]
        args = {k: v for k, v in args.items() if k in known and v is not None and v != ""}
        missing = [k for k in t["spec"]["inputSchema"]["required"] if k not in args]
        try:
            if missing:
                raise Problem(f"Please give: {', '.join(missing)}.")
            text, bad = t["fn"](**args), False
        except Problem as e:
            text, bad = str(e), True
        except PermissionError:
            text, bad = ("macOS doesn't allow this folder yet. Ask the user to press Allow if the Mac is asking, or to open "
                         "System Settings > Privacy & Security > Files & Folders and switch it on."), True
        except Exception as e:
            traceback.print_exc()
            text, bad = f"That didn't work: {type(e).__name__}: {str(e)[:200]}", True
        send({"id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": bad}})

    def handle(m):
        if not isinstance(m, dict) or "method" not in m:
            return
        mid, method, params = m.get("id"), m["method"], m.get("params")
        params = params if isinstance(params, dict) else {}
        if "id" not in m:  # a notification: nothing to answer
            return
        if method == "initialize":
            asked = params.get("protocolVersion")
            send({"id": mid, "result": {
                "protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                "serverInfo": {"name": name, "version": version}, "instructions": instructions}})
        elif method == "ping":
            send({"id": mid, "result": {}})
        elif method == "tools/list":
            send({"id": mid, "result": {"tools": [t["spec"] for t in tools]}})
        elif method == "tools/call":  # in its own thread, so a slow call never holds up the others
            working[:] = [t for t in working if t.is_alive()]
            working.append(threading.Thread(target=call, args=(mid, params), daemon=True))
            working[-1].start()
        else:
            send({"id": mid, "error": {"code": -32601, "message": "Method not found"}})

    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send({"id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        for m in msg if isinstance(msg, list) else [msg]:
            handle(m)
    end = time.monotonic() + 2  # the agent has closed the line: let answers that are nearly ready go out
    for t in working:
        t.join(max(0, end - time.monotonic()))
    os._exit(0)


def main(name, version, instructions, tools):
    """Without arguments: an MCP server. "call <tool> '<JSON>'": one call from Terminal or another program."""
    if len(sys.argv) >= 3 and sys.argv[1] == "call":
        fn = next((t["fn"] for t in tools if t["spec"]["name"] == sys.argv[2]), None)
        if fn is None:
            sys.exit(f"Tools: {', '.join(t['spec']['name'] for t in tools)}")
        try:
            print(fn(**json.loads(sys.argv[3] if len(sys.argv) > 3 else "{}")))
        except Problem as e:
            sys.exit(str(e))
    elif len(sys.argv) > 1:
        sys.exit(__doc__)
    else:
        serve(name, version, instructions, tools)
