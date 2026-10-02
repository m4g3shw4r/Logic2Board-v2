# Rule: Mandatory Verification Prior to Declaring Completion

## Principle
The agent must **NEVER** declare a hardware design, schematic modification, layout change, or routing step complete without rigorous, multi-domain verification.

## Enforcement
1. **Schematic Changes**:
   - Must execute `run_erc` with 0 unaddressed error-level violations.
   - All signal nets must be properly terminated or flagged with no-connect symbols.

2. **Physical Layout Changes**:
   - Must execute `validate_outline` to confirm closed-loop, non-branching `Edge.Cuts` contour.
   - Must execute `run_drc` in isolated staging to verify 0 clearance, annular ring, track width, or unrouted airwire violations.
   - Must execute `reconcile_circuit` to confirm 100% parity between schematic references and physical footprints.

3. **High-Speed & Differential Signals**:
   - If differential pairs are routed, `analyze_differential_pairs` must be called to verify that skew is within defined tolerance ($0.1\text{ mm}$ default).

4. **Zero-Tolerance Policy on Skipping DRC**:
   - DRC results must be explicitly inspected and summarized for the user.
   - Suppressing or ignoring DRC errors without user instruction is strictly prohibited.
