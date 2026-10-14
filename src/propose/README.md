# `src/propose` — Multi-Objective Design Proposal Engine

The `src/propose` module implements Logic2Board's automated power supply design engine (`l2b propose`). It takes electrical specifications ($V_{in}$, $V_{out}$, $I_{out}$), determines viable topologies, sources physical components, calculates external passives, verifies physics via PySpice simulations, and ranks solutions on a multi-objective Pareto frontier.

---

## Pipeline Architecture

```
User Specification (Vin_min, Vin_max, Vout, Iout)
                      │
                      ▼
            [Topology Selection]        ── Sizing equations & thermal dissipation checks
                      │
                      ▼
               [Part Sourcing]          ── Queries PartAggregator for real distributor ICs
                      │
                      ▼
             [Constraint Filter]        ── Filters by package, basic parts, cost thresholds
                      │
                      ▼
               [Passive Sizing]         ── Calculates Cin, Cout, L, feedback resistors
                      │
                      ▼
              [Pareto Frontier]         ── Multi-objective optimization (cost, stock, efficiency)
                      │
                      ▼
            [Adversarial Review]        ── Thermal checks, dropout margins, duty limits
                      │
                      ▼
            [SPICE Verification]        ── PySpice transient/DC simulation (ripple, settling)
                      │
                      ▼
              [KB Rule Checks]          ── Citation-grounded rules from data/knowledge.db
                      │
                      ▼
              DesignProposal(s)         ── Emitted to CLI or JSON
```

---

## Subsystems

1. **Topology & Sizing Engine (`engine.py`)**:
   - `select_topology()`: Deterministic selection between LDO, buck, boost, or buck-boost based on voltage ratios and thermal limits.
   - Sizing formulas: Computes inductor ripple ratio $\Delta I_L$, minimum inductance, output ripple capacitance $C_{out}$, and feedback divider ratio.

2. **Multi-Objective Pareto Ranking (`pareto.py`)**:
   - Computes normalized scores for cost, availability, simplicity, and efficiency.
   - Identifies non-dominated proposals across weight vectors: Lowest Cost, Mid-Tier Cost (JLCPCB Basic), and Best Availability.

3. **SPICE Behavioral Simulation (`simulate.py`)**:
   - Executes automated PySpice / ngspice circuits:
     - LDO: DC sweep and load regulation checks.
     - Buck / Boost: Transient analysis with load step, measuring ripple percentage and settling time.
   - Includes lazy ngspice reference check (`check_ngspice_available()`) to verify simulator accuracy before running proposals.

4. **Adversarial Review (`adversarial.py`)**:
   - Actively tries to disprove proposals: computes junction temperature $T_j = T_a + P_d \times R_{\theta JA}$, checks dropout voltage at lowest $V_{in}$, flags duty cycle extremes ($D > 0.85$ or $D < 0.10$).

5. **Knowledge Base Rule Checking (`rules.py`)**:
   - Matches proposal topology against textbook recommendations in `data/knowledge.db`, extracting specific requirements (e.g., input cap proximity, ground via count) with `(book, page)` citations.

6. **Constraint Iteration (`iterate.py`)**:
   - Filters candidate proposals against user constraints: `--constrain jlcpcb_basic_only=true`, `--constrain max_cost_per_unit=0.50`, etc.
