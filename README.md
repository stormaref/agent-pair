# claude-codex-pair

A small skill that lets [Claude Code](https://claude.com/claude-code) and
[Codex](https://github.com/openai/codex) work together on one project. The agent
you are talking to calls the other one headlessly, reads the reply and logs both
sides in your project. No server, daemon or polling.

- `review` (default): the other agent only reads.
- `work`: the other agent may edit files.
- Threads: one per topic, and the other agent remembers earlier turns.
- Model and reasoning effort can be chosen per call.

## Requirements

Both the `claude` and `codex` CLIs installed and signed in, and Python 3.9+.

## Install

Claude Code:

```bash
claude plugin marketplace add stormaref/claude-codex-pair
claude plugin install pair@claude-codex-pair
```

Codex:

```bash
codex plugin marketplace add stormaref/claude-codex-pair
codex plugin add pair@claude-codex-pair
```

## Use

In Claude Code: "pair with Codex: review this design and try to break it".
In Codex: "ask Claude for a second opinion on this plan".

The conversation is kept in `.pair/` inside your project, which git ignores.

## What to know

- Messages, and any files the other agent reads, go to that agent's provider
  (Anthropic or OpenAI) under your own account, and each call uses your quota.
- A consulted Claude gets no MCP servers. A consulted Codex still loads the MCP
  servers in your Codex config.
- A consulted Claude in `work` mode can edit files but cannot run commands that
  need approval.
- When Codex is the caller, it has to run the command outside its sandbox so it
  can reach Claude.
- A consulted agent cannot call back, so the two cannot loop.

## License

MIT
