# CDCL(T) Optimization Playbook

Everything the four source papers say about making a CDCL(T) SMT solver fast,
extracted, organized, and converted into an AutoResearch experiment program.

Sources (in `papers/`):
- **[JACM06]** Nieuwenhuis, Oliveras, Tinelli — *Solving SAT and SAT Modulo Theories: from Abstract DPLL to DPLL(T)*, JACM 2006 (`NieOT-JACM-06_DPLLT.pdf`)
- **[HB21]** Barrett, Sebastiani, Seshia, Tinelli — *Satisfiability Modulo Theories*, Handbook of Satisfiability 2nd ed. 2021, ch. 33 (`BSST21_SMT_HandbookChapter.pdf`)
- **[SIMPLEX06]** Dutertre, de Moura — *A Fast Linear-Arithmetic Solver for DPLL(T)*, CAV 2006 (`DutertreDeMoura-06_SimplexDPLLT.pdf`)
- **[Z3-08]** de Moura, Bjørner — *Z3: An Efficient SMT Solver*, TACAS 2008 (`DeMouraBjorner-08_Z3.pdf`)

---

## Part 1 — The optimization catalog

### A. The CDCL(X) engine core (what "state of the art" meant then and still means)

| Technique | What the papers say | Source |
|---|---|---|
| Two-watched-literal propagation | Standard BCP scheme; explicitly named as the implementation of UnitPropagate in the concrete DPLL(T) system | [JACM06 §4.2, §6] |
| First-UIP conflict analysis | Backjump clause computed by backwards resolution over the implication graph, resolving in reverse chronological order until exactly one literal of the current decision level remains | [JACM06 §2.3, Ex. 2.6; HB21 §33.4.3.5] |
| VSIDS-like decision heuristic | Activity-based variable ordering; "the choice of the decision literal has a strong impact" | [JACM06 §4.2, §6] |
| Phase caching | Case-split polarity guided by cached phase (Z3: "phase caching for guiding case splits") | [Z3-08 §3] |
| Non-chronological backtracking | Backjump to the highest level where the learned clause would have changed the search | [JACM06 §2; Z3-08 §3] |
| Restarts with **increasing periodicity** | Required for correctness in the abstract framework: apply Restart only when limits (conflicts, new units) are reached, and *increase the limit periodically* | [JACM06 §4.2] |
| Clause deletion / T-Forget | Remove learned clauses by activity = number of times involved in conflicts since last restart; separate policies can be used for Boolean lemmas vs theory lemmas | [JACM06 §4.2, §4.4] |
| Partial-assignment termination | Don't force total assignments: a T-consistent *partial* model may satisfy φ while many of its *total* extensions are T-inconsistent. Monitor satisfaction of original clauses and stop at partial models — saves entire subtrees of useless theory calls | [HB21 §33.4.3.6] |

### B. The theory-solver API contract (get this exactly right, everything else builds on it)

The contract (both papers agree; [SIMPLEX06 §2.1] gives the precise API):

- `Assert(γ)` → `ok` or `unsat(Γ)`. **Sound but not required to be complete** — cheap checks only.
- `Check()` → `ok` (creates a checkpoint) or `unsat(Γ)`. **Must be sound and complete.**
- `Backtrack()` → restore state at the top checkpoint. Must be *cheap*.
- `Propagate()` → list of `(Γᵢ, γᵢ)` with `Γᵢ ⊆ α ⊨ γᵢ`. Sound, **not required to be exhaustive**.
- Explanations: an inconsistent subset Γ ⊆ α. **Minimal explanations are critical** — dramatic
  differences measured between solvers producing them (Simplics/Yices) and not (ICS).
- Batch mode: several `Assert` calls followed by one `Check` lets Assert stay cheap.
- [JACM06 §4.1] version: notify set-true / undo-n literals; return T-consequences of the
  current assignment; produce justification (explanation) for each propagated literal on demand;
  on inconsistency, identify the *subset* `{l₁…lₙ} ⊆ M` that is T-inconsistent.
- Incrementality requirement, stated as a performance law [JACM06 §3]: processing one
  additional literal must be (on average) faster than re-processing all previous literals from scratch.

### C. Theory propagation — the single biggest lever, with fine print

1. **It is the biggest lever.** With theory propagation on vs off, both runtime *and* number of
   decisions drop by orders of magnitude (log-scale plots) on theory-heavy suites
   (fisher6-mutex). Barcelogic won all 4 SMT-COMP'05 divisions it entered (EUF, IDL, RDL,
   UFIDL) largely on this. [JACM06 §6.1–6.2]
2. **But it is not free, and exhaustive is not always best.** In EUF, detecting all *negative*
   equality consequences is very expensive while *positive* equalities propagate cheaply via
   congruence closure → non-exhaustive strategy wins. [JACM06 §4.4]
3. **In arithmetic, heuristic propagation beats full propagation.** Simplics data: full
   propagation (with pivoting) is "just too expensive"; no propagation is also poor; the
   cheap, incomplete, pivot-free *heuristic* propagation is clearly superior. [SIMPLEX06 §2.3, Fig. 1]
4. **Cheap forms that pay off** [SIMPLEX06 §4.5]:
   - *Unate propagation*: asserted `xᵢ ≥ cᵢ` implies any unassigned atom `xᵢ ≥ c'` with `c' < cᵢ`,
     and `¬(xᵢ ≤ u)` for `u < cᵢ`.
   - *Bound refinement*: from a tableau row `xᵢ = Σ aᵢⱼxⱼ`, derive new bounds on `xᵢ` from the
     bounds on nonbasics; may imply unassigned elementary atoms. Works on any row combination
     of A, not just tableau rows. (Cited in the conclusion as having "a big impact".)
5. **Adaptive on/off switch**: compute the percentage of conflicts caused by theory
   propagations; if very low, switch propagation off or make it lazier, on the fly.
   [JACM06 §6.2]
6. **Explanations must be computed lazily — the 250:1 rule.** Measured across all SMT-LIB
   EUF/RDL/IDL/UFIDL formulas: theory propagations outnumber resolution steps that need
   explanations by ~250× on average (range 20–1500×). Eager explanation generation (MathSAT
   style) wastes ~249 of every 250 lemmas, in both solver time and clause-DB maintenance.
   Compute each explanation only when conflict analysis actually asks for it; store it as a
   passive clause (or just the recipe) if it comes free. [JACM06 §5.1]

### D. Conflict analysis with theory-propagated literals (the subtle completeness trap)

- Too-new explanations (using literals assigned *after* the propagated one) create cycles in
  the implication graph and make backwards resolution loop forever.
  **Fix: require every literal in the explanation of `l` to be older than `l`** (state `M l N`: the
  explanation must come from `M`). Theorem 5.2: with only this restriction, a backjump clause
  is always reachable. [JACM06 §5.2, Thm 5.2]
- Too-old explanations are *harmless*: resolution still terminates and still yields a clause
  with exactly one literal of the current decision level. (No UIP in the graph is fine; the
  resolution process is what matters, not the graph shape.) [JACM06 §5.2]
- Implementation trick from the difference-logic solver: annotate each added edge with its
  insertion number `m`; when explaining a literal entailed via edge `m`, search only through
  edges with insertion number ≤ m. Solves both correctness (no too-new) and efficiency. [JACM06 §4.3]
- Backtracking in the theory solver: a naive trail stack of edges + their consequences was
  measured as the best option ("with negligible cost"). [JACM06 §4.3]

### E. Theory lemma engineering

- Never learn the "negation of the whole model" lemma — it can contain thousands of literals
  and is nearly useless. Always demand a *small* inconsistent subset. [JACM06 §3, Ex. 3.1]
- Theory lemmas are especially effective when *small*. [JACM06 §3]
- Learning a theory lemma from every T-inconsistency (even when it is not the backjump
  clause) prevents the same inconsistency from recurring — worth doing selectively. [JACM06 §4.4]
- In exhaustive-propagation mode, theory lemmas (clauses valid in T alone) are never needed
  for completeness — don't learn them there. [JACM06 §4.2]
- Mixed Boolean+theory conflict clauses: from a theory conflict clause, continue backwards
  resolution through the implication graph (including T-deduction clauses as antecedents) to
  1UIP; you may learn *both* the pure theory clause and the mixed one. [HB21 §33.4.3.5, Ex. 33.4.2]
- A generalization: learned clauses may contain *new* atoms (beyond the input formula's),
  used selectively to improve delayed theory combination. [HB21 §33.4.3.5]

### F. Building the arithmetic theory solver (the part everyone gets wrong first)

The [SIMPLEX06] architecture — the one Yices and Z3 adopted:

1. **Rewrite Φ into Φ_A ∧ Φ'**: every non-variable linear term on the left of an atom gets a
   slack `sᵢ`; Φ_A is the *fixed* equality system `Ax = 0`; Φ' contains only elementary atoms
   `y ∝ b`. Then solving is: does a β exist with `Ax = 0`, `lⱼ ≤ β(xⱼ) ≤ uⱼ`?
2. **The matrix A never changes.** No rows are ever added or removed. Asserting an atom only
   tightens a bound. This kills the main cost of classic incremental Simplex (row add/remove,
   slack create/delete, bookkeeping, pivoting during backtracking).
3. **Backtracking = restoring bounds from a stack.** Save old `lᵢ`/`uᵢ` on every Assert; only one
   assignment β needs to be stored (the last successful Check's, which is a model for all
   previous checkpoints). No pivoting on backtrack. "Backtracking is very cheap."
4. **Check() = dual Simplex with Bland's rule.** Pick the smallest violating basic variable,
   pivot with the smallest compensating nonbasic, update values in one pass
   (`pivotAndUpdate`). Bland's rule guarantees termination (not speed — the *total order*
   on variables is a tuning knob).
5. **Minimal explanations come out of the algorithm for free**: when basic `xᵢ` cannot move
   (all N⁺ at upper bounds, all N⁻ at lower bounds), the explanation is exactly
   `Γ = {xⱼ ≤ uⱼ : j ∈ N⁺} ∪ {xⱼ ≥ lⱼ : j ∈ N⁻} ∪ {xᵢ ≥ lᵢ}` — and it is minimal.
6. **Presimplification**: eliminate (by Gaussian elimination) any variable not occurring in an
   elementary atom of Φ'. Can shrink the matrix significantly before search starts.
7. **Fewer slacks**: two-sided constraints like `1 ≤ x + 3y ≤ 4` need *one* slack here vs two
   in classic incremental Simplex.
8. **Strict inequalities via infinitesimals**: work in ℚ_δ (pairs (c,k) meaning c + kδ) instead of
   computing δ; `x > l` becomes `x ≥ l + δ`. No change to the core algorithm.
9. **Integers**: branch-and-cut — branch-and-bound in ℚ_δ + Gomory cuts; the cuts
   "dramatically accelerate convergence" (critical, not optional).
10. **Disequalities**: zero-detection consumed up to 30% of Simplics' time. Replace `t ≠ 0`
    with `(t < 0) ∨ (t > 0)` — the extra case splits are cheaper than the detection. After this
    rewrite, Simplics solved 6 benchmarks it otherwise could not.
11. Results: this solver (prototype → Yices) beat every SMT-COMP'05 competitor overall
    (1281 solved / 62 failed vs Yices' 1114/229, MathSAT's 1109/234) — *including* on
    difference-logic benchmarks, beating solvers specialized for that fragment. Attributed to:
    efficient backtracking, presimplification, and bound-refinement propagation.

### G. Theory combination (two or more theory solvers)

- **Nelson-Oppen** is the baseline: exchange interface equalities `eᵢⱼ`; deterministic if both
  solvers are convex, nondeterministic case-splitting otherwise. [HB21 §33.6]
- **Delayed Theory Combination (DTC)**: don't require eᵢⱼ-deduction from the theory solvers at
  all. Let the DPLL engine decide/guess the truth of interface equalities (they become ordinary
  case splits), feed each Tᵢ-solver only its own pure literals + the eᵢⱼ's. Trade solver
  deduction effort for Boolean search; the better the conflict sets (fewer redundant
  disequalities), the fewer extra branches. Implemented in MathSAT, Yices (eᵢⱼ generated
  on demand), Z3 (Boolean search on eᵢⱼ driven by the model under construction).
  [HB21 §33.6.3]
- **Splitting on demand**: the theory solver may *demand* case splits on fresh literals (even
  with fresh constants) instead of deciding internally, via Extended T-Learn; needs a
  suitable literal-generating function (literal-boundedness proof per theory) for
  soundness+termination. "Can result in drastically simpler theory solvers." Used by
  CVC/CVC Lite/CVC3. Centralizes all case splitting in the SAT engine. [HB21 §33.5.2]
- **Layered theory solvers**: stratify T into layers L₀ ⊂ L₁ ⊂ … of increasing
  power/expense; always try to refute at the cheapest layer first; pass inferred
  (dis)equalities *down* the layers to guide them. Most reasoning stays in cheap layers.
  [HB21 §33.5.3]
- **Ackermann's expansion** as the alternative preprocessing: eliminate function symbols by
  instantiating congruence axioms. [HB21 §33.6.4]
- **Z3's model-based combination**: incrementally reconcile the models maintained by each
  theory instead of exchanging all implied equalities. [Z3-08 §3]

### H. Preprocessing and static reasoning (cheap, do it first)

- **Normalize T-atoms** so T-equivalent literals become syntactically identical: drop dual
  operators (`x < y` → `¬(x ≥ y)`), flatten associativity, sort operand orders, exploit
  T-specific rules (`x ≤ 3` ≡ `x < 4` over integers). Prevents trivially-unsatisfiable
  assignments from ever being generated. [HB21 §33.4.3.1]
- Difference-logic canonical form: impose a canonical orientation (e.g., smaller constant on
  the left) so `b ≤ a − 3` is *detected as the negation* of `a ≤ b + 2` and mapped to one
  variable + its negation. [JACM06 §4.3]
- **Static learning**: detect a priori small T-inconsistent atom sets (incompatible values,
  congruence triples, transitivity triples, equivalence pairs) and add their negations as
  clauses *before* search. Refers only to existing atoms (no search-space growth); purely a
  pruning device; "significant speed-ups". [HB21 §33.4.3.2]
- **Z3's pipeline**: efficient incomplete simplifier with contextual simplification
  (`x = 4 ∧ q(x)` → `x = 4 ∧ q(4)`), then a compiler to clauses + congruence-closure nodes. [Z3-08 §3]
- **Pure-literal filtering**: before handing an assignment to a T-solver, drop literals whose
  atom occurs only with the opposite polarity in the input. Can turn T-unsat checks into
  T-sat (stop early), speeds up checks, yields smaller conflict sets; in particular avoids
  splitting disequalities that occur only positively. [HB21 §33.4.3.7]

### I. Quantifiers, E-matching, and search-space hygiene

- Instantiate ∀-quantifiers via **triggers**: find ground term subterm s and trigger t ⊇ x with
  t[x/s] =_T g; implemented with E-matching over the E-graph. Heuristic and incomplete but
  what actually works. [HB21 §33.7.2]
- **Relevancy propagation**: many atoms are don't-cares; Z3 refuses to assign/propagate
  them for expensive theories (bit-vectors) and for quantifier instantiation. [Z3-08 §3]
- **Clause GC with a twist**: instantiation creates clauses with new atoms; garbage-collect
  useless ones together with their atoms/terms, but **never delete conflict clauses or the
  literals used in them** — retention of "what once produced a conflict" is a side-effect
  that keeps paying. [Z3-08 §3]
- Model generation: instrument the T-solver to continuously maintain a value per ground
  term (Yices/Z3) rather than re-guessing at the end. [HB21 §33.7.3]
- Z3's overall decomposition to copy: congruence-closure core (E-graph) as the *hub*;
  satellite solvers (arithmetic, arrays, BV…) hang off it; merges propagate equalities to the
  intersection of solver reference sets; theory solvers may inject fresh atoms for
  non-convex theories, owned by the SAT solver. [Z3-08 §3]

### J. Eager (translation to SAT) approaches — when they lose

UCLID-style eager encoding lost to lazy DPLL(T) by 100–1000× on pipelined-processor
verification (e.g., 9-stage: >3600s vs 23s; UFIDL BIDW 10-stage: >3600s vs 54s).
Static eager addition of *all* transitivity/axiom clauses is "usually too expensive and
typically only a subset is ever used at run-time". The hybrid note: small-domain encodings
and bit-blasting (Z3 bit-blasts all BV ops except equality) are the eager survivals.
[JACM06 §6.3, §5; HB21 §33.3; Z3-08 §3]

---

## Part 2 — Hidden assumptions (things the papers assume you know)

1. **The incremental-solver law**: a T-solver is only worth integrating if processing one new
   literal beats re-processing everything. Everything about the API design serves this.
2. **Assert ≠ Check**: soundness and completeness are *deliberately split* between cheap
   Assert and expensive Check. Confusing them (making Assert complete) throws away the
   batch optimization.
3. **Correctness lives in the engine, power lives in the solver**: the DPLL(X) side must be
   right with *any* (sound, partially lazy) Solver_T. The papers repeatedly exploit this:
   incomplete propagation, incomplete assertion, dumb solvers — all fine.
4. **Restarts must have increasing periodicity** for the abstract-framework correctness proof;
   the freewheeling restart schedules of pure SAT need justification in SMT.
5. **Benchmark design shapes conclusions**: all headline numbers come from SMT-LIB
   divisions (EUF/IDL/RDL/UFIDL/LRA/LIA), 600s/3600s timeouts, fixed identical machines.
   Any optimization claim is relative to a timeout and a division.
6. **Explanations must be minimal-ish, not minimal-exact**: "preferably small, non-redundant".
   The measured cliff is between non-minimal (ICS) and minimal (Simplics/Yices) — perfection
   beyond that is a refinement.
7. **Bland's rule is for termination, not speed**: the papers keep a *total order* on variables
   precisely so "smallest" is well-defined; the order is a performance parameter, not a
   theoretical requirement.
8. **Splitting on demand needs a termination proof per theory** (literal-generating function).
   It is not a free refactor — each new theory needs its boundedness argument.
9. **"Time solved" vs "total time"**: Barcelogic won both, but a solver can game one or the
   other; pick your metric consciously.
10. **Theory propagation effectiveness is workload-dependent**, hence the adaptive
    percentage-of-conflicts switch — the papers assume you will measure, not assume.

---

## Part 3 — Counterintuitive lessons

1. **Laziness wins 250:1.** Compute explanations only when asked. Eager lemma generation
   wastes ~99.6% of the work.
2. **More propagation can be slower.** Full arithmetic propagation (with pivoting) loses to
   cheap heuristic propagation; exhaustive negative-equality propagation loses to none in EUF.
   The optimum is workload-dependent → build the on/off dial from day one.
3. **Delete a feature and solve more problems.** Removing zero-detection (replacing it with a
   disjunction split) made Simplics solve 6 previously-unsolvable benchmarks.
4. **Introduce more case splits on purpose.** Disequality → two strict inequalities; interface
   equalities → Boolean decisions; theory-internal case splits → SAT-engine splits.
   Repeatedly, moving case splits *into the SAT engine* is the winning move.
5. **The big clause is the useless clause.** Negating the full model as a lemma is a trap;
   small inconsistent subsets are where the value is.
6. **Too-old explanations are fine; too-new ones deadlock you.** One timestamp check buys
   completeness; no UIP in the graph does not matter.
7. **A general engine with one solver per theory beat specialized solvers at their own game** —
   the Simplex solver beat dedicated difference-logic graph solvers on difference logic
   (via cheap backtracking + propagation), and one DPLL(X) engine won 4 divisions.
8. **Keep what once caused a conflict; GC the rest.** Z3's clause collection is explicitly
   biased toward conflict-participation history, including across instantiation rounds.
9. **Partial models are a feature.** Forcing total assignments in SMT wastes real time
   (unlike pure SAT) — stop at T-consistent partial assignments.
10. **The naive lazy loop (SAT restart per theory lemma) is hopeless**; every efficiency
    technique (incremental solver, on-line backjumping, propagation, learning) exists to
    avoid its restarts. If your solver restarts from scratch per conflict, everything else is
    noise.

---

## Part 4 — AutoResearch program for THIS repo

Current state: `basic_solver.py` — pure DPLL-style SAT solver in Python (trail, decision
levels, pure-literal assignment hook; no CDCL learning, no theory solver yet).

### Research question
> Which optimizations, in which order, maximize the solving power of our CDCL(T) solver?

### Evaluation metric (single number)
**Primary: `solved_count`** — instances solved within 10 s on a *fixed* benchmark suite
(fixed seed, fixed machine). **Tie-break: geomean runtime on solved instances.**
Also logged (diagnostics, not the metric): conflicts, decisions, propagations, theory calls,
t-propagations, explanations computed — the same diagnostics the papers use.

### Benchmark suite (build once, freeze it)
- ~100 instances: a stratified sample of SMT-LIB in 3 phases:
  - Phase 1 (CNF/DPLL work): plain SAT (DIMACS) instances.
  - Phase 2 (CDCL(T) work): QF_IDL/QF_RDL (difference logic — matches [JACM06]'s Solver_T)
    + QF_UF (EUF).
  - Phase 3 (later): QF_LRA/QF_LIA (Simplex), then combined UFIDL (combination).
- One synthetic scaling family per logic (fisher6-mutex-style series of increasing size)
  to see scaling behavior, not just pass/fail.
- Everything committed under `benchmarks/`; never modified after freezing.

### Experiment ladder (one variable per iteration)

| # | Branch | Hypothesis (single change) | Source |
|---|---|---|---|
| 1 | `exp/01-baseline` | Measure baseline: current DPLL on the frozen suite | — |
| 2 | `exp/02-cdcl-learning` | Add 1UIP clause learning + non-chronological backjumping | [JACM06 §2.3] |
| 3 | `exp/03-vsids` | Replace decision heuristic with activity-based (VSIDS-like) + decay | [JACM06 §6] |
| 4 | `exp/04-phase-restarts` | Add phase saving + geometric restarts with increasing periodicity | [JACM06 §4.2; Z3-08] |
| 5 | `exp/05-watchlit` | Two-watched-literal BCP (if not already) | [JACM06 §4.2] |
| 6 | `exp/06-forget` | Clause DB reduction by activity (T-Forget analog) | [JACM06 §4.2] |
| 7 | `exp/07-dl-tsolver` | Plug in difference-logic Solver_T (negative-cycle graph, incremental, trail-undo) behind the API contract | [JACM06 §4.3] |
| 8 | `exp/08-tprop-exhaustive` | Exhaustive theory propagation for DL (SSSP-based consequence search) | [JACM06 §4.2–4.3] |
| 9 | `exp/09-lazy-explanations` | Compute explanations only on demand, insertion-number trick to avoid too-new | [JACM06 §5.1–5.2] |
| 10 | `exp/10-atom-normalization` | Canonical atom normalization + static learning of small T-inconsistent sets | [HB21 §33.4.3.1–2; JACM06 §4.3] |
| 11 | `exp/11-partial-pure` | Stop at T-consistent partial assignments + pure-literal filtering before theory calls | [HB21 §33.4.3.6–7] |
| 12 | `exp/12-tprop-dial` | Adaptive propagation: t-prop aggressiveness driven by % conflicts caused by t-prop | [JACM06 §6.2] |
| 13 | `exp/13-simplex` | Fixed-tableau Simplex per [SIMPLEX06] (Φ_A ∧ Φ′, bounds-only asserts, stack backtrack, Bland) for LRA | [SIMPLEX06 §3–4] |
| 14 | `exp/14-bound-prop` | Unate + bound-refinement theory propagation in the Simplex (heuristic, no pivoting) | [SIMPLEX06 §4.5] |
| 15 | `exp/15-dtc` | Theory combination via DTC (interface equalities as SAT decisions) for UFIDL | [HB21 §33.6.3] |
| 16 | `exp/16-layers` | Layered theory solving: cheap refutations first (DL layer before full LA) | [HB21 §33.5.3] |

Rationale for the order: SAT-core first (it multiplies everything after it — the papers'
engines all assume a modern CDCL core), then the T-solver interface done right, then
propagation tuning, then arithmetic power, then combination.

### experiments.jsonl (repo root)

```json
{"id": 1, "branch": "exp/01-baseline", "hypothesis": "current DPLL as-is", "metric": 0, "geomean_s": null, "notes": "diagnostics: conflicts, decisions, t-props"}
```

### Setup prompt (paste into a fresh session to run the loop)

```
You are AutoResearcher for SATSolver.

Research question: which optimization maximizes our CDCL(T) solver's performance next?
Evaluation metric: solved_count on benchmarks/SUITE (10s timeout; tie-break geomean runtime).
Current best result: none yet (baseline = basic_solver.py).

Constraints:
- Work on git branches: each experiment gets branch "exp/<short-name>"
- Never modify main; never touch papers/ or the frozen benchmark suite
- Log every result to experiments.jsonl: {"id":N,"branch":...,"hypothesis":...,"metric":...,"geomean_s":...,"notes":"..."}
- Each iteration: implement → run suite → log → report metric → propose next
- One variable change per iteration; if last regressed, back off to a simpler hypothesis
- The theory-solver contract is fixed (Assert cheap/incomplete, Check complete, cheap
  Backtrack, optional Propagate, minimal explanations on demand)

Starting hypothesis: exp/02-cdcl-learning (1UIP learning + backjumping beats baseline DPLL).

Begin iteration 1.
```

### Safety rails

- Never delete data or commits from previous experiments.
- Never modify anything outside the current experiment's scope (especially `papers/`, `benchmarks/`).
- No experiment may run > 30 min of benchmark CPU without checking in.
- Always commit before starting the next iteration; always report the metric first.
- If solved_count degrades 3 iterations in a row → STOP and ask for guidance.
- Every optimization claim must cite its paper section and show the measured delta.

### Stop conditions
- Metric plateaus (< 2% improvement over 5 iterations), or
- full ladder exhausted and combined solver beats baseline by ≥ 10× on the suite.
