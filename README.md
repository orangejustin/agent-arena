# agent-arena

Run **Claude Code** and **Codex** on the *same task* in parallel, each in its own
isolated git worktree, then compare the diffs they produce. Pick the winner (or
merge best-of-both). Built to run on your **personal subscription plans**, not
per-token APIs.

## Why subprocess the CLIs (not the SDKs)

Anthropic's ToS restricts subscription/OAuth login to the **Claude Code CLI**
and Claude.ai. Orchestrators built on the **Agent SDK are expected to use an
API key** → per-token billing. So arena drives the CLI *binaries*:

- **Claude:** `claude -p "<task>" --permission-mode acceptEdits --output-format json`
  — uses your Max subscription. Arena strips `ANTHROPIC_API_KEY` /
  `ANTHROPIC_AUTH_TOKEN` from the env, because an API key, if set, **always wins
  and bills per-token** even when you're logged in.
- **Codex:** `codex exec --sandbox workspace-write -a never --json "<task>"`
  — uses your ChatGPT subscription.

## Prerequisites

```bash
# CLIs installed and logged in to your SUBSCRIPTIONS (not API keys):
claude          # then /login  (Max plan)
codex           # then sign in with ChatGPT

# (optional, most robust for headless) a long-lived Claude OAuth token:
export CLAUDE_CODE_OAUTH_TOKEN=$(claude setup-token)
```

## Usage

```bash
# preflight — are both CLIs installed and is the env safe?
python3 arena.py --check

# race them on a task against ~/OpenTrading-public
python3 arena.py "Add a --json output flag to `bin/ot quote`"

# pick repo / agents / timeout explicitly
python3 arena.py --repo ~/OpenTrading-public --agents claude,codex --timeout 1200 "..."
```

Each run writes to `runs/<timestamp>/`:

```
runs/20260619-141500/
  claude/   codex/        # the worktrees (kept, so you can inspect & accept)
  claude.stdout codex.stdout
  claude.diff   codex.diff
  report.md                # side-by-side summary table + final messages
```

## Skills (repo-scoped, not global)

Skills live in `skills/` **inside this repo** and are injected per run with
`--skills` — nothing is installed into your global Claude/Codex runtimes, so
other projects are unaffected and you control the token cost per run:

```bash
python3 arena.py --skills verify-before-done,minimal-diff "..."
```

Only the skills you name are added to the prompt. Add one by dropping a short
`name.md` in `skills/`. (SOPs there are inspired by
github.com/obra/superpowers, rewritten — not vendored.)

## Accept a winner

```bash
git -C ~/OpenTrading-public diff <base>..arena/claude/<runid>   # inspect
git -C ~/OpenTrading-public merge --no-ff arena/codex/<runid>   # take Codex's
```

## Roadmap (not built yet)

- **Objective scoring**: run `evals/` (`bin/ot`) inside each worktree and rank
  by result instead of eyeballing diffs. This is the highest-value next step.
- **Judge step**: a third headless call that reads both diffs and picks/merges.
- **N-way / best-of-k**: more than two agents, or the same agent k times.

## Caveats — read before scaling this up

- **Subscriptions have ceilings.** Running two agents in parallel ~doubles
  quota burn; Max/ChatGPT plans have rate + usage limits.
- **ToS gray zone.** Subscription plans are framed for interactive/personal use.
  Personal experimentation is fine; don't build a product on this.
- **Paused billing split.** Anthropic *planned* (June 15, 2026) to meter headless
  `claude -p` into a separate API-rate pool. Currently **paused** — monitor it.
- **Privacy.** `runs/` is gitignored. Keep it that way: never commit run
  logs/diffs from a private repo into anything public.
