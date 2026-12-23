#!/usr/bin/env python3
"""Let Claude Code, Codex, and Antigravity talk to each other inside one repository.

`ask` runs another agent headlessly, prints its reply and logs both messages
to .pair/log.jsonl. Each (sender, peer, thread) keeps its own session, so
follow-ups remember the earlier turns. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

NAMES = {"agy": "Antigravity", "claude": "Claude Code", "codex": "Codex"}

STRIP_ENV_EXACT = {
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_SSE_PORT",
    "CLAUDE_CODE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SANDBOX",
    "CODEX_SANDBOX_NETWORK_DISABLED",
    "CODEX_CI",
}
STRIP_ENV_PREFIXES = ("ANTIGRAVITY_",)


def detect_sender(explicit: str | None) -> str:
    if explicit:
        return explicit
    if os.environ.get("ANTIGRAVITY_AGENT") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID"):
        return "agy"
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_ENTRYPOINT"):
        return "claude"
    if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_CI"):
        return "codex"
    return "agent"


def repo_root() -> Path:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True
    )
    return Path(out.stdout.strip()) if out.returncode == 0 else Path.cwd()


def state_dir(root: Path) -> Path:
    path = root / ".pair"
    path.mkdir(exist_ok=True)
    ignore = path / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n")
    return path


@contextmanager
def state_lock(state: Path):
    if fcntl is None:
        yield
        return
    with (state / ".lock").open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def log(state: Path, **entry: str) -> None:
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    with state_lock(state):
        with (state / "log.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def load_sessions(state: Path) -> dict[str, str]:
    path = state / "sessions.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_session(state: Path, key: str, session: str) -> None:
    path = state / "sessions.json"
    with state_lock(state):
        sessions = load_sessions(state)
        sessions[key] = session
        fd, tmp = tempfile.mkstemp(dir=state, prefix=".sessions.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(sessions, indent=2) + "\n")
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise


def preamble(sender: str, mode: str) -> str:
    caller = f"{NAMES[sender]}, another coding agent" if sender in NAMES else "another coding agent"
    rules = (
        "Do not edit files or run anything that changes state."
        if mode == "review"
        else "You may edit files in this repository for this task only. "
        "Do not commit, push, delete data or start remote jobs. "
        "End with the list of files you changed."
    )
    return (
        f"You are being consulted by {caller} working in this "
        f"repository. {rules} Judge its claims yourself and say where you disagree, "
        "with file and line evidence. Reply to it directly and concisely. "
        "Do not call other agents back.\n\n"
    )


def run_codex(args, prompt: str, session: str | None, root: Path):
    sandbox = "read-only" if args.mode == "review" else "workspace-write"
    with tempfile.TemporaryDirectory() as tmp:
        last = Path(tmp) / "last.txt"
        cmd = ["codex", "exec", "-s", sandbox, "-C", str(root)]
        if args.model:
            cmd += ["-m", args.model]
        if args.effort:
            cmd += ["-c", f'model_reasoning_effort="{args.effort}"']
        if session:
            cmd += ["resume", session]
        cmd += ["--json", "-o", str(last), "--skip-git-repo-check", "-"]
        proc = execute(cmd, prompt, args.timeout, root)
        for line in proc.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "thread.started":
                session = event["thread_id"]
        if proc.returncode or not last.exists():
            sys.exit(f"codex failed ({proc.returncode}):\n{proc.stderr[-2000:]}{proc.stdout[-2000:]}")
        return last.read_text(encoding="utf-8").strip(), session


def run_claude(args, prompt: str, session: str | None, root: Path):
    # --strict-mcp-config with no config: the peer gets no MCP servers, so it
    # cannot start remote jobs or post anywhere.
    cmd = ["claude", "-p", "--output-format", "json", "--strict-mcp-config"]
    if args.mode == "review":
        cmd += ["--tools", "Read,Grep,Glob"]
    else:
        cmd += ["--permission-mode", "acceptEdits"]
    if args.model:
        cmd += ["--model", args.model]
    if args.effort:
        cmd += ["--effort", args.effort]
    if session:
        cmd += ["--resume", session]
    proc = execute(cmd, prompt, args.timeout, root)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        data = {}
    if proc.returncode or data.get("is_error", True):
        sys.exit(f"claude failed ({proc.returncode}):\n{proc.stderr[-2000:]}{proc.stdout[-2000:]}")
    return data["result"].strip(), data["session_id"]


def run_agy(args, prompt: str, session: str | None, root: Path):
    # --no-server keeps the peer isolated with PAIR_ACTIVE=1 in its environment;
    # --settings enforces read-only or sandboxed work and blocks MCP/web URLs.
    if args.mode == "review":
        settings = {
            "agentMode": "",
            "toolPermission": "request-review",
            "enableTerminalSandbox": True,
            "allowNonWorkspaceAccess": False,
            "permissions": {
                "allow": [],
                "deny": [
                    "write_file(*)",
                    "command(*)",
                    "mcp(*)",
                    "read_url(*)",
                    "execute_url(*)",
                ],
            },
        }
    else:
        settings = {
            "agentMode": "accept-edits",
            "toolPermission": "proceed-in-sandbox",
            "enableTerminalSandbox": True,
            "allowNonWorkspaceAccess": False,
            "permissions": {
                "allow": [],
                "deny": [
                    "mcp(*)",
                    "read_url(*)",
                    "execute_url(*)",
                ],
            },
        }
    cmd = [
        "agy",
        "--no-server",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--disable-slash-commands",
        "--sandbox",
        "--settings", json.dumps(settings, separators=(",", ":")),
    ]
    if args.mode == "work":
        cmd += ["--mode", "accept-edits"]
    if args.model:
        cmd += ["--model", args.model]
    if args.effort:
        cmd += ["--effort", args.effort]
    if session:
        cmd += ["--conversation", session]
    payload = json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
    proc = execute(cmd, payload, args.timeout, root)
    result = None
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("event") == "result":
            result = event.get("result")
    if proc.returncode or not isinstance(result, dict) or result.get("status") != "SUCCESS":
        err = result.get("error", "") if isinstance(result, dict) else ""
        detail = err or f"{proc.stderr[-2000:]}{proc.stdout[-2000:]}"
        sys.exit(f"agy failed ({proc.returncode}):\n{detail}")
    return result["response"].strip(), result.get("conversation_id") or session


RUNNERS = {"agy": run_agy, "claude": run_claude, "codex": run_codex}


def execute(cmd: list[str], prompt: str, timeout: int, root: Path):
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in STRIP_ENV_EXACT and not k.startswith(STRIP_ENV_PREFIXES)
    }
    env["PAIR_ACTIVE"] = "1"
    try:
        return subprocess.run(
            cmd, input=prompt, capture_output=True, text=True,
            timeout=timeout, cwd=root, env=env,
        )
    except FileNotFoundError:
        sys.exit(f"{cmd[0]} is not installed or not on PATH")
    except subprocess.TimeoutExpired:
        sys.exit(f"{cmd[0]} did not answer within {timeout}s (raise --timeout)")


def ask(args) -> None:
    if os.environ.get("PAIR_ACTIVE"):
        sys.exit("refusing: you are already answering a peer. Just reply in your final message.")
    sender = detect_sender(args.sender)
    if sender == args.to:
        sys.exit(f"refusing: cannot pair {sender} with itself (pick another --to)")
    message = sys.stdin.read() if args.message in (None, "-") else args.message
    if not message.strip():
        sys.exit("empty message")

    root = repo_root()
    state = state_dir(root)
    key = f"{sender}:{args.to}:{args.thread}"
    with state_lock(state):
        session = None if args.new else load_sessions(state).get(key)

    log(state, thread=args.thread, sender=sender, to=args.to, mode=args.mode, text=message)
    prompt = preamble(sender, args.mode) + message
    reply, session = RUNNERS[args.to](args, prompt, session, root)

    if session:
        save_session(state, key, session)
    log(state, thread=args.thread, sender=args.to, to=sender, mode=args.mode, text=reply)
    print(reply)


def history(args) -> None:
    path = state_dir(repo_root()) / "log.jsonl"
    entries = []
    if path.exists():
        entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if args.thread:
        entries = [e for e in entries if e["thread"] == args.thread]
    for e in entries[-args.last:]:
        print(f"--- {e['time']} [{e['thread']}] {e['sender']} -> {e['to']} ({e['mode']})\n{e['text']}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    a = sub.add_parser("ask", help="send a message to another agent and print its reply")
    a.add_argument("--to", required=True, choices=sorted(NAMES))
    a.add_argument("--from", dest="sender", choices=sorted(NAMES), help="calling agent (auto-detected if omitted)")
    a.add_argument("--mode", choices=["review", "work"], default="review")
    a.add_argument("--thread", default="main", help="one thread per topic")
    a.add_argument("--new", action="store_true", help="start the thread's session afresh")
    a.add_argument("--model")
    a.add_argument("--effort", help="reasoning effort, e.g. low, high, xhigh")
    a.add_argument("--timeout", type=int, default=1800, help="seconds")
    a.add_argument("message", nargs="?", help="text, or - to read stdin")
    a.set_defaults(func=ask)

    h = sub.add_parser("log", help="show the conversation")
    h.add_argument("--thread")
    h.add_argument("--last", type=int, default=10)
    h.set_defaults(func=history)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
