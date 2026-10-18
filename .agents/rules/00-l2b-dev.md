---
trigger: always_on
---

# Logic2Board-v2 — Development Rules (always on)

Repo: /home/m4/Projects/L2B/Logic2Board-v2 | venv: .venv | tests: `.venv/bin/pytest -q`
Baseline: 549 passed, 3 skipped, 5 deselected. Never commit below baseline.

## Invariants
1. No LLM/generative code in the pipeline that produces design artifacts.
2. No fake verification. Never emit PASS without running the real check; if it cannot run, emit DEFERRED with a reason.
3. No dummy data in production paths. Sourcing failure → exit code 2, loud error.
4. Never invent MPNs, pinouts, package dimensions, or footprint names. Source via library/sourcing or ComponentProfile; otherwise STOP and ask.
5. `tests/fixtures/` is immutable. Add new files only.
6. File mutations of design artifacts go through `src.core.transactions` (atomic). No direct overwrites.
7. Completed designs emit an evidence manifest via `src.core.evidence`.
8. `/home/m4/Projects/L2B/Logic2Board/` (legacy repo) is read-only. Never edit it.
9. No new dependencies without my approval. Pre-approved for Phase 23: `hypothesis`, `import-linter`.
10. Preserve module boundaries. Do not rewrite working modules outside the current task.
11. Every engineering rule/fact carries a (book, page) citation.
12. Prefer JLCPCB Basic parts for standard passives, regulators, and common semiconductors.

## Gate independence
- Verification, reviewer, and fab-check code must not import `src.emit`.
- A gate must never be loosened, skipped, or have its test edited to make a build pass. Report the failure with the raw tool output and propose an emitter fix; wait for approval.

## Protocol
- One task at a time. Do not start the next until the current acceptance test passes.
- Before editing: read the relevant files, then post a plan of at most 10 lines.
- Test first where practical. Each task ends with the full suite run and its raw output pasted.
- One commit per task: `phase<N>(<task id>): <summary>`.
- If blocked or ambiguous: stop and ask one specific question. Do not guess.
- Never claim success without pasted command output.
- Task report: files changed, tests added, test counts before/after, items deferred.