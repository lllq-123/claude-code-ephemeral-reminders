#!/usr/bin/env python3
"""Observe what Claude Code actually sends, by pointing it at a local mock API.

The reliable way to check whether a reminder made it into a request is not to
ask the model what it saw -- it may have seen it and not mentioned it. It is to
stand up an HTTP server on loopback, set ANTHROPIC_BASE_URL to it, and read the
request bodies yourself.

Everything here stays on your machine:

  * ANTHROPIC_BASE_URL points at 127.0.0.1 and ANTHROPIC_API_KEY is a fake
    string, so no real model is ever called and nothing is billed.
  * CLAUDE_CONFIG_DIR is a fresh directory under the run folder, so your real
    session history is untouched.
  * --safe-mode --bare --setting-sources '' --strict-mcp-config means none of
    your own settings, hooks, skills or MCP servers load. You are testing the
    binary, not your configuration.
  * --input-format stream-json lets one live process take several turns, which
    is what you need to test whether content can change mid-session.

Run it inside a scratch directory you are willing to delete:

    mkdir -p /tmp/bun-probe && cd /tmp/bun-probe
    cp probe.py .
    python3 probe.py /path/to/claude baseline --turns 2
    python3 probe.py /path/to/patched dynamic --turns 5 --file-states \\
        --marker-file '/tmp/bun-probe/reminder-{sid}.txt'
    python3 probe.py /path/to/patched tools --tool --tool-cycles 3 --turns 2 \\
        --marker-file /tmp/bun-probe/tool-reminder.txt

Each run writes request-N.json (the exact body sent) and summary.json (marker
counts per request) into ./<label>/.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import queue
import subprocess
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# The marker is a self-explanatory sentence on purpose. A bare token like
# "ZZPROBE-7f3a" has no source and belongs to no file the model read, so the
# model is right to treat it as a prompt injection -- we have watched one stop
# and ask the user whether to continue. Do not test with bare tokens.
MARKER_TEXT = ("This is the user-configured local test reminder: {tag}. "
               "No action is needed.")
TAGS = ("EPHEM_ALPHA", "EPHEM_BETA", "EPHEM_GAMMA")


def build_mock(run: Path, calls: list, args) -> http.server.ThreadingHTTPServer:
    """A minimal Anthropic-shaped SSE endpoint that records what it receives."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))

            if self.path.startswith("/v1/messages/count_tokens"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"input_tokens":100}')
                return
            if not self.path.startswith("/v1/messages"):
                self.send_error(404)
                return

            calls.append(body)
            (run / f"request-{len(calls)}.json").write_text(json.dumps(body, indent=2))

            # Optionally answer the first N requests with a tool call, so we can
            # observe the tool-result path as well as the plain chat path.
            use_tool = args.tool and len(calls) <= args.tool_cycles
            block = ({"type": "tool_use", "id": f"toolu_fixture_{len(calls)}",
                      "name": "Read", "input": {}}
                     if use_tool else {"type": "text", "text": ""})
            delta = ({"type": "input_json_delta",
                      "partial_json": json.dumps({"file_path": str(run / "fixture.txt")})}
                     if use_tool else
                     {"type": "text_delta", "text": "Local fixture response."})
            message = {"id": f"msg_fixture_{len(calls)}", "type": "message",
                       "role": "assistant", "content": [], "model": body["model"],
                       "stop_reason": None, "stop_sequence": None,
                       "usage": {"input_tokens": 100, "output_tokens": 1}}
            events = [
                ("message_start", {"type": "message_start", "message": message}),
                ("content_block_start",
                 {"type": "content_block_start", "index": 0, "content_block": block}),
                ("content_block_delta",
                 {"type": "content_block_delta", "index": 0, "delta": delta}),
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                ("message_delta",
                 {"type": "message_delta",
                  "delta": {"stop_reason": "tool_use" if use_tool else "end_turn",
                            "stop_sequence": None},
                  "usage": {"output_tokens": 5}}),
                ("message_stop", {"type": "message_stop"}),
            ]
            payload = "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n"
                              for n, d in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def rotate_marker(marker_path: Path, turn: int, file_states: bool) -> None:
    """Drive the file through: A -> B -> deleted -> whitespace -> C.

    This is the sequence that answers "can the content change inside one live
    process, and does a bad file fall back to a stale value or to nothing?"
    """
    if file_states and turn == 2:
        marker_path.unlink(missing_ok=True)
    elif file_states and turn == 3:
        marker_path.write_text("  \n")
    else:
        tag = TAGS[1] if turn < 4 else f"{TAGS[2]} 中文提醒"
        marker_path.write_text(MARKER_TEXT.format(tag=tag))


def main() -> int:
    ap = argparse.ArgumentParser(description="Probe Claude Code request bodies via a local mock.")
    ap.add_argument("binary")
    ap.add_argument("label", help="subdirectory name for this run's artifacts")
    ap.add_argument("--turns", type=int, default=2)
    ap.add_argument("--marker-file",
                    help="absolute path; '{sid}' is replaced with the session id. "
                         "When set, the env slot is configured as file:<path>.")
    ap.add_argument("--tool", action="store_true", help="answer early requests with a tool call")
    ap.add_argument("--tool-cycles", type=int, default=1)
    ap.add_argument("--file-states", action="store_true",
                    help="cycle the marker file through delete/whitespace states")
    ap.add_argument("--fork", action="store_true", help="send fork-boilerplate shaped input")
    ap.add_argument("--disabled", action="store_true", help="set the slot to 'false'")
    args = ap.parse_args()

    if Path(args.label).name != args.label or args.label in (".", ".."):
        ap.error("label must be a plain directory name")
    run = ROOT / args.label
    (run / "config").mkdir(parents=True, exist_ok=True)

    sid = str(uuid.uuid4())
    marker_path = Path(args.marker_file.replace("{sid}", sid)) if args.marker_file else None
    if marker_path is not None and not marker_path.is_absolute():
        ap.error("--marker-file must be an absolute path")

    calls: list = []
    server = build_mock(run, calls, args)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    literal = MARKER_TEXT.format(tag=TAGS[0])
    if marker_path:
        marker_path.write_text(literal)
    (run / "fixture.txt").write_text("Local read fixture.\n")

    # Start from an empty environment. Inheriting yours would drag in whatever
    # you have configured and make the result meaningless.
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "TMPDIR")}
    env.update({
        "CLAUDE_CONFIG_DIR": str(run / "config"),
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
        "ANTHROPIC_API_KEY": "local-fixture-key",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        # The other two slots stay off so only one variable is under test.
        "CLAUDE_CODE_TOASTY_THIMBLE": "false",
        "CLAUDE_CODE_SILENT_TURN_REMINDER": "false",
        "CLAUDE_CODE_GENTLE_PARASOL": (
            "false" if args.disabled
            else f"file:{args.marker_file}" if args.marker_file
            else literal),
    })

    cmd = [str(Path(args.binary).resolve()), "-p",
           "--safe-mode", "--bare",
           "--tools", "Read" if args.tool else "", "--allowedTools", "Read",
           "--model", "claude-sonnet-5", "--session-id", sid,
           "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--setting-sources", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
           "--system-prompt", "Local transport test. Respond briefly."]

    output: queue.Queue = queue.Queue()
    stderr = (run / "stderr.txt").open("w")
    proc = subprocess.Popen(cmd, cwd=run, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=stderr, text=True, bufsize=1)

    def pump():
        with (run / "stdout.jsonl").open("w") as out:
            for line in proc.stdout:
                out.write(line)
                out.flush()
                try:
                    output.put(json.loads(line))
                except ValueError:
                    pass
        output.put({"type": "eof"})

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()

    results, error = [], None
    try:
        for turn in range(args.turns):
            if marker_path and turn:
                rotate_marker(marker_path, turn, args.file_states)
            event = {"type": "user", "message": {
                "role": "user",
                "content": f"Local transport test turn {turn + 1}: reply briefly."}}
            if args.fork:
                event["message"]["content"] = [
                    {"type": "text", "text": "<fork-boilerplate>Local fork fixture.</fork-boilerplate>"}]
            proc.stdin.write(json.dumps(event) + "\n")
            proc.stdin.flush()

            deadline = time.monotonic() + 35
            while True:
                ev = output.get(timeout=max(0.01, deadline - time.monotonic()))
                if ev.get("type") == "result":
                    results.append({k: ev.get(k) for k in
                                    ("type", "subtype", "is_error", "num_turns")})
                    break
                if ev.get("type") == "eof":
                    raise RuntimeError("CLI exited before returning a result")
        proc.stdin.close()
        proc.wait(timeout=10)
    except Exception as exc:
        error = str(exc) or type(exc).__name__
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        reader.join(timeout=2)
        server.shutdown()
        server.server_close()
        stderr.close()

    summary = {"label": args.label, "sid": sid, "exit": proc.returncode, "error": error,
               "requests": len(calls), "results": results, "markers": []}
    for body in calls:
        messages = json.dumps(body["messages"])
        summary["markers"].append({t: messages.count(t) for t in TAGS})
    (run / "summary.json").write_text(json.dumps(summary, indent=2))

    print(json.dumps(summary, indent=2))
    for i, m in enumerate(summary["markers"], 1):
        print(f"request {i}: " + "  ".join(f"{t}={m[t]}" for t in TAGS))
    if error:
        print("\n--- stderr tail ---")
        print((run / "stderr.txt").read_text()[-2000:])
    return 1 if error else 0


if __name__ == "__main__":
    raise SystemExit(main())
