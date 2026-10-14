---
name: casebook
description: >
  Use this when an observation contradicts what you expected — a symptom-indexed record of failures this
  project has already diagnosed, as SYMPTOM → CAUSE → CHECK. Search the words the terminal printed, not the
  diagnosis you suspect. Deliberately has NO triggers: you cannot keyword-match a symptom nobody has
  seen yet, so this skill is LISTED and never injected, and `CASEBOOK.md` beside it is searched on demand —
  one matching entry costs a few tokens whether the file holds 40 entries or 400. A no-match is a normal
  outcome, not a dead end.
version: 1.0.0
---

# casebook — searched, never read

`CASEBOOK.md` in this directory is a lookup table, not a document. Do not read it; grep it.

```bash
grep -i -B1 -A3 '<what you actually see>' CASEBOOK.md
```

**Search what you OBSERVED, not what you think it means.** You search `squeue is empty` or
`continuity error`, never "login-node execution" — the point of the lookup is that you do not yet know the
diagnosis. Try two or three phrasings of the observation before concluding there is no entry.

Each entry is three lines:

```
SYMPTOM   what you OBSERVE — the searchable part, in the words you would type
CAUSE     the mechanism
CHECK     the deterministic test that confirms or rules it out
```

**A `CHECK` is a test to run, not a conclusion to adopt.** An entry tells you what to look at; it never
licenses reporting a cause you have not confirmed. If the check comes back negative, the entry does not
apply — say so and keep diagnosing.

**No match is the expected outcome for anything new.** Record what you found instead, so the next run has
the entry: an observation seen once earns an entry here; **seen twice, it graduates into a deterministic
check** and the entry points at that check. That lifecycle is what keeps this file from growing into
something nobody greps.
