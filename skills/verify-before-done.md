---
name: verify-before-done
description: Don't claim the task is complete without proving it runs.
---

# Verify before done

- Before reporting success, actually run the relevant check: the test suite, a
  build, or the specific command this change affects.
- Include the command you ran and its real output as evidence. No output, no claim.
- If you could not run it, say so explicitly and say why — never imply it passed.
- A change that "should work" is not done. A change you watched work is done.
