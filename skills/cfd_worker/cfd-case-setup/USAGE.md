# case_lib.py — usage card

Generated from the code by `scripts/gen_usage_cards.py`; do not edit by hand (a test fails if this card and the code disagree).
**Read this card instead of the source.** Everything below is the exact interface.

**What it is for:** what a case's mesh topology requires of its setup (read from constant/polyMesh/boundary).

## Command line: `python3 case_lib.py <command> ...`

| Command | What it does |
|---|---|
| `selftest` | known-answer suite |

## Common recipes

- `topology_requirements(read_boundary(<case>/constant/polyMesh/boundary))` lists what the setup must provide (e.g. a driving force for a streamwise-periodic domain).

## Functions by task (Python: `import case_lib`)

### Topology
- `read_boundary(case_dir)` — [{name, type, nFaces, neighbourPatch, transform, separation}] from constant/polyMesh/boundary.
- `topology_requirements(case_dir)` — What this mesh REQUIRES of the setup, plus whether the case currently has it.
