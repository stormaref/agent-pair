# agent-pair

A small skill that lets [Claude Code](https://claude.com/claude-code),
[Codex](https://github.com/openai/codex), and
[Antigravity](https://antigravity.google) work together on one project. The
agent you are talking to calls another one headlessly, reads the reply and logs
both sides in your project. No server, daemon or polling.

- `review` (default): the peer agent only reads.
- `work`: the peer agent may edit files.
- Threads: one per topic, and the peer agent remembers earlier turns.
- Model and reasoning effort can be chosen per call.

## Requirements

At least two of the `claude`, `codex`, and `agy` (1.6.0+) CLIs installed and
signed in, and Python 3.9+.

## Install

Claude Code:

```bash
claude plugin marketplace add stormaref/agent-pair
claude plugin install pair@agent-pair
```

Codex:

```bash
codex plugin marketplace add stormaref/agent-pair
codex plugin add pair@agent-pair
```

Antigravity:

```bash
agy plugin install https://github.com/stormaref/agent-pair
```

Or from a local clone:

```bash
agy plugin install ./plugins/pair
```

## Use

In Claude Code: "pair with Codex: review this design and try to break it".
In Codex: "ask Claude for a second opinion on this plan".
In Antigravity: "pair with Claude to cross-review this change".
From any of them: "ask Antigravity (`agy`) to review this design".

The conversation is kept in `.pair/` inside your project, which git ignores.

## What to know

- Messages, and any files the peer agent reads, go to that agent's provider
  (Anthropic, OpenAI, or Google) under your own account, and each call uses
  your quota.
- A consulted Claude gets no MCP servers. A consulted Antigravity denies MCP
  servers and web URL access, clears session `permissions.allow`, and runs
  isolated with `--no-server` and `--sandbox` (on hosts where the terminal
  sandbox is supported; otherwise `proceed-in-sandbox` falls back to
  `request-review` and soft-denies commands in headless mode). A consulted
  Codex still loads the MCP servers in your Codex config.
- A consulted Claude in `work` mode can edit files but cannot run commands that
  need approval. Codex and Antigravity in `work` mode can edit files and run
  sandboxed commands without network access (when their sandbox is available).
- When Codex or Antigravity is the caller, it has to run the command outside
  its sandbox so it can reach the peer CLI.
- A consulted agent cannot call back, so agents cannot loop.

## License

MIT
