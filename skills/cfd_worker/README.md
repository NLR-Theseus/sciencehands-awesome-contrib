# cfd_worker skills

The skill pack of the **cfd_worker**, the CFD team's execution sub-agent. The lead (`cfd_scientist_agent`) gives it
one bounded task at a time (skill `work-breakdown`); it builds, runs and checks OpenFOAM cases on the active HPC
site and returns a text report, with its results written into the study record.

This file restates none of the worker's rules, so it cannot drift from them. They live in:
- its system prompt, `agent_teams/cfd/prompts/cfd_worker_system_prompt.aa.j2`: role, lanes, hard rules, how it
  returns work;
- skill `cfd-worker-workflow`: the task router (each family's steps, the skill that owns each step, the gate that
  closes it) and the checklist before done;
- skill `cfd-study-record` and `docs/shared-source-of-truth/STUDY_RECORD_SPEC.md`: the study record;
- skill `cfd-hpc-site`: the active site.

The installed pack also holds every `_common` skill except the `hpc-*` ones (the team config adds `hpc-health`),
and `gate.sh`, the CFD gate (`scripts/unpack_sciencehands.py`). Each skill's description says when to use it, and
the skill listing in the agent's prompt is the index, so no table of skills is kept here.
