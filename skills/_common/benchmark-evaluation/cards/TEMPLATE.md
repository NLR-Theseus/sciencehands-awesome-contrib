# <benchmark name> — benchmark card

A card records what one benchmark fixes, so the next task on it starts from facts instead of a search. It is a
starting point only: the task's own words win. A card is added by people, by pull request, after a run has used it
and the anchor in it was reproduced. Keep it short; link to the benchmark's own documentation for everything else.

| field | value | source |
|---|---|---|
| `scorer` | `self` / `official` / `hidden` | |
| `metric` | the official metric, verbatim, its direction, and the code or formula that defines it | |
| `format` | the deliverable's exact form; the checker and how to run it | |
| `anchors` | published scores, `[{what, score, source}]` as in the skill's §1, each with the run that reproduced it | |
| `test_axis` | what the test generalizes over (one or more of `time`, `conditions`, `cases`, `space`) | |
| `splits_given` | the benchmark's partitions and where their files are | |
| `submission_budget` | looks allowed, and who submits | |
| `timing` | whether time or cost is scored or capped, and how it is measured | |
| `data` | where the data lives (a path the task names, or the download), its size, its licence | |

**Traps seen in a run** (one line each, with the run it came from): units, normalisation, file naming, case order,
anything that made a correct model score badly.
