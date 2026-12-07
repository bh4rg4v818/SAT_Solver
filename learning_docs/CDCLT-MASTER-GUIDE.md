# CDCL(T) — The Complete Guide to Building a State-of-the-Art SMT Solver

Everything you need to know, extracted from the four source papers in `papers/`:

| Tag | Paper |
|---|---|
| [JACM06] | Nieuwenhuis, Oliveras, Tinelli — *Solving SAT and SAT Modulo Theories: from an Abstract DPLL Procedure to DPLL(T)*, JACM 2006 |
| [HB21] | Barrett, Sebastiani, Seshia, Tinelli — *Satisfiability Modulo Theories*, Handbook of Satisfiability, 2nd ed. 2021 (ch. 33) |
| [SMPX06] | Dutertre, de Moura — *A Fast Linear-Arithmetic Solver for DPLL(T)*, CAV 2006 |
| [Z308] | de Moura, Bjørner — *Z3: An Efficient SMT Solver*, TACAS 2008 |

The companion file `docs/CDCLT-OPTIMIZATION-PLAYBOOK.md` turns this knowledge into an
experiment program. This document is the knowledge itself.

---

## 1. The big picture

**The SMT problem**: decide satisfiability of a first-order formula *with respect to a
background theory T* — an interpretation is fixed for some symbols (`<`, `+`, `=`, array
`read`/`write`, bit-vector ops…). Axiomatizing T and handing it to a first-order prover
fails badly; the field's defining move is to translate the problem to SAT, implicitly or
explicitly [HB21 §33.1].

**Quantifier-free focus**: most applications need QF formulas. For many theories
(difference logic, EUF, LRA…) specialized procedures are *decision procedures* for the QF
fragment. Quantifiers are handled later by heuristic instantiation (§9).

**Two architectures**:

1. **Eager**: translate the whole formula to pure SAT up front (bit-blasting, small-domain
   encodings, adding all congruence/transitivity axioms), then run a SAT solver.
   Survives only in special cases: bit-vectors (Z3 bit-blasts all BV ops except equality),
   small-domain encodings for equality/difference logic fragments. Loses 100–1000× in
   general (UCLID vs Barcelogic on processor-verification: 9-stage >3600 s vs 23 s) [JACM06 §6.3].
2. **Lazy / CDCL(T)** (the winner): treat atoms as propositional variables, run a CDCL SAT
   engine, and lazily consult a *theory solver* `Solver_T` on the assignments it builds.
   The theory solver only ever needs to decide **conjunctions of ground literals** — a much
   easier problem — plus communicate with the engine through a small API.

**Why lazy wins**: it exploits the SAT engine's case-splitting and learning power, and it
stays modular — one engine, pluggable theory solvers. The 2005 SMT-COMP evidence: one
system (Barcelogic) with one engine won all four divisions it entered (EUF, IDL, RDL,
UFIDL) against specialized solvers [JACM06 §6.1].

**Proof obligation split** (memorize this): *correctness lives in the engine, power lives
in the theory solver*. The engine must be correct for any Solver_T that is merely sound
and satisfies a small API contract. The solver may be incomplete, lazy, heuristic — the
engine absorbs it.

---

## 2. The formal core — Abstract DPLL

Everything modern is presented as a transition system on states `M || F`:

- `F` — a conjunction of clauses (the input CNF, plus learned clauses).
- `M` — a sequence of *ground literals* (the partial assignment), e.g. `M₀ l₁ᵈ M₁ … lₖᵈ Mₖ`
  where the `lᵢᵈ` are decision literals. Decision level = number of decision literals.
- Final states: `FailState`, or `M || F` with no rule applicable and M consistent.
- Entailment `⊨` is propositional; `⊨_T` is entailment modulo the theory.

### 2.1 Classical DPLL (for context) [JACM06 §2.2]

```
UnitPropagate :  M || F, C ∨ l  ⟹  M l || F, C ∨ l    if M ⊨ ¬C, l undefined in M
Decide        :  M || F  ⟹  M lᵈ || F                 if l or ¬l occurs in F or M, l undefined
Fail          :  M || F, C  ⟹  FailState              if M ⊨ ¬C, M contains no decision literals
Backtrack     :  M lᵈ N || F, C  ⟹  M ¬l || F, C      if M lᵈ N ⊨ ¬C, N has no decision literals
```
(Pure literal rule exists but is preprocessing-only in practice.)

### 2.2 Basic DPLL — adds Backjump [JACM06 §2.4]

```
Backjump :  M lᵈ N || F, C  ⟹  M l' || F, C   if
                M lᵈ N ⊨ ¬C, and some clause C' ∨ l' exists with:
                F, C ⊨ C' ∨ l'   and   M ⊨ ¬C',
                l' undefined in M, and l' or ¬l' occurs in F or in M lᵈ N
```
`C' ∨ l'` is the **backjump clause**. Backtrack is a special case. Effectiveness is
guaranteed: a backjump clause can always be found (by 1UIP-style backwards resolution).

**Backjump clause construction** (the algorithm you implement):
work backwards from the conflicting clause through the implication graph / resolution
chain, in *reverse chronological order* of the assignments, resolving away literals of the
current decision level, until exactly one literal of that level remains. Each propagated
literal has an *antecedent* (the clause or theory explanation that caused it); remember
that antecedent at propagation time [JACM06 §2.3].

### 2.3 Learning and forgetting

```
Learn  :  M || F  ⟹  M || F, C   if F ⊨ C and each atom of C occurs in F or M
Forget :  M || F, C  ⟹  M || F   if F ⊨ C (and C is not an input clause)
```

### 2.4 The theory-level rules [JACM06 §3.3]

```
T-Learn  :  M || F  ⟹  M || F, C     if each atom of C occurs in F or M, and F ⊨_T C
T-Forget :  M || F, C  ⟹  M || F     if F ⊨_T C

T-Backjump :  M lᵈ N || F, C  ⟹  M l' || F, C   if
                  M lᵈ N ⊨ ¬C, and some clause C' ∨ l' exists with:
                  F, C ⊨_T C' ∨ l'   and   M ⊨ ¬C',
                  l' undefined in M, and l' or ¬l' occurs in F or in M lᵈ N

TheoryPropagate :  M || F  ⟹  M l || F   if M ⊨_T l, l or ¬l occurs in F, l undefined in M
```

Notes that matter:
- In T-Learn, atoms of learned clauses may come from **M as well as F** — needed to recover
  from T-inconsistent states.
- Theory lemmas (clauses with `∅ ⊨_T C`) *can* be T-Learned; the framework stays correct
  even if they are immediately forgotten.
- **Restart** (jump back to `∅ || F`, keeping F) is needed for completeness; it must have
  **increasing periodicity** and derivations must avoid infinite Learn/Forget-only
  subderivations [JACM06 §3.4].

**The correctness theorem in words**: if the search reaches a state final w.r.t. Decide,
Fail, UnitPropagate, TheoryPropagate, T-Backjump whose M is T-consistent, then M is a
T-model of F; FailState is reached iff F is T-unsatisfiable. The theory solver is only
asked for a final consistency decision at leaves — cheaper incomplete checks can run all
the time [JACM06 §3.4, §4.1].

---

## 3. The DPLL(T) architecture

Three pieces [JACM06 §4.1]:

1. **DPLL(X) engine** — a modern CDCL SAT solver treating all atoms as variables.
2. **Solver_T** — decides conjunctions of T-literals; knows the list of all input literals.
3. **The pipe between them.**

### 3.1 The Solver_T contract (precise; the [SMPX06 §2.1] API is the reference)

| Operation | Contract |
|---|---|
| `Assert(γ)` | Add atom γ to state. Return `ok`, or `unsat(Γ)` with Γ ⊆ asserted atoms. **Sound but not required complete** — may return `ok` even if α ∪ {γ} is inconsistent. Keep it cheap. |
| `Check()` | Return `ok` (and create a **checkpoint**) or `unsat(Γ)`. **Must be sound AND complete.** Expensive is acceptable. |
| `Backtrack()` | Restore the state at the top checkpoint. Must be cheap. Post-state must be *logically equivalent* to the checkpoint state, not identical. |
| `Propagate()` | Return pairs `(Γᵢ, γᵢ)` with Γᵢ ⊆ asserted atoms and γᵢ an unasserted atom entailed by Γᵢ. Sound, **need not be exhaustive**. |
| `Explain(l)` | For a propagated literal: return a small subset Γ with Γ ⊨_T l (see §5). |

Additional engine-side obligations [JACM06 §4.1]:
- Batch mode: many `Assert`s + one `Check` per round is the intended use; Assert stays cheap.
- On inconsistency, Solver_T must identify the **subset** {l₁…lₙ} of the assignment with
  `∅ ⊨_T ¬l₁ ∨ … ∨ ¬lₙ` — never the whole assignment.
- **Incrementality law**: processing one new literal must, on average, beat re-processing
  all previous literals from scratch. Every data structure you build serves this.
- The engine tells the solver how many literals were undone at each backjump; a trail stack
  of asserted atoms + their consequences is the measured-best undo mechanism ("negligible
  cost") [JACM06 §4.3].

### 3.2 Strategy 1 — exhaustive theory propagation (used for Difference Logic) [JACM06 §4.2]

- The moment a literal enters M, Solver_T returns **all** input literals T-entailed by the
  new M; each becomes a TheoryPropagate step immediately.
- Consequence: **M is never T-inconsistent** — the solver can exploit that invariant
  internally (no consistency checks needed), and the engine never needs to ask.
- Priority: TheoryPropagate > UnitPropagate > Decide.
- On conflict: T-Backjump with the 1UIP clause; T-Learn the backjump clause immediately;
  **never learn pure theory lemmas** here (they are useless in this mode).
- T-Forget by activity after each restart. Restart with increasing periodicity.
- Decide only when nothing else applies.

### 3.3 Strategy 2 — non-exhaustive propagation (used for EUF, and generally) [JACM06 §4.4]

- Solver_T may return only *some* consequences. M **can** become T-inconsistent.
- Ask for consequences only when no Basic rule other than Decide applies (lazier).
- Ask for a T-consistency check at the same points; if inconsistent, Solver_T returns the
  lemma `¬l₁ ∨ … ∨ ¬lₙ`, which the engine treats as a conflicting clause → T-Backjump/Fail.
- Now theory lemmas *can* be learned (sometimes the lemma is the backjump clause); a useful
  option is to always learn the inconsistency lemma so the same conflict cannot recur.
- Two forget policies (Boolean lemmas vs theory lemmas) are allowed.

**Choosing between the two** is workload-dependent — see §5.3 and the adaptive dial.

---

## 4. Theory lemmas and conflict analysis with theory literals

### 4.1 Theory lemma engineering [JACM06 §3, §4.4]

- On T-inconsistency, never emit "the negation of M" (thousands of literals, useless).
  Emit the **small inconsistent subset**. Example: `b=c, f(b)=c, g(f(c))=a, a≠g(b)` — the
  lemma is the 4-literal clause, not the model's negation.
- Small theory lemmas prune best; keeping them across backtracks is optional for
  completeness but pays for itself.
- Learning *both* the pure theory clause `¬η` and the mixed Boolean+theory clause `¬η′`
  (obtained by continuing backwards resolution to 1UIP, using T-deduction clauses as
  antecedents) is allowed and often beneficial [HB21 §33.4.3.5].

### 4.2 Explanations of propagated literals — the subtle part [JACM06 §5]

For conflict analysis, a theory-propagated literal `l` must come with an explanation lemma
`¬l₁ ∨ … ∨ ¬lₙ ∨ l` where {l₁…lₙ} ⊆ M entailed l at propagation time. Two regimes:

- **Eager explanations** (learn the lemma at propagation time — MathSAT's choice): wasted
  work. Measured ratio of propagations to explanation-needing resolution steps ≈ **250:1**
  (range 20–1500) across all SMT-LIB EUF/RDL/IDL/UFIDL. You also pay clause-DB maintenance
  for lemmas that are never used.
- **Lazy explanations** (the winner): store just enough to reconstruct the explanation when
  conflict analysis asks; optionally keep the lemma as a *passive* clause (not watched) so
  a repeated propagation can be replaced by unit propagation later.

**The one correctness rule you must respect — "too new" explanations**:
In state `M l N`, the explanation of `l` may only contain literals from `M` (strictly older
than l). Returning a *newer* literal (assigned after l) creates a cycle in the implication
graph and backwards resolution can loop forever.
**Too old explanations are harmless** — resolution still terminates and still produces a
clause with exactly one literal of the current decision level (there may be no UIP in the
graph; that does not matter).

**Theorem 5.2** [JACM06 §5.2]: if every explanation contains no literals newer than the
propagated literal, a backjump clause is always found. This holds for *any* application
strategy of the DPLL rules — you may even Decide while a conflicting clause is present.

**Implementation trick** (difference logic, reusable): stamp every added edge/atom with an
insertion number m; stamp every propagated literal with the m that entailed it; when asked
for the explanation later, search only through structures with insertion number ≤ m.

### 4.3 How eagerly to propagate [JACM06 §5.3, §6.2]

The spectrum, cheapest first:
1. No propagation, check only at leaves (the naive lazy loop) — poor.
2. Early pruning: periodic incremental consistency checks during assignment growth.
3. Heuristic/incomplete propagation (e.g., arithmetic: no pivoting; EUF: only positive
   equalities via congruence closure).
4. Exhaustive propagation (only when it's cheap per theory, e.g., difference logic).

Empirical law: propagation overhead is "almost always compensated by a significant
reduction of the search space" — **except** when the theory plays a minor role. Detect that
on the fly: compute the **percentage of conflicts caused by theory propagations**; if very
low, switch propagation off or make it lazier [JACM06 §6.2]. In Simplics' arithmetic data:
full propagation (with pivoting) too expensive, none too weak, heuristic in between wins
[SMPX06 §2.3 Fig. 1].

---

## 5. Theory solver designs

### 5.1 Difference logic (IDL/RDL) — the graph solver [JACM06 §4.3]

Atoms reduced to the form `a ≤ b + k` (negations, equalities, `<` folded in; over integers
`a < b + k` ≡ `a ≤ b + (k−1)`; the ε-adjustment for rationals is computable in linear time).
A conjunction is satisfiable iff the weighted graph with edge `a —k→ b` has **no
negative-weight cycle**.

Design:
- **Canonical form at setup**: orient atoms canonically (e.g., smaller constant on the
  left) so that `b ≤ a − 3` is recognized as the *negation* of `a ≤ b + 2` and mapped to
  one propositional variable and its negation. This avoids trivially-unsatisfiable
  assignments [JACM06 §4.3; HB21 §33.4.3.1].
- Per-constant bookkeeping: number of input literals containing it + the list of them.
- **Propagation on adding edge a —k→ b**: find all paths `aᵢ → a → b → bⱼ`; any input
  literal `aᵢ ≤ bⱼ + k'` with `k' ≥ kᵢ + k + kⱼ'` is entailed. Implementation: keep the
  graph in double adjacency lists; run single-source shortest path from a (forward) and to
  the b's (backward) — cost O(N·M). Then check only input literals touching the visited
  side with fewer input literals (two counters track this) — cost O(L), much better than
  the O(N²) Cartesian check.
- **Explanations**: annotate each edge with its insertion number m; when explaining
  literal `a ≤ b + k` propagated via edge m, DFS for a path of length ≤ k using only edges
  with insertion number ≤ m (prevents too-new explanations, see §4.2).
- **Backtrack**: trail stack of edges with insertion numbers + their consequences. Naive
  is measured best.

### 5.2 EUF — congruence closure [JACM06 §4.4; HB21 §33.2.2.1]

Atoms: ground equalities between terms; T = reflexivity/symmetry/transitivity of `=` +
congruence (`xᵢ = yᵢ ∀i ⟹ f(x⃗) = f(y⃗)`).
- All *positive* equalities propagate efficiently via an incremental, backtrackable
  congruence closure algorithm.
- Exhaustive *negative* equality propagation (disequalities) is very expensive — do not
  (Strategy 2 instead). A disequality `a ≠ b` only requires that a and b stay in different
  classes; split or check lazily.
- Efficiently retrieving explanations *inside* congruence closure is non-trivial; treat it
  as a first-class requirement when choosing/designing the algorithm.
- In production this becomes the **E-graph** — the hub through which all satellite theory
  solvers receive merges and inject equalities/atoms [Z308 §3].

### 5.3 Linear arithmetic — the fixed-tableau Simplex [SMPX06]

This is the design Yices and Z3 adopted. It decides conjunctions of linear equalities,
inequalities, disequalities over rationals/reals (integers: §5.3.7).

**Step 0 — rewriting** (§3). Every non-variable linear term on the left of an atom gets a
slack: `Φ` becomes `Φ_A ∧ Φ'` where
`Φ_A : Ax = 0` (a **fixed** matrix, rows independent) and `Φ'` has only elementary atoms
`y ∝ b`. Satisfiability of Φ ⟺ ∃β: `Ax = 0` and `lⱼ ≤ β(xⱼ) ≤ uⱼ` ∀j.

Consequences:
- The tableau derived from A **never changes** — no rows added/removed, ever. This kills
  the cost that plagues classic incremental Simplex (row add/remove on assert/backtrack,
  pivoting during backtracking, slack churn).
- Asserting an atom only tightens a bound: `1 ≤ x + 3y ≤ 4` costs **one** slack (not two).
- **Presimplification**: Gaussian-eliminate any variable not occurring in an elementary
  atom of Φ'. Can shrink the matrix significantly before the search starts.

**State**: the tableau `xᵢ = Σ_{xⱼ∈N} aᵢⱼ xⱼ` (B = basic, N = nonbasic variables), bounds
lᵢ, uᵢ per variable, and an assignment β with the invariants
`Ax = 0` and `∀xⱼ ∈ N: lⱼ ≤ β(xⱼ) ≤ uⱼ` (nonbasics always within bounds; basics may be
violated between Checks — that's what Check repairs).

```
update(xi, v):            # move a nonbasic; basic values follow
  for each xj ∈ B: β(xj) += aji (v − β(xi))
  β(xi) := v

pivotAndUpdate(xi, xj, v):    # θ = (v − β(xi)) / aij ; make xi = v, xj absorbs, then pivot
  θ := (v − β(xi)) / aij
  β(xi) := v ;  β(xj) += θ
  for each xk ∈ B \ {xi}: β(xk) += akj θ
  pivot(xi, xj)               # swap basic xi with nonbasic xj in the tableau
```

**Check() — dual Simplex with Bland's rule** (Fig. 3 of the paper):

```
Check():
  loop
    select the smallest basic xi with β(xi) < li or β(xi) > ui     # Bland: total order!
    if none: return satisfiable
    if β(xi) < li:
      select the smallest nonbasic xj with (aij > 0 and β(xj) < uj) or (aij < 0 and β(xj) > lj)
      if none: return unsatisfiable        # xi is maximal yet below li → conflict
      pivotAndUpdate(xi, xj, li)
    if β(xi) > ui:  (mirror image with lj/u j swapped)  → pivotAndUpdate(xi, xj, ui)
```

- Bland's rule (always pivot on the *smallest-index* candidates) guarantees termination.
  Speed comes from the freedom in choosing the total order — that's a tuning knob.
- **Minimal explanations for free**: a conflict at the "no such xj" branch means every
  N⁺ = {xj ∈ N : aᵢⱼ > 0} is at its upper bound and every N⁻ at its lower bound, so

  `Γ = { xj ≤ uⱼ : j ∈ N⁺ } ∪ { xj ≥ lⱼ : j ∈ N⁻ } ∪ { xi ≥ lᵢ }`

  is a **minimal** infeasible explanation (mirror for the other branch). This is why this
  solver beats ICS-class solvers: minimal explanations "critical" [SMPX06 §2.3].

**Assert procedures** (Fig. 4):
```
AssertUpper(xi ≤ ci):
  if ci ≥ ui: ok                       # already implied — no-op (this IS theory propagation)
  if ci < li: unsat({xi ≥ li, xi ≤ ci})   # immediate minimal conflict
  save ui on undo-stack ; ui := ci
  if xi nonbasic and β(xi) > ci: update(xi, ci)
AssertLower(xi ≥ ci): mirror image.
Assert equality xi = ci: both of the above.
```

**Backtracking (§4.4)**: push old bounds on a stack in Assert; pop on Backtrack. **Only one
β is ever stored** — the one from the last successful Check, which is a model for all
previous checkpoints too. No pivoting on backtrack: "backtracking is very cheap".

**Theory propagation (§4.5)** — cheap, heuristic forms only:
- *Unate*: asserted `xi ≥ ci` implies unassigned atoms `xi ≥ c'` (c' < ci) and `¬(xi ≤ u)`
  for u < ci. Frequent in benchmarks.
- *Bound refinement*: from any row `xi = Σ aij xj` (or any linear combination of rows of A),
  derive implied bounds on xi from the nonbasics' bounds; may imply unassigned elementary
  atoms. No pivoting involved — this is the "heuristic propagation" that empirically beats
  full propagation.

**Strict inequalities (§5)**: do not compute a δ. Work in ℚ_δ: numbers are pairs (c, k)
meaning c + k·δ with the lexicographic order. `x > l` becomes `x ≥ l + δ`. The matrix A
stays rational; β ranges over ℚ_δ. Any ℚ_δ model converts to a rational one.

**Disequalities (§2.3)**: zero-detection (checking whether the tableau forces t = 0) ate up
to **30%** of Simplics' runtime. Instead rewrite `t ≠ 0` as `(t < 0) ∨ (t > 0)` — extra
case splits, but Simplics then solved 6 benchmarks it otherwise could not.

**Integers (§6)**: branch-and-cut — branch-and-bound (works in ℚ_δ) + **mixed-integer
Gomory cuts**, which "dramatically accelerate convergence". Cuts are not optional.

**Results** (all SMT-COMP'05 divisions QF_RDL/IDL/LRA/LIA, 1 h timeout): new solver 1281
solved / 62 failed vs Yices 1114/229, MathSAT 1109/234, Barcelogic 570/92 — faster even on
difference-logic instances than the specialized graph tools. Attributed to: efficient
backtracking, presimplification, bound-refinement propagation [SMPX06 §7].

### 5.4 Other theories in production (what to aim at next) [Z308 §3]

- **Arrays**: lazy instantiation of array axioms (read-over-write etc.).
- **Bit-vectors**: bit-blast everything except equality; combined with **relevancy
  propagation** (don't assign/propagate don't-care atoms for expensive theories).
- **Non-convex theories** may emit *fresh atoms* (case-split requests) into the SAT solver.

---

## 6. Theory combination (two or more solvers)

Setting: T = T₁ ∪ T₂, signature-disjoint, stably-infinite; purify the input into
T₁-pure and T₂-pure parts; the shared terms generate **interface equalities eᵢⱼ** between
T₁-terms and T₂-terms.

1. **Nelson-Oppen** [HB21 §33.6]: exchange entailed interface equalities between the
   solvers (deterministically if both theories are convex; otherwise case-split on the
   disjunctions of eᵢⱼ). Baseline; requires solvers with eᵢⱼ-deduction capability.
2. **Delayed Theory Combination (DTC)** [HB21 §33.6.3]: *assume nothing* about
   eᵢⱼ-deduction. The DPLL engine additionally decides the truth of the eᵢⱼ's (which are
   atoms like any other); each Tᵢ-solver receives only its pure literals + the eᵢⱼ's.
   Conflict sets may contain eᵢⱼ's; the engine learns deduction clauses
   `(μ* → ⋁eᵢⱼ)` when a solver does deduce disjunctions. Trade: solver deduction effort
   ↔ extra Boolean search — one branch per deduction saved, fewer if conflict sets are
   clean. Implementations: MathSAT, Yices (eᵢⱼ generated *on demand*), Z3 (Boolean search
   on eᵢⱼ driven by the model under construction).
3. **Splitting on demand** [HB21 §33.5.2]: the theory solver *demands* case splits on
   literals it introduces (possibly with fresh constants) via **Extended T-Learn**
   (`ϕ ⊨_T γ(c)` for learned clause c; atoms must occur in ϕ or in L(μ) for a suitable
   literal-generating function L — finite, closed under negation, monotone, idempotent).
   Centralizes *all* case splitting in the SAT engine; "drastically simpler theory
   solvers". Used by CVC/CVC3. Requires a literal-boundedness proof per theory.
4. **Layered theory solvers** [HB21 §33.5.3]: stratify T into layers L₀ ⊂ … ⊂ L_{N−1} of
   increasing power/expense. Always try to refute at the cheapest layer; only escalate on
   Sat. Each layer may pass inferred (dis)equalities *down* to guide the next. Most work
   happens at cheap layers. (Evidence that "very often, unsatisfiability is established in
   less expressive but easier sub-theories" [JACM06 §6.1].)
5. **Ackermann's expansion** [HB21 §33.6.4]: eliminate function symbols by instantiating
   congruence axioms `f(x⃗)=f(y⃗) → x⃗=y⃗`. The eager alternative to interface equalities.
6. **Model-based combination** (Z3): incrementally reconcile the models each theory
   maintains, instead of exchanging all implied equalities [Z308 §3].

---

## 7. Preprocessing and simplification (do these first — they're cheap)

- **Atom normalization** [HB21 §33.4.3.1]: rewrite so T-equivalent literals become
  syntactically identical: drop dual operators (`x < y` → `¬(x ≥ y)`), flatten
  associativity, sort operands, T-specific rules (`x ≤ 3` ≡ `x < 4` on integers).
- **Static learning** [HB21 §33.4.3.2]: detect a priori small T-inconsistent atom sets —
  incompatible values {x=0, x=1}, congruence triples, transitivity triples
  {(x−y≤2), (y−z≤4), ¬(x−z≤7)}, equivalence pairs — and add their negated clauses before
  search. Uses only existing atoms (no search-space growth); "significant speed-ups".
- **Contextual simplification** (Z3): `x = 4 ∧ q(x)` → `x = 4 ∧ q(4)`; trivially-true
  conjuncts are compiled out but kept aside for model building [Z308 §3].
- **Pure-literal filtering** [HB21 §33.4.3.7]: before a theory check, drop literals whose
  atom occurs in the input with only the opposite polarity. Can turn a would-be Unsat into
  Sat (early stop), speeds up checks, shrinks conflict sets — and avoids splitting
  positive-only disequalities entirely.
- **Partial-assignment termination** [HB21 §33.4.3.6]: don't force total assignments;
  monitor satisfaction of the *original* clauses and stop at a T-consistent partial model.
  (In pure SAT this saves nothing; in SMT it saves whole subtrees of theory calls.)

---

## 8. The CDCL engine core — the checklist

What the papers' engines all have (your TODO list before touching any theory):

- [ ] Two-watched-literal unit propagation [JACM06 §4.2; Z308 §3]
- [ ] 1UIP conflict analysis + non-chronological backjumping [JACM06 §2.3–2.4]
- [ ] Learned-clause database with activity-based deletion (T-Forget), run at restarts [JACM06 §4.2, §6]
- [ ] VSIDS-style variable activity + decay [JACM06 §6]
- [ ] Phase saving/caching [Z308 §3]
- [ ] Restarts with increasing periodicity [JACM06 §4.2]
- [ ] Trail + decision-level stack + antecedent per propagated literal (needed for analysis)
- [ ] Support for *dynamically expanding* literal sets (needed later by splitting-on-demand
      and quantifier instantiation) [HB21 §33.5.2]
- [ ] Later: clause GC that never deletes conflict-participating clauses (Z3's rule) [Z308 §3]

---

## 9. Quantifiers (later-stage, heuristic)

Extended abstract framework allows generalized (quantified) literals; two rules [HB21 §33.7.2]:

```
∃-Inst :  M || F  ⟹  M || F, ¬∃x.φ ∨ φ[x/a]    if ∃x.φ ∈ M, a fresh constants   (skolemize once)
∀-Inst :  M || F  ⟹  M || F, ¬∀x.φ ∨ φ[x/s]    if ∀x.φ ∈ M, s ground terms      (repeat!)
```

The entire game is *which ground terms s to instantiate with*. The practical answer:
**triggers** — pick a term t within ∀x.φ containing x, find a ground term g in M and a
subterm s ⊆ g with t[x/s] =_T g; instantiate x by s. Implemented as **E-matching** over
the E-graph. Incomplete but effective; fairness requires limiting instantiation rounds.
Z3's contribution: incremental, efficient match computation on E-graphs [Z308 §3].
Related hygiene: relevancy propagation (don't care atoms skipped for expensive theories);
GC of useless instantiated clauses while never deleting conflict clauses or their literals
[Z308 §3].

---

## 10. Correctness traps (where a hand-built CDCL(T) breaks)

1. **Too-new explanations** → cyclic implication graph → infinite conflict analysis.
   Fix: explanations may only use literals older than the propagated one (§4.2).
2. **Non-increasing restart periodicity** → the completeness proof breaks.
3. **Forgetting input clauses** (Forget must only remove *learned* clauses).
4. **Whole-model theory lemmas** → enormous clauses, useless and slow.
5. **Assert made complete** (expensive checks inside Assert) → batch optimization gone.
6. **Eager explanations** → 250:1 wasted work.
7. **Splitting on demand without a literal-generating function** → non-termination.
8. **Theory solver without cheap incremental behavior** → the "re-process everything"
   pathology; the whole architecture assumes incrementality (§3.1).
9. **Explanation timestamps not checked against insertion numbers** (difference logic) →
   too-new explanations slip in.
10. **Storing multiple βs in the Simplex** — unnecessary; only the last successful Check's
    β is a model for all checkpoints.

---

## 11. Performance laws (the extracted wisdom)

**Measurements to trust** (all from the papers):
- Theory propagations : explanation-needing resolutions ≈ 250:1 (range 20–1500) [JACM06 §5.1].
- With vs without theory propagation: orders of magnitude in both time and decisions
  (log-scale, fisher6-mutex) [JACM06 §6.2].
- Zero-detection = up to 30% of runtime — deleted, replaced by a case split [SMPX06 §2.3].
- Lazy CDCL(T) vs eager translation: 100–1000× on processor verification [JACM06 §6.3].
- One modular engine won 4 of 4 entered SMT-COMP'05 divisions; the fixed-tableau Simplex
  later beat everyone, including specialized difference-logic tools on their home turf
  [JACM06 §6.1; SMPX06 §7].

**Laws**:
1. Laziness wins: compute explanations, consistency checks, and propagations only as
   eagerly as the workload rewards.
2. Push case splits into the SAT engine (DTC, splitting-on-demand, disequality splitting).
3. Small clauses win: minimal explanations, minimal conflict subsets.
4. Cheap backtracking is a design constraint, not a feature: choose data structures
   (fixed tableau, trail stacks, bound stacks) so undo is O(popped).
5. Preprocess: normalization, static learning, Gaussian pre-elimination, pure-literal
   filtering — all cheap, all compounding.
6. Keep the dial: propagation aggressiveness, solver eagerness, and forget policies should
   be adaptive (driven by measured conflict/propagation statistics), not fixed.
7. Never GC what once caused a conflict.
8. One engine, many solvers: modularity is the performance story, not a hygiene story.

**Assumptions to keep in view**: benchmark conclusions are timeout- and division-relative;
Bland's rule buys termination not speed (the variable order is the knob); "minimal"
explanations matter most as small-and-non-redundant, not provably-minimal; splitting-on-
demand needs per-theory termination arguments; restarts need increasing periodicity in SMT
even where pure SAT schedules are freer.

---

## 12. Evaluation methodology (how the papers measured — copy it)

- **Suite**: SMT-LIB, stratified by division (EUF, IDL, RDL, UFIDL, LRA, LIA…). ~50
  instances per division for competition-style runs; full divisions for research runs.
- **Machine discipline**: identical hardware, fixed CPU/cache spec, memory cap (512 MB–1 GB
  in the papers' era).
- **Timeouts**: 600 s (competition), 3600 s (research comparisons).
- **Metrics**: # solved (sat+unsat separately), **total time** (with timeouts counted) and
  **time solved** (solved instances only — report both; they can disagree).
- **Diagnostics**: decisions, conflicts, propagations, theory calls, T-propagations,
  explanations computed — the counters that *explain* the metric [JACM06 §5.1, §6.2].
- **Presentation**: log-scale scatter plots, your solver on the y-axis; per-family scaling
  series (e.g., fisher6-mutex) to show asymptotics, not just wins/losses.

---

## 13. Where to go deeper — section map

- [JACM06] §2 abstract DPLL + conflict graphs · §3 abstract DPLL mod theories + correctness ·
  §4 the DPLL(T) architecture + difference-logic solver · §5 propagation strategies &
  conflict analysis (the heart) · §6 experiments.
- [HB21] §33.2 logic/theories background · §33.3 eager encodings · §33.4 integration schema
  + all enhancements (33.4.3) + abstract framework (33.4.4) · §33.5 theory-solver
  architectures (Shostak, splitting-on-demand, layered, rewriting) · §33.6 combination
  (Nelson-Oppen, DTC, Ackermann) · §33.7 quantifiers, models, proofs, interpolants, recent
  advances.
- [SMPX06] §2 API + why classic incremental Simplex is slow · §3 rewriting to Φ_A ∧ Φ' ·
  §4 the solver (Check, explanations, asserts, backtracking, propagation) · §5 stricts in
  ℚ_δ · §6 integers · §7 results.
- [Z308] whole paper (4 pages): architecture, simplifier/compiler/E-graph hub, theory
  combination, clause deletion, relevancy, E-matching, model generation.

**Beyond these four** (natural next readings, named in the papers): Nieuwenhuis–Oliveras
congruence closure [JACM06 §4.4]; Dutertre–de Moura technical report "Integrating Simplex
with DPLL(T)" (SRI CSL-06-01) for full implementation detail [SMPX06 ref 16]; Bjørner–de
Moura "Efficient E-matching for SMT solvers" [Z308 ref 4]; de Moura–Bjørner "Model-based
Theory Combination" [Z308 ref 5].

## 14. Suggested build order

1. CDCL core (§8 checklist) → solid on pure SAT benchmarks.
2. Solver_T contract + difference-logic graph solver (§3.1, §5.1) → IDL/RDL.
3. Lazy explanations + timestamps (§4.2) → correctness under propagation.
4. Theory propagation, exhaustive for DL; measure the dial (§4.3).
5. Congruence closure / E-graph (§5.2) → EUF; non-exhaustive strategy.
6. Fixed-tableau Simplex (§5.3) → LRA, then LIA with cuts.
7. Combination: DTC first (§6.2), layers later (§6.4) → UFIDL, UFLRA.
8. Preprocessing pass (§7) — revisit after the theory solvers exist, since normalization
   choices depend on the theories.
9. Quantifiers + E-matching (§9) — only after everything else is stable.

The experiment program that turns this order into measured iterations lives in
`docs/CDCLT-OPTIMIZATION-PLAYBOOK.md` (Part 4).
