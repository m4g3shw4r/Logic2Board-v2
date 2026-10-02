# Session Handoff — paused 2026-10-03, resume 2026-10-10

## Where we are

- **HEAD:** `79e3d15` — "Phase 12.1: Make the proposer real"
- **Baseline before this commit:** `a890416`
- **Tests:** 314 passing (Phase 11.3 baseline was 298)
- **Working tree:** clean

## What was just committed

Phase 12.1 replaced the mocked Phase 12 proposer with real implementations:

- `src/propose/engine.py` — `propose_designs()` now queries `PartAggregator`
- `src/propose/simulate.py` — real PySpice behavioral netlists (LDO: DC sweep,
  buck/boost: transient with load step)
- `src/propose/rules.py` — extracts deduplicated rule sentences from
  `data/knowledge.db` with book+page citations
- `l2b propose --constrain` — constraints change the output (verified)

## Verified working (live)

- `l2b propose --vin 5 --vout 3.3 --iout 0.5` → 2 proposals,
  real LCSC parts (MC34063 $0.1049, TPS54302DDCR $0.3029)
- `--constrain jlcpcb_basic_only=true` → narrows to 1 proposal
- `--constrain max_cost_per_unit=0.001` → exit 1, SpecInfeasibleError

## Known issues (Phase 12.2 target list)

1. **Filter too aggressive.** LCSC returns 50 candidates for
   `"buck converter 5.0V 0.5A"`, `is_valid_regulator` in `engine.py`
   keeps only 2. Need to find which check rejects the other 48 and fix.
   Likely culprits: Vout/Vin/Iout regex parsing, description keyword list,
   `bad_types` substring matching.

2. **SPICE settling time reads 0.00ms.** Manual experiments with the same
   buck netlist and 5ms load step produced 0.1–1ms. Load step is not
   firing or the measurement window is wrong.

3. **`Unsupported Ngspice version 47` on every sim.** Cosmetic —
   PySpice 1.5 hardcodes supported versions up to ~34, ngspice-47 loads
   anyway and basic sims work. Plan: add a reference RC circuit check
   at simulate.py init; abort if reference fails.

4. **Per-proposal rationale missing.** Both proposals currently show the
   topology-selection rationale (LDO thermal check). Each proposal needs
   its own — why this part over the others.

5. **"Highest efficiency" label has no efficiency data behind it.**
   Either rename (proxy: JLC basic + price tier) or add real efficiency
   data from a curated table.

6. **Bogatin p.22 KB rule passed without keyword match.** Check the
   filter in `rules.py`. Rule should be checkable, not general advice.

## Environment state

- venv at `.venv/`, activated via `.venv/bin/activate.fish`
- ngspice: **47** (system)
- PySpice: **1.5**
- numpy: 2.5.3
- scipy: 1.18.1
- Library data: `library/` exists locally, gitignored except manifest

## Next session plan (Phase 12.2)

Six tasks, all in `src/propose/` and `src/cli/main.py`:

0. Add ngspice reference check to `simulate.py` (RC circuit, known answer)
1. Fix candidate filter (target: ≥10 pass from same query)
2. Fix SPICE settling measurement (target: 0.05–2ms, not 0.00ms)
3. Add per-proposal rationale field
4. Rename or justify "Highest efficiency"
5. Tighten KB rule filter

No new dependencies. All 314 tests must still pass. New tests: 5–10.

Deferred to a later phase:
- Pinning ngspice / PySpice versions
- Real efficiency data for ICs
- Curated component parameter database

## Open questions to answer before Phase 12.2

1. **What is Phase 13?** No roadmap document exists in the repo.
   Before starting 12.2, decide whether to create `docs/ROADMAP.md`
   capturing phases 1–N and the intent for 13+.
2. **Is this repo pushed to a remote?** If not, set one up.

## Resume command

```fish
cd /home/m4/Projects/L2B/Logic2Board-v2
source .venv/bin/activate.fish
git log --oneline -3
git status
pytest --tb=short -q 2>&1 | tail -20

Expected: HEAD at 79e3d15, working tree clean, 314 passing.

## Step 4 — Commit the handoff doc

```fish
git add HANDOFF.md
git commit -m "Add session handoff doc (paused 2026-10-03, resume 2026-10-10)"
git push origin main  # if remote configured
Step 5 — Sanity check on resume day
On Oct 10, before doing anything else:

fish
cd /home/m4/Projects/L2B/Logic2Board-v2
source .venv/bin/activate.fish
pytest --tb=short -q 2>&1 | tail -20
If 314 tests still pass, the environment survived the pause and you can jump straight into Phase 12.2. If something broke (dependency drift, ngspice updated by the system, etc.), that's the first thing to fix.
