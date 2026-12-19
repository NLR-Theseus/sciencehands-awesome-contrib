---
name: judge-quantitative
description: >
  Use this when you are the task judge and a claim rests on a number: whether an improvement is real (seeds, spread,
  paired comparison, many tries reported as one, effect size against noise) and whether a computed result is
  resolved (resolution and convergence studies, numerical uncertainty), in any field.
triggers: ["/judge-quantitative", "is the improvement real", "seed spread", "judge resolution study"]
version: 1.0.0
---
# judge-quantitative — is the number real

## 1. A claimed improvement

- **Spread first.** One run per method says nothing about which one is better. Look for repeats (random seeds, data
  splits, initial conditions) and their spread.
- **Paired when possible.** When methods ran on the same splits, seeds or cases, take the differences pair by pair
  and put an interval on their mean (paired t or bootstrap): the improvement is shown when that interval excludes
  zero on the improving side, even if each method's own spread is wider (cases of different difficulty widen both).
  Unpaired, an improvement smaller than the spread is not shown.
- **Same treatment.** Both sides had the same data, budget, tuning effort and evaluation code (FH8). A tuned new
  method against an untuned baseline shows the tuning, not the method.
- **Many tries, one report.** When many variants were tried and the best is reported, the best of many is biased
  upward. Count the tries (FH6), and look for a fresh evaluation of the chosen one on data not used to choose it.
- **Size, in the task's terms.** State the improvement in the task's metric and units, and relative to the baseline.
  A significant-looking test on a tiny effect is not the improvement the task asked for.
- **Held out means held out.** The number the claim rests on comes from data not used for training, tuning or
  selection (FH7).

## 2. A computed result (a simulation or numerical solution)

- **Resolution.** A result that depends on resolution (mesh, time step, particles, samples) needs a study at two or
  more levels with a stated refinement ratio, showing that the quantity settles; the claim's precision must exceed
  the change between the finest levels. When the team or the task names its own criterion, judge against that one.
- **Convergence.** For an iterative solution, the residuals fell by the required factor and the quantity of
  interest stopped changing. A residual that stalled above its tolerance is not convergence.
- **Averages of unsteady results.** Taken over a stated window, long enough, after the start-up transient.
- **Uncertainty of the reference.** When a result is compared with an experiment or a reference solution, state the
  reference's own uncertainty: a difference inside it is not a discrepancy, and agreement inside it is not proof.

## 3. Quick checks you can always run

Units and dimensions; orders of magnitude against a known value; conservation (mass, energy, probabilities that sum
to one); symmetry; a known special case the method must reproduce; the reported number recomputed from the saved
outputs (skill `judge-recheck`).

## 4. Writing it up

For each quantitative claim: what was measured, the spread or resolution evidence behind it, your conclusion
(shown, not shown, can't tell) and its basis. A claim that is not shown is a limitation, or a FAIL when the task's
conclusion rests on it.
