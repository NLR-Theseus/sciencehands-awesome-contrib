# Example: add AtomisticSkills to a ScienceHands team

This example describes a tested way to scaffold a
[learningmatter-mit/AtomisticSkills](https://github.com/learningmatter-mit/AtomisticSkills)
cosolver team from a pinned upstream release.

At the time of writing, upstream is **version 2.0.0**, commit
`5a870a583c179d9b9ee843e7cbde116a6110b4c7`, with an MIT license. It has
**133 skills** in `skills/`. The repository also contains tools, workflows,
rules, scripts, three `uv` environments, and agent-specific MCP configuration.
The add-your-agent helper does not copy or configure those automatically.
Adapt and verify them separately; do not describe a skill-only scaffold as a
working AtomisticSkills installation.

This is an implementation and validation example, not a claim that upstream
has been built or run in every ScienceHands environment. Recheck the upstream
release before implementing or upgrading.

## What the agent should do

The atomistic research cosolver should:

1. classify a request into a direct property query, a computational research
   task, a literature task, or an experimental/procedural task;
2. create a research plan and use the smallest relevant atomistic skills;
3. prepare structures and inputs, run or request simulations, and keep outputs
   in a user-approved research directory;
4. report inputs, method, software, environment, units, uncertainties, and
   failed or unavailable steps;
5. hand the team reproducible files and explicit human decisions rather than
   presenting unsupported scientific conclusions as facts.

The specialist should consult the existing literature and data-analysis agents
for source discovery and statistical interpretation. It should not imply that
MCP tools are available merely because an upstream skill mentions them.

## Important upstream interfaces

AtomisticSkills 2.0.0 separates the framework into tools, skills, and workflows:

| Upstream surface | Meaning | ScienceHands adaptation |
| --- | --- | --- |
| `skills/*/SKILL.md` | Focused, flexible research tutorials | Copy selected skills, review paths and dependencies, add local triggers |
| `src/mcp_server/` | Typed MCP operations | Keep outside the skill-only scaffold; port or bundle servers explicitly |
| `.agents/workflows/` | High-level research roadmaps | Not copied by `create_team.py`; convert selected workflows into prompt or skill content if needed |
| `.agents/rules/` | Upstream research and coding rules | Incorporate relevant rules into the identity prompt or an adapted skill |
| `venv/run` | Shared `cpu`, `mlip`, `fairchem`, and research-stack environments | Provision and test outside the helper; do not assume `uv` or GPU access |
| `configure_mcp.py` | Client-specific MCP and skill registration | It is not a ScienceHands registration mechanism; inspect and adapt its result |

The upstream `general-atomisticskills-setup` skill is especially important. It
requires Linux on x86_64 or aarch64 with glibc 2.28+, or a container fallback
with Docker, Podman, or Apptainer. MLIP/FairChem GPU stacks require compatible
NVIDIA drivers and can download several gigabytes. macOS is supported only
through the container fallback. API keys include Materials Project, Hugging
Face for gated FairChem UMA, Atomate2 remote configuration, and optional ORCA
configuration.

Do not run setup, model downloads, HPC submissions, external database queries,
or container pulls solely as part of scaffolding. The `add-your-agent` helper
copies files and creates a team overlay; it neither installs dependencies nor
runs a live simulation.

## Licensing and source pin

AtomisticSkills is MIT-licensed and its upstream `LICENSE` permits
redistribution, provided the copyright notice and license text are retained.
Record at least:

- upstream repository and URL;
- exact version and commit;
- the skill names and revisions copied;
- adapted files and the reason for each adaptation;
- a repeatable upstream sync procedure.

When copying complete skill directories, preserve upstream copyright and MIT
license notices, attribution, and relative companion files. Do not copy
`venv/` caches or generated environments. Do not silently substitute a newer
release: 2.0.0 replaces 1.x and has moved skills to `skills/`.

## Proposed skill selection

The upstream catalog is broad. Unless the user specifically requests a small subset, 
select *all* skills in favor of silently assuming a restricted set.
For illustrative purposes only, here is an example selection of
skills whose runtime has been provisioned and tested:

```text
skills/atomistic_research_agent/
  general-atomisticskills-rules/
  general-atomisticskills-setup/
  general-workflow-planner/
  general-property-units/
  mat-stability/
  mat-diffusion-analysis/
  mat-dft-vasp/
  ml-mlip-benchmark/
  chem-sorption-gcmc/
  drug-docking-vina/
```

These entries cover instructions, planning, units, stability, diffusion, DFT,
MLIP benchmarking, GCMC, and docking. Warn the user if certain domain skills are included only when their runtime, scripts, MCP servers, data sources, and external binaries are
provisioned. 

Before copying, inspect every selected `SKILL.md`, helper script and reference.
In particular, adapt upstream placeholders such as `${CLAUDE_SKILL_DIR}`,
`server.tool`, plugin-prefixed tool names, and `.claude`-specific instructions
to the actual ScienceHands SDK and MCP configuration. Relative links that point
outside a copied skill directory must be replaced or made explicit.

### Trigger adaptation

The upstream 2.0.0 skill frontmatter shown in its catalog generally provides
`name`, `description`, and `metadata`, but it does not provide ScienceHands
`triggers`. A frontmatter-only copy is therefore ambiguous in this SDK: a skill
without triggers is listed rather than automatically injected.

For this example, add explicit, non-overlapping triggers to each selected skill.
For example:

```yaml
---
name: mat-stability
description: Calculate the thermodynamic stability and energy above the convex hull (E_hull) of a material at 0K.
metadata:
  category: [materials]
  venv: [cpu, mlip]
triggers:
  - stability
  - convex hull
  - energy above hull
  - Ehull
---
```

The identity prompt must explicitly read the setup, rules, and workflow skills
before use even when automatic triggers exist. It must also explain the
installed listing for any `listed_only` skill.

Use `scripts/check_skill_loading.py` and
`scripts/check_skill_triggers.py` after adaptation. Test exact names,
descriptions, trigger matches, trigger collisions, slash-name discovery,
and the actual OpenHands SDK loader; do not infer behavior from frontmatter
alone.

## Verified runtime setup for this example

The upstream 2.0.0 checkout was also tested on macOS arm64 with Docker. The
macOS host has no NVIDIA GPU, so native Linux CUDA execution is unavailable.
The launcher selected Docker fallback for its published images.

The following environments were pulled and made available:

- `atomisticskills-cpu:2.0.0`: 4.45 GB
- `atomisticskills-mlip:2.0.0`: 11.5 GB
- `atomisticskills-fairchem:2.0.0`: 10.8 GB

The setup required a temporary Bash 3.2 compatibility shim because the
upstream launcher uses `mapfile`, while macOS `/bin/bash` is Bash 3.2. This
shim changes only the temporary test checkout. Report or patch that
compatibility issue separately when changing the upstream pin.

Runtime checks passed:

- `venv/run --doctor` identified Darwin arm64, Docker, and no GPU.
- The CPU image launched Python 3.12.3.
- `pymatgen`, ASE, NumPy, and Matplotlib loaded in the CPU image.
- The MLIP image loaded Torch, MACE, and MatGL 4.1.2.
- The FairChem image loaded Torch and `fairchem.core`.
- The MLIP and FairChem images reported `cuda_available=False`.
- Project-scoped Codex MCP configuration was generated for all 10 upstream
  servers, with every server starting through `venv/run --server <name>`.

An actual CPU-only skill execution also passed:

```text
Skill: mat-diffusion-analysis/analyze_diffusion.py
Input: 200-frame synthetic ASE trajectory with a periodic framework and one
       mobile Li atom
Output: smoke/diffusion/output/diffusion_results.json
Plot: smoke/diffusion/output/msd_Li.png
Result: diffusivity 1.1441746841853019e-06 cm^2/s
```

This proves the CPU image, script entrypoint, scientific dependencies,
trajectory conversion, analyzer, JSON result, and plot generation execute
on this host. It does not prove an MLIP or FairChem model run, because no
CUDA GPU is available. It also does not prove Materials Project access,
Hugging Face credentials, Atomate2 remote execution, ORCA, VASP, or external
compute.

## Identity and team wiring

The helper uses the highest numbered default variation. At present that is
`SH_DEFAULT_TEAM_1`, with four general identities and no
`plan_verifier_agent`. Recheck the manifest before execution.

Create a prompt in a temporary file. It should resemble:

```jinja2
<IDENTITY_CLASS name="Atomistic Research Agent">
You are an atomistic materials and chemistry research specialist.

Read general-atomisticskills-rules and general-atomisticskills-setup before
the first computational task. Read general-workflow-planner before a
multi-stage campaign and general-property-units before reporting energies,
forces, or stress.

Choose only skills that match the request and the runtime that is actually
available. Before running external software or an MCP tool, verify that its
environment, executable, data source, license, credentials, and compute
destination have been made available to this team. Never claim an MCP tool
exists if it is not loaded.

Plan the work, obtain approval for expensive, external, or destructive
operations, and preserve human-authored inputs. Store generated artifacts in
the approved research directory. Report exact commands, versions, units,
assumptions, and failures. Distinguish calculations from experimental
observations and estimates from measured values.

Consult the literature agent for source discovery and the data-analysis agent
for statistical interpretation. Escalate missing permissions or credentials
instead of silently substituting a sample result. Do not publish, submit,
push, merge, or spend remote resources unless explicitly authorized.
</IDENTITY_CLASS>
```

The proposed team and identity config shape is:

```yaml
identity_class: atomistic_research_agent
description: >
  Plans and executes atomistic materials, chemistry, MLIP, DFT, and
  molecular research using installed AtomisticSkills capabilities.
consult_on: atomistic simulation, MLIPs, DFT, diffusion, stability, docking,
  sorption, and molecular or materials workflows
known_limitations: >
  Requires a provisioned runtime and compatible tools; does not replace
  experimental validation or independently verify scientific correctness.
prompt: identity_classes/atomistic_research_agent.aa.j2
skills_dir:
  - skills/atomistic_research_agent/general-atomisticskills-rules
  - skills/atomistic_research_agent/general-atomisticskills-setup
  - skills/atomistic_research_agent/general-workflow-planner
  - skills/atomistic_research_agent/general-property-units
  - skills/atomistic_research_agent/mat-stability
  - skills/atomistic_research_agent/mat-diffusion-analysis
  - skills/atomistic_research_agent/mat-dft-vasp
  - skills/atomistic_research_agent/ml-mlip-benchmark
  - skills/atomistic_research_agent/chem-sorption-gcmc
  - skills/atomistic_research_agent/drug-docking-vina
openhands_tools:
  - name: terminal
  - name: file_editor
```

Keep `skills_dir` explicitly limited to the selected skills; it replaces the
base identity's skill list. The helper does not infer upstream MCP server
configuration. Add `mcpServers` only after implementing and testing real
ScienceHands MCP profiles. Do not add `delegate` unless subagent delegation
has been deliberately designed and tested.

Before running the helper, show the user all arguments, the complete prompt,
the effective base variation, selected skills, destination paths, license
notice, runtime blockers, and unimplemented MCP/workflow surfaces. Obtain one
consolidated approval, including permission to copy the MIT-licensed skill
directories. Then write the approved prompt to a temporary file and run:

```bash
python3 add-your-agent/scripts/create_team.py \
  --team atomistic --agent atomistic_research_agent \
  --skills-dir /path/to/approved-adapted-atomistic-skills \
  --prompt-file /tmp/approved-atomistic-prompt.j2 \
  --description "Plans and executes atomistic materials and chemistry research." \
  --consult-on "Atomistic simulation, MLIPs, DFT, diffusion, stability, docking, and sorption" \
  --limitations "Requires a provisioned runtime and compatible tools; does not replace experiments."
```

The helper creates `agent_teams/atomistic/`,
`skills/atomistic_research_agent/`, and
`SH_ATOMISTIC_TEAM_0`, derived from the highest default variation. Its result
must be reviewed; it does not install anything or adapt upstream dependencies.

## Installation and runtime test

On an isolated compatible ScienceHands checkout, run:

```bash
./scripts/unpack.sh \
  --team atomistic \
  --variation SH_ATOMISTIC_TEAM_0 \
  --sciencehands-root /path/to/sciencehands/sciencehands \
  --mode copy
```

Confirm:

- the selected identity, prompt, and every skill exist;
- inherited identities and capabilities remain installed;
- `SH_DEFAULT_TEAM_0` and `SH_DEFAULT_TEAM_1` do not gain the atomistic
  identity;
- the selected variation exposes `atomistic_research_agent`;
- the prompt names skills and MCP tools that actually exist;
- skill loading and trigger collisions are clean;
- switching or restoring teams does not overwrite unowned files.

One team/variation is active at a time. Adding this member to another team
requires that team's manifest and variation to include the identity and its
skill entries. Restart or reload the target engine if it caches team overlays.

Then verify in the real deployment:

1. `list_available_roles` shows `atomistic_research_agent`.
2. Recruit it with a distinct member name.
3. Inspect `venv/run --doctor` and the host/container runtime.
4. Confirm API keys, MCP servers, data access, and shared storage.
5. Exercise a cheap, approved, offline or CPU task.
6. Inspect generated files, units, commands, logs, and limitations.

Do not run setup or a live model solely from scaffolding. For a live test,
obtain approval for downloads, credentials, compute, and external services.

## Acceptance test matrix

| Check | Offline result | Live/opt-in result |
| --- | --- | --- |
| Source licensing and pin | MIT notice preserved; exact commit recorded | N/A |
| Team scaffold | Helper succeeds and generated manifest is valid | Target loads the variation |
| Skill metadata | Every selected skill parses and loads; triggers are distinct | Trigger behavior matches intended phrases |
| Skill paths | All `SKILL.md`, references and scripts exist | Cross-skill relative paths resolve |
| Runtime setup | `venv/run --doctor` can be described and tested | Native/container backend starts, GPU visible only if required |
| MCP tools | Missing servers are surfaced explicitly | Named tools exist and execute in the deployed environment |
| Human approval | High-cost/external steps are not executed | Team stops for approval and records it |
| Deliverables | Scaffold and static validation pass | Files, plots, logs, units, and errors are accessible |

## Example end-to-end smoke test

Use only a small CPU-safe test on a host whose runtime is already provisioned:

1. recruit `atomistic_research_agent`;
2. ask it to plan and inspect the unit conventions for a lithium intercalation
   property calculation;
3. require it to read `general-property-units` and produce a research plan;
4. verify it uses `eV`, `eV/atom`, `eV/Å`, and `eV/Å³` appropriately;
5. verify that it does not claim to have relaxed a structure or run an MLIP;
6. run `venv/run --doctor` in the provisioned upstream checkout;
7. inspect that no external database, model download, HPC submission, or
   publication occurred.

For a live materials calculation, choose an approved structure and property,
verify MCP server availability, preserve the method and seeds, run in a
separate research directory, and inspect logs and scientific uncertainty.
Success means the team can discover the identity, load the adapted skills,
reach only provisioned capabilities, and hand back reproducible deliverables
and visible blockers.
