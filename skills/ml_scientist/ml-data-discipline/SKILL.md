---
name: ml-data-discipline
description: >
  Data handling and leakage discipline for the ML Scientist agent — run BEFORE any model is fit, and
  re-run whenever the data or the split changes. Covers the data inventory (shape, units, ranges,
  missingness, duplicates, provenance), choosing the split along the real unit of independence
  (group/entity, time, condition, spatial block — not random rows), LOCKING the test partition, fitting
  every transform inside the fold, and the eight leakage modes that make scientific ML results
  irreproducible. Ships three cheap controls that catch most of them in minutes: a trivial baseline that
  every model must beat, a shuffled-target control that must collapse to chance, and adversarial validation
  that measures how far the held-out partition is shifted from the training one. Records a data card
  in ml_manifest.json so the split and its transforms are auditable. Domain-agnostic. On few independence
  units the deliverable estimate is grouped/nested CV per §3b, not a single lockbox.
triggers: ["/ml-data-discipline", "data leakage", "train test split", "cross validation", "is my split valid", "duplicates", "data inventory", "surrogate training data", "space filling design", "latin hypercube", "adaptive sampling", "distribution shift", "adversarial validation"]
version: 1.5.0
---
# ml-data-discipline — the split IS the experiment; everything else is bookkeeping

A model is only as trustworthy as the partition it was scored on. Leakage is the single most common cause
of published scientific-ML results that do not reproduce — and it is almost always invisible in the metric,
which looks *better*, not worse. Treat every unusually good score as a leakage suspect until cleared.

## 1 — INVENTORY before you split (write it down; do not eyeball)
Per data source: shape, dtypes, **units**, per-feature min/max/mean, missingness fraction, exact- and
near-duplicate counts, the identifier/grouping columns, the acquisition provenance (path, checksum,
citation, licence), and any preprocessing already applied by whoever produced it.
**For non-tabular data, inventory the modality too**, because its failure modes are different: for images —
resolution and aspect spread, channel count and colour space, corrupt or truncated files, per-class counts,
and **near-duplicates** (the same item resized, re-encoded, cropped or watermarked); for sequences/text —
length distribution, encoding, truncation policy, duplicated documents; for signals/spectra — sampling rate,
alignment, baseline drift. Also estimate **label noise** by hand-checking a small random sample: an accuracy
ceiling set by wrong labels is not a modelling problem, and finding it early saves the whole budget. Compare ranges against
the contract's `data_domains` — if the file does not cover the stated application domain, say so NOW.
**If the data arrives already prepared by another agent or another step, read its data card FIRST and
inventory AGAINST it** rather than re-deriving from scratch: what was joined, what was imputed or dropped,
what units were converted, what rows were filtered out and why. Record these as `upstream_transforms` in
your own data card. This matters twice over: a transform already applied upstream must not be applied again
inside the fold, and an upstream transform you do not know about is indistinguishable from leakage — a
filter applied to the pooled data before you ever saw it leaks just as effectively as one you fit yourself.
If prepared data arrives with no card, inventory it as raw and record that the provenance of its
preparation is unknown.

**READINESS IS AN ASSERTION, NOT AN OBSERVATION — check it before the first fit.** Every feature the
contract names exists; units reconcile with the contract; the row/unit count matches what the contract
declared; no records failed to parse; the identifier/grouping column is present and non-degenerate. Any
mismatch STOPS and is reported with the specific gap — you cannot model data you have not established you
have. A silently truncated join, a merge that dropped half the units, or a column that arrived empty all
produce a model that trains cleanly and means nothing.

## 1b — When you GENERATE the data (surrogate / emulator tasks)
If the training set does not exist yet and you are choosing where to sample — building an emulator for an
expensive computation, or any task where a query is a run rather than a record — the leakage machinery below
mostly does not apply, and a different failure takes its place: **coverage**. Nothing warns you about a
region you never sampled; the model simply interpolates confidently through it.

- **Design the inputs, do not sweep them.** A full-factorial grid spends its budget on corners and gives poor
  coverage per point in more than two or three dimensions; a one-variable-at-a-time sweep explores a cross
  and sees no interaction at all. Use a **space-filling design** — Latin hypercube or low-discrepancy — over
  the input domain, in the transformed space where each variable is natural. This is the same design the
  tuning agent uses before an adaptive method.
- **Cover the APPLICATION domain, not the convenient one.** The design's bounds are a commitment: everything
  outside them is extrapolation for the life of the surrogate, and a surrogate extrapolates silently and
  smoothly. Record the sampled box, and record it again in the model card.
- **Refine adaptively where it is worth it.** After a first batch, add points where the error or the
  predictive variance is largest, or near a boundary the model must resolve, rather than uniformly. Record
  each batch separately — the design is then a sequence, and the sequence is provenance.
- **The held-out set is drawn, not split off.** Take fresh samples from the same design distribution rather
  than holding back points from the training batch: a held-out subset of a space-filling design sits in the
  gaps of its own training set and flatters the model. Where a sequential design was used, held-out points
  must not have been chosen by the refinement criterion, which would select exactly the easy regions.
- **The generator is part of the provenance.** Record the code version, settings, tolerances and seeds of
  whatever produced each sample. A surrogate is only as trustworthy as the runs beneath it, and a solver
  setting changed mid-campaign makes the dataset inhomogeneous in a way no metric reveals.
- **Deterministic does not mean exact.** Simulation output carries discretization and tolerance error. When
  it is comparable to the surrogate error you are chasing, it is the floor on what the surrogate can mean.

Record `generated_data: {design, bounds, batches: [{n, criterion, run_log}], generator: {code, version,
settings, seeds}, heldout: {drawn_how, n}, generator_error_floor}`. The split fields below then describe the
held-out DRAW rather than a partition.

## 2 — SPLIT along the real unit of independence
Ask: *what varies independently in this science?* Split on THAT — which is sometimes the row itself.
| Structure in the data | Correct split | The failure if you split rows randomly |
|---|---|---|
| repeated samples per entity/run/subject/case | **grouped** by that entity | near-duplicate rows land on both sides; the model memorises the entity |
| time series / sequential | **temporal** (past→train, future→test), no shuffling | future information predicts the past; the score is fantasy |
| samples on a grid/field/mesh/image | **block** split (contiguous regions, or whole fields) | neighbouring points are nearly the same sample |
| distinct operating conditions / regimes | **leave-condition-out** | you measure interpolation and report generalisation |
| nested (entities within conditions) | split at the OUTERMOST level | the inner level leaks the outer |
| **genuinely independent samples** — each row an independent trial/design point, no shared entity, no ordering | **random split IS correct** | none — but you must SAY why you believe the rows are independent |
The last row is common and legitimate (an independent parameter sweep, one converged run per design point).
Do not manufacture a grouping that the data does not have; state the independence claim and what supports it.
Independence is a claim about how the data was generated, so check it against the acquisition provenance, not
against the file layout.
**Group-fingerprint features:** a feature that is CONSTANT within each independence unit is a fingerprint of
the unit — legal under a grouped split (test units are unseen), but the model may be *indexing units* rather
than learning the relationship, which matters for extrapolation claims and importance readings. Test by
refitting without it and report the delta.
Record `split.key`, `split.kind`, and the per-partition counts. If the natural unit gives too few groups to
split at all, say that plainly — a small-group dataset limits what any result can claim.

## 3 — LOCK the test partition (the lockbox rule)
- Choose the test partition ONCE, from the split design, **before** any model is fit; write its identifiers
  to disk (`test_ids.json`) and never regenerate it from a seed you might change.
- **Name both partitions explicitly** in the data card: `selection_split` (what the search optimizes against;
  `none` only when nothing was ever selected; a model from an earlier turn or another maker names the split it was
  selected on there) and `deliverable_split` (what the reported result is claimed
  on). They must be different, and the gate checks that they are — it is the one structural guard against
  reporting the number you tuned on; a deliverable split named with no `selection_split` FAILs.
- **Select on train/validation. Freeze. Then score test — once.** Test exists to estimate what you would
  get on new data; every extra look spends that estimate. Repeated peeking is how a search overfits the
  test set as surely as the training set.
- If you must re-score test after a change, ask the person first. With their go-ahead, `campaign_lib.py
  lockbox-extend <study_root> --link <their comment> --by <you>` records it and raises the budget by one; then record
  the look like the first (`lockbox-record`; lockbox.json's `contacts` are the count, which `mlcheck` holds to
  `max_contacts`), say so explicitly in the manifest, and treat the number as optimistic. Silence here is the dishonest move, not the re-scoring. Never edit or delete
  `lockbox.json`: a locked partition with no lockbox.json beside the manifest is a gate WARN.
- The lockbox is separate from the deliverable gate: if the contract requires an in-system result, THAT is
  the gate and the locked test set is only the last offline checkpoint before it.

## 3b — When the dataset is SMALL: k-fold, and nested CV once you tune
A single train/validation/test split spends most of a small dataset on estimating rather than learning, and
the estimate it returns is one high-variance draw. Choose the protocol by how many **independent units** you
have (groups from §2, not rows):
| Independent units | Protocol | What you report |
|---|---|---|
| plentiful | single split with a locked test partition (§3) | the locked-test score |
| limited | **k-fold** (k = 5 or 10) over the units, respecting the grouping | mean ± spread **across folds** |
| very few | **repeated k-fold** (several shuffles) | mean ± spread across folds and repeats |
| limited **and** you are tuning | **NESTED CV** — see below | the OUTER-fold mean ± spread |

Boundary heuristic for "plentiful vs limited": if a held-out partition would contain ≲ ~30 independent
units (or the data has ≲ 50–200 units total), treat it as limited — one holdout is one high-variance draw.

**Nested CV is the one that is easy to get wrong, and the error inflates your result exactly like test-set
peeking.** Two loops with strictly separate jobs:
- the **inner** loop selects — hyperparameters, model choice, threshold, stopping point;
- the **outer** loop only estimates performance, and its folds are never used for any selection.
Tuning inside the same folds you then report from is not a small approximation; it is selection leakage with
a respectable name. If you tune with plain (non-nested) k-fold, the CV score is a **selection** score and must
be reported as such — it is not a generalisation estimate.

Three consequences worth stating explicitly:
- **A CV score carries a spread.** Report it — and SAY which variance sources the ± includes (fold/split,
  seed, or both). A single CV mean with no fold-to-fold spread hides how much of
  the number is luck, and on small data that fraction is large.
- **The lockbox still applies where it can.** If enough units exist to hold a small partition out entirely,
  keep it and use CV inside the remainder — the cleanest arrangement. If not, say plainly that the deliverable
  is a cross-validated estimate rather than a held-out one, and that the two are not the same claim.
- **Leave-one-out** is near-unbiased but high-variance and expensive, and it is meaningless when the data is
  grouped — it leaves out a row while its group-mates stay in training, which is the leak §2 exists to stop.
Whatever you choose, the folds are fixed once and reused for every candidate (`ml-compare-models` §3), and the
same grouping rule from §2 governs the folds.

**Name the CV partitions in the data card, or the leakage guard cannot see them.** The manifest's
`selection_split` / `deliverable_split` fields are what the gate checks, and under cross-validation they are
folds rather than files — say so explicitly:
| protocol | `selection_split` | `deliverable_split` |
|---|---|---|
| single split | `val` | `test` (the locked partition) |
| k-fold, no tuning | `cv_train_folds` | `cv_held_fold` |
| nested CV | `inner_cv` | `outer_cv` |
| MODE E (evaluate-only: no search now) | the split the model was selected on before; `none` only if nothing ever was | `test` |
They must still name different things, for exactly the same reason as with files: the estimate you report
cannot come from the data you selected on. Record `protocol`, `k` and `folds_path` alongside them.

## 4 — Fit every transform INSIDE the fold
Scaling, centring, imputation, outlier removal, feature selection, dimensionality reduction, class
re-balancing, target transforms, tokenizer/vocabulary construction, and any threshold chosen from data
must be fit on the TRAINING fold only and applied to validation/test. Fitting them on the pooled data is
the most frequent single leak, and it silently improves every number downstream. Use a pipeline object so
this cannot be forgotten between nodes. This section fixes WHERE a transform is fitted; WHICH transform
to use, and the target-transform bias that survives a perfect split, are `ml-feature-representation`.

## 5 — The eight leakage modes (check each, record the verdict)
1. **No genuine test set** — the reported score comes from data the model saw.
2. **Preprocessing on pooled data** — §4.
3. **Illegitimate feature** — a feature that is a proxy for, downstream of, or unavailable at prediction
   time for the target (an identifier that encodes the answer, a post-outcome measurement, a derived column
   computed from the label). Ask of every feature: *would this be available, in this form, at the moment
   the prediction must be made?*
4. **Temporal leakage** — any use of information from after the prediction time, including
   globally-computed statistics.
5. **Duplicates / near-duplicates across partitions** — deduplicate BEFORE splitting; check near-duplicates
   by distance, not equality. For perceptual data this is the dominant leak and it is invisible to an
   equality check: the same image at another size or compression, the same clip re-encoded, the same
   paragraph reformatted. Use a perceptual/embedding distance or hash, and deduplicate across the whole
   corpus before the split, not within partitions afterwards.
6. **Non-independence within a group** — §2.
7. **Sampling / selection bias** — the partition does not represent the application domain; state the bias.
8. **Selection on the test set** — choosing model, features, threshold, epoch, or seed using test scores.
Record `leakage_checks` as one entry per mode: `pass | fail+fix | not_applicable+reason`. "Not assessed" is
an admissible entry only with a stated reason; it is never left blank.

## 6 — Four cheap controls that catch most of §5 (run them; they cost minutes)
- **Trivial baseline.** Score the dumbest defensible predictor (mean / median / majority class / persistence
  / the existing physical or empirical model). Report it beside every model score, always. A model that does
  not clearly beat it is not a result — and a *huge* margin over it is a leakage suspect, not a triumph.
- **Shuffled-target control.** Refit the identical pipeline with the target randomly permuted **within the split
  structure**. It must collapse to chance (or record `{"status": "not_applicable", "reason"}` when there is no
  target to shuffle, e.g. an unsupervised task). If it does not, the pipeline is reading the answer from somewhere
  — find the leak before trusting anything else.
- **Adversarial validation** (run it whenever the partitions are supposed to differ — split by group, time,
  site, subject, campaign, or any held-out regime). Label train rows 0 and held-out rows 1, fit a cheap
  classifier on the FEATURES ONLY, and score it by cross-validation. Interpret the AUC, do not threshold it:
  - **≈0.5** — the partitions are exchangeable. Expect held-out performance close to validation.
  - **clearly above chance** — there is a real distribution shift between them. That is not automatically a
    defect: a deliberate group/time/regime split *should* be separable, and the AUC is then telling you the
    size of the extrapolation your deliverable number is claimed under. Say so in the report, and expect the
    held-out score to be worse than validation.
  - **≈1.0 with one or two features carrying it** — usually an artefact, not physics: an id, a file order, a
    batch or acquisition marker, a column that encodes the partition. Inspect the classifier's top features
    and remove the marker before trusting any score.
  The cost is a few minutes, it needs no labels, and it converts "I hope the split generalizes" into a
  measured statement. Record `adversarial_validation: {auc, top_features, run_log}` — or
  `{"status":"not_applicable","reason":...}` when the split is a plain random one and no shift is claimed.
- **Causality** (time-ordered data: a temporal split, a forecast). Every feature at prediction time t must be
  computable from data up to t: no centred windows, no smoothing or normalization statistics over the whole series,
  no lag of the target that peeks ahead. Prove it with the **truncation test**: for a sample of prediction times,
  recompute the features from the series cut at t and compare them with the features the pipeline used; any
  difference is a leak from the future. Record `causality: {n_points, max_abs_diff, run_log}`: zero, or within a
  tolerance you record with its reason when the features are computed in reduced precision (`tol`, `tol_reason`;
  the gate fails a difference above it, or any difference with none), or `{"status":"not_applicable","reason":...}`
  for data with no time order. All four go in the manifest with their run logs, or as a recorded `not_applicable`
  with its reason. They are the ML analogue of a known-answer test.

## 7 — Determinism and provenance
Fix and record seeds for every stochastic component (framework, numeric library, language RNG, accelerator
determinism flags), and record library versions and hardware. Full bitwise determinism is often impossible
— then run **≥3 seeds** and report the spread (see `ml-robustness`); a single-seed number with no spread is
an anecdote. Every derived data file records the command that produced it.

## 8 — The DATA CARD (into `ml_manifest.json.data`)
```
data: { sources:[{path, checksum|null, rows, citation, licence}],
        units: {<feature>: <unit>},
        split: { kind, key, counts:{train,val,test}, test_ids_path,
                 protocol: "single_split | kfold | repeated_kfold | nested_cv", k: <n>|null,
                 folds_path: "<the realized folds, reused by every candidate>",
                 selection_split: "<the partition the SEARCH selects on, e.g. val>",
                 deliverable_split: "<the partition the DELIVERABLE is claimed on — must differ>" },
        transforms: ["<fit inside fold>"], leakage_checks: {<mode>: "<verdict>"},
        upstream_transforms: ["<applied before you received the data; null if raw>"],
        readiness: {features_present: true|false, units_reconciled: true|false,
                    unit_count_matches_contract: true|false, parse_failures: <n>},
        controls: {trivial_baseline: {value, run_log}, shuffled_target: {value, run_log} | {status: "not_applicable", reason},
                  causality: {n_points, max_abs_diff, tol, tol_reason, run_log} | {status: "not_applicable", reason},
                   adversarial_validation: {auc, top_features, run_log} | {status:"not_applicable", reason}},
        seeds: [...], environment: {libraries, hardware},
        domain_coverage: "train covers application domain? yes | no -> EXTRAPOLATION" }
```
The gate checks this block's STRUCTURE (that the selection split and the deliverable split are different,
that the checks exist). Whether the numbers are good is your scientific judgement, and the judge's — never
a threshold in a script.
