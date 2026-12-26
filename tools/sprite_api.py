#!/usr/bin/env python3
"""Tiny helper for the Fly.io Sprites 2 HTTP API (used by the Knitwit build).

Reads SPRITES_TOKEN from the environment (vault named secret).
Usage:
  python3 tools/sprite_api.py exec "<shell command>" [timeout_ms]
  python3 tools/sprite_api.py put <local file> <remote path>
  python3 tools/sprite_api.py get <name>
  python3 tools/sprite_api.py json <METHOD> <path> [json-body]
"""
import json
import os
import sys
import urllib.request

API = "https://api.sprites.dev/v1"
SPRITE = os.environ.get("KNITWIT_SPRITE", "knitwit")
HDRS = {
    "Authorization": "Bearer " + os.environ["SPRITES_TOKEN"],
    "Sprites-Api-Version": "2026-12-01",
    "Content-Type": "application/json",
}


def req(method, path, body=None, raw=None, ctype=None, timeout=300):
    url = API + path
    headers = dict(HDRS)
    data = None
    if raw is not None:
        data = raw
        headers["Content-Type"] = ctype or "application/octet-stream"
    elif body is not None:
        data = json.dumps(body).encode()
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return resp.read()


def exec_cmd(cmd, timeout_ms=60000, stream=False):
    body = {"command": cmd, "timeout_ms": timeout_ms}
    if not stream:
        body["stream"] = True
    out = req("POST", f"/sprites/{SPRITE}/exec", body=body, timeout=timeout_ms / 1000 + 30).decode(
        "utf-8", "replace"
    )
    events = []
    final = None
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        events.append(ev)
        if ev.get("type") == "exec":
            final = ev
    return final, events


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cmd = sys.argv[1]
    if cmd == "exec":
        final, events = exec_cmd(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 60000)
        if final:
            sys.stdout.write(final.get("stdout", ""))
            if final.get("stderr"):
                sys.stderr.write("\n[stderr] " + final["stderr"])
            print(f"\n[exit {final.get('exit_status')}]")
        else:
            print(json.dumps(events)[:2000])
    elif cmd == "put":
        local, remote = sys.argv[2], sys.argv[3]
        with open(local, "rb") as f:
            data = f.read()
        resp = req("PUT", f"/sprites/{SPRITE}/fs/write?path={remote}", raw=data)
        print(resp.decode()[:500])
    elif cmd == "get":
        print(req("GET", f"/sprites/{sys.argv[2] if len(sys.argv) > 2 else SPRITE}").decode()[:2000])
    elif cmd == "json":
        method, path = sys.argv[2], sys.argv[3]
        body = json.loads(sys.argv[4]) if len(sys.argv) > 4 else None
        print(req(method, path, body=body).decode()[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
