# skills/ — repo-scoped SOPs

These are **not** installed into your global Claude/Codex runtimes. They live
here, version-controlled with agent-arena, and the orchestrator injects only the
ones you name into each agent's prompt at run time:

```bash
python3 arena.py --skills verify-before-done,minimal-diff "your task"
```

Why this instead of a global install:
- only the skills you select are added to the prompt → bounded, opt-in token cost
- nothing leaks into your other projects, so no surprise auto-invocation
- both claude and codex receive the *same* SOP → their outputs stay comparable

Add a skill by dropping a short `name.md` here. Keep them tight — every line is
tokens paid on every run that injects them.

SOPs here are inspired by https://github.com/obra/superpowers (rewritten, not
vendored).
