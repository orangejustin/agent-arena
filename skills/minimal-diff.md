---
name: minimal-diff
description: Change only what the task requires; leave everything else untouched.
---

# Minimal diff

- Touch only the files and lines the task needs. Do not reformat, rename, or
  "tidy" unrelated code.
- No drive-by refactors, no dependency bumps, no comment churn outside the change.
- Prefer the smallest edit that fully solves the task.
- Smaller diffs are easier to review, to compare against another agent's attempt,
  and to merge without conflicts.
