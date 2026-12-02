# Example: add a TRACE cosolver to a ScienceHands team

This is an implementation plan, not an installed agent. It uses
[trace-agentkit](https://github.nlr.gov/TRACE/trace-agentkit) as the example
and proposes a new `trace` team derived from the existing default team. The
result should be a
recruitable **identity class**, not a new ScienceHands role or a standalone
agent server. A coadvisor can recruit a persistent team member from that
class and consult it on a physical-system degradation and failure model.

The plan is based on trace-agentkit v0.0.8 (checkout `21dfc1c`) and the contrib
checkout `22d69e1`. Recheck the interfaces when implementing it.

The helper `scripts/create_team.py` scaffolds this layout from the highest
numbered default variation, currently `SH_DEFAULT_TEAM_1` (four identities),
plus `trace_agent`. Recheck the highest number when running it. It does not
perform the TRACE-specific adaptations or validation described below.

## What the agent should do

Given a project location, an investigation brief, and available evidence, the
TRACE cosolver should build and maintain a trace-agentkit project: a system
graph, stressors, evidence-backed claims and citations, causal links and end
states, narratives, and a report. It should use `trc` to inspect and validate
the model, and hand the team the locations of the files, build diagnostics,
evidence gaps, and unresolved decisions. A clean `trc build` establishes
structural validity, not scientific correctness.

The agent is not a general simulation, experimental, or literature-search
replacement. Consult the existing literature agent for source discovery and
other specialists for domain expertise; TRACE itself does not implement
literature search. The TRACE cosolver remains responsible for checking that
evidence supports the records it writes. Do not invent citations or turn
unsupported hypotheses into established facts.

## Files to add

Create a separate team based on the
[default team](../../agent_teams/default/team_config.yaml), leaving the existing
default team and its variations unchanged. For example:

```text
agent_teams/trace/
  configs/trace_team.yaml                  # derived default role config
  configs/{data_analysis_agent,computational_scientist,literature_agent,plan_verifier_agent,reviewer_agent}.yaml
  identity_classes/                        # copied default identity prompts
  configs/trace_agent.yaml
  identity_classes/trace_agent.aa.j2
  team_config.yaml                         # derived team manifest
skills/trace_agent/
  trace-start/SKILL.md
  trace-interview/SKILL.md
  trace-system/{SKILL.md,reference.md}
  trace-model/{SKILL.md,reference.md}
  trace-narratives/{SKILL.md,reference.md}
  trace-review/{SKILL.md,reference.md}
  trace-report/SKILL.md
  trace-checkpoint/SKILL.md
  trace-upgrade/{SKILL.md,reference.md}
tests/
  test_unpack_sciencehands.py              # extend existing installer tests
  test_trace_cosolver.py                   # focused integration tests
```

These are proposed paths. The helper copies all default identity files, but
the selected variation enables only its listed identities: currently four,
without `plan_verifier_agent`, plus the new TRACE identity. The helper also
copies the nine supplied `trace-*` skills and companion references.

Inspect the upstream skills in `src/trace_agentkit/skills/` and plan
adaptations preserving relative links and upstream attribution. Before copying,
confirm permission and licensing for redistribution: the inspected TRACE
checkout has no tracked license file. Do not silently relicense it. Record the
upstream version and revision, the local adaptations, and a repeatable
sync/review procedure. The reference files are generated from TRACE's ontology;
refresh them from the same upstream release rather than editing their
definitions independently.

| Skill | Responsibility and ScienceHands adaptation |
| --- | --- |
| `trace-start` | Orient with status and choose the next phase; explicitly invoke/read it because upstream marks it user-invoked. |
| `trace-interview` | Obtain missing objective, system, context, observations, and constraints; route questions and confirmation through the team to the human. |
| `trace-system` | Draft the system graph and get human confirmation before model construction; provide a viewer artifact or an accessible review alternative. |
| `trace-model` | Create stressors, claims, citations, enablements, terminations, subsets and end states, using the reference and `trc` templates. |
| `trace-narratives` | Write linked causal stories in `analysis/`. |
| `trace-review` | Review scientific coherence and evidence independently of structural checks; report the highest-priority gaps. |
| `trace-report` | Answer the brief from the model with record IDs, evidence and limitations. Do not publish without explicit authorization. |
| `trace-checkpoint` | Run the build and hand off changes and diagnostics using ScienceHands' repository/PR workflow; do not blindly run the upstream commit, push or merge procedure. |
| `trace-upgrade` | Only for a deliberately approved upgrade; align the project pin, generated references, and installed skill revision and revalidate. Upstream marks it user-invoked. |

Keep the ontology and validator in trace-agentkit, not a second implementation
in contrib. Add unambiguous ScienceHands `triggers` to adapted skills where
automatic injection is appropriate; otherwise make them discoverable and have
the identity prompt instruct the agent to read them explicitly. In particular,
do not assume `/trace-start`, `disable-model-invocation`, or the project's
`.agents/skills` will behave in ScienceHands exactly as in Claude Code.
Check actual SDK loading, trigger matching, and skill-name collisions. The
identity should explicitly read the relevant skill before each phase.

## Identity and team wiring

The helper generates a config following the existing
[literature identity](../../agent_teams/default/configs/literature_agent.yaml).
Its shape will resemble:

```yaml
identity_class: trace_agent
description: >
  Builds evidence-backed TRACE models of physical-system degradation and failure.
consult_on: degradation mechanisms, causal failure pathways, TRACE models
known_limitations: >
  Does not independently validate physical truth or perform experiments;
  literature and domain specialists may be needed.
prompt: identity_classes/trace_agent.aa.j2
skills_dir:
  - skills/trace_agent/trace-start
  - skills/trace_agent/trace-interview
  - skills/trace_agent/trace-system
  - skills/trace_agent/trace-model
  - skills/trace_agent/trace-narratives
  - skills/trace_agent/trace-review
  - skills/trace_agent/trace-report
  - skills/trace_agent/trace-checkpoint
  - skills/trace_agent/trace-upgrade
openhands_tools:
  - name: terminal
  - name: file_editor
```

The prompt should identify the specialist, describe when to consult others,
require the appropriate skills and project instructions to be read, and state
the handoff and human-review rules above. Use team communication to ask the
coadvisor to obtain missing information or approval rather than pretending a
human confirmed it. The cosolver's base profile supplies team communication;
verify it in the target deployment. Add `delegate` only if subagent delegation
is actually needed; a team identity is not the same thing as a
`cosolver_subagents` entry. `skills_dir` replaces, rather than augments, the
base skills, so explicitly add any other skills the identity truly needs.

Inspect the supplied skills and derive the proposed identity prompt and
arguments as described in the parent skill. Before running the helper, present
the user with all arguments, the complete prompt, effective base variation,
selected skills, destination paths and any licensing uncertainty; obtain one
consolidated confirmation, including permission to copy. After approval, prepare
the adapted skill folder and write the approved prompt to a temporary file.
Then run the approved command from the contrib root, for example:

```bash
python3 add-your-agent/scripts/create_team.py \
  --team trace --agent trace_agent \
  --skills-dir /path/to/approved-adapted-trace-skills \
  --prompt-file /path/to/approved-trace-prompt.j2 \
  --description "Builds TRACE models of degradation and failure." \
  --consult-on "Causal degradation and failure pathways" \
  --limitations "Does not independently validate physical truth."
```

The helper copies the default team files, retains its shared skill and MCP
entries, creates `configs/trace_team.yaml`, and adds the new identity and each
skill as an individual `skills` entry. It creates `SH_TRACE_TEAM_0` from the
highest numbered default variation plus `trace_agent`, preserving that
variation's overrides. Review the generated files and test inherited
capabilities. Do not declare a new `skill_packs` domain: the current installer
supports only `cfd`, `ml`, and `opt` with domain-specific shared skills and
gates. The manifest installs its `skills` for every variation, regardless of
which identities a variation selects.

For an illustrative install **after implementation**, run:

```bash
./scripts/unpack.sh --team trace --variation SH_TRACE_TEAM_0 \
  --sciencehands-root /path/to/sciencehands/sciencehands --mode copy
```

The installer selects one overlay/variation at a time; it does not compose
independently installed teams. To add this member to another team, include
the identity and skills in that team's manifest/variation too, or design
composition separately. Check the target engine's active-team selection and
restart/reload it as required; then verify `list_available_roles` exposes
`trace_agent` and recruit it with a distinct member name.

## Project and runtime contract

1. **Choose the project root first.** Prefer an existing, intentionally
   provisioned TRACE project in the shared workspace. Run `uv run trc status`
   and all other `trc` commands from that project root. Read its `AGENTS.md`,
   `CUSTOM_INSTRUCTIONS.md`, brief and inputs explicitly, not just the
   installed identity skills.
2. For a new project, agree where it belongs and who owns its Git lifecycle
   before initialization. `trc init` only accepts an empty directory (apart
   from `.git`), writes a project, initializes Git if needed, stages all files,
   and commits setup. Do not run it blindly inside the team's existing
   nonempty repository, or create a nested Git repository without agreement.
   Adapting TRACE into an existing ScienceHands repository requires a
   separately reviewed bootstrap, not a claim that `trc init` supports it.
3. Ensure the actual execution environment, including Docker when used, has
   Python 3.11+, `uv`, Git, the project files, and access to the pinned
   trace-agentkit dependency. The upstream project pin fetches v0.0.8 from
   `github.nlr.gov`; authentication, network access and image provisioning
   must be verified inside the container. `gh` and appropriate access are
   needed only for GitHub operations. Report unavailable dependencies or access
   rather than treating an incomplete model as success.
4. The project pin, `trc` version, and contrib's adapted skill/reference
   revision must be compatible. Upstream `trc init` and `trc upgrade` also
   write project-local skills and instructions; they do not update the
   installed contrib overlay. Define one authoritative installed adaptation,
   avoid loading conflicting duplicate skill names, and test upgrades as a
   coordinated change.
5. After a confirmed brief and system graph, iterate on the model, narratives,
   and report. Run `uv run trc build`, surface errors and warnings, and share
   `build/viewer.html` or a reachable viewer through the team's supported
   artifact mechanism. A localhost URL inside Docker is not automatically
   reachable by a human; verify access or provide the generated file.

The upstream checkpoint skill can commit to the current branch, create PRs,
and merge after chat approval; its report skill offers `trc publish`, which
creates an internal TRACE repository and enables Pages. A team member must
instead respect the host team's branch ownership, approval and communication
rules. Never publish, push, merge, or alter unrelated work without the
appropriate explicit authorization. Preserve `CUSTOM_INSTRUCTIONS.md` unless
they conflict with those rules.

## Implementation and acceptance checks

1. Obtain redistribution approval, select a pinned TRACE release, and adapt
   the skills and references. Review upstream changes and regenerate/sync
   references whenever the pin changes.
2. Create the derived `trace` team, identity, prompt, nine skill entries, and
   `SH_TRACE_TEAM_0` variation without changing the default team.
   Extend `tests/test_unpack_sciencehands.py` to install into a temporary
   ScienceHands tree; assert the selected identity, prompt, all skills and
   references exist, the inherited default identities and capabilities are
   retained, existing default variations do not install the new identity,
   and restore/team switching preserves unowned files.
3. Use the existing SDK skill-loading and trigger checks
   (`scripts/check_skill_loading.py` and `scripts/check_skill_triggers.py`),
   and add focused tests using the actual loader for this identity: verify
   skill paths, descriptions, trigger behavior, explicit-only skills and no
   duplicate names. Verify the prompt includes the identity and the deployed
   team can discover and recruit it.
4. Add an offline integration test with a temporary, initialized TRACE project
   and the matching pinned package. Exercise status, templates, a small model,
   inventory and build; verify model/reference links and that a deliberately
   broken reference produces a nonzero build and a surfaced diagnostic. Use
   the upstream `examples/pv_module` as a reference fixture only if its
   redistribution terms permit it.
5. Add an opt-in live team smoke test, modeled on
   [the existing cosolver harness](../../tests/test_hpc_mnist_cosolver.py): recruit
   the identity, provide a small approved brief and evidence, check the
   confirmation/handoff, and independently inspect the generated model,
   narratives, report, and `trc build` result. Exercise the real Docker image
   and workspace mounts. The test must not publish, push, merge, or spend
   remote resources by default, and should retain useful diagnostics on
   failure.

Success means the selected team can recruit the specialist, it can read and
execute the compatible TRACE workflow in its real environment, its deliverables
are accessible to the team, and failures and scientific uncertainties are
visible. Adding the Markdown skills alone does not establish those outcomes.
