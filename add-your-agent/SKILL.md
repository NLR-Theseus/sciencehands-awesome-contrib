---
name: add-your-agent
description: Creates a new ScienceHands team derived from the default-team and adds a custom domain-specific cosolver identity from a given skill directory. Use when contributing or scaffolding a new science agent team in sciencehands-awesome-contrib.
compatibility: Requires Python 3 and PyYAML; team installation and runtime validation require a compatible ScienceHands checkout.
---

# Add your agent

Create a separate team overlay with a recruitable cosolver identity. The
included helper copies the selected default variation and supplied skill
directories; it does not install a team, start an agent, or create a commit.

1. The source skill folder is required. If the user has not supplied it, ask
   for its path. It can be a single skill with `SKILL.md`, or a directory
   containing skill directories as direct children.
2. Inspect the folder's skills, metadata, references, dependencies, runtime
   requirements, licensing and side effects. From that evidence, derive the
   team name, identity class, description, consultation scope, limitations
   and a Jinja identity prompt. Use the user's supplied preferences if any;
   otherwise choose reasonable names based on the skill names, avoiding
   existing destinations and variation IDs. The prompt must describe the
   specialist's responsibilities, when to read its skills, how to hand off
   or seek human approval, and its limits. Do not invent capabilities.
   The helper selects the highest numbered `SH_DEFAULT_TEAM_<n>` variation;
   inspect and record that effective base. Use `--base-variation` only if
   the user explicitly selects a different variation.
3. Before invoking the helper, present the user with **all** proposed
   arguments, the complete identity prompt, the effective base variation,
   selected skills, and destination paths. Identify any licensing or
   redistribution uncertainty and obtain permission to copy the files.
   Request one consolidated confirmation; wait for approval and incorporate
   any corrections before proceeding. Do not run `create_team.py` if the
   user declines. Apart from this confirmation, do not request additional
   design input when the supplied folder provides enough evidence. If the
   folder is invalid or an unresolved blocker prevents a safe scaffold,
   explain the blocker rather than guessing or silently skipping files.
4. Write the approved prompt to a temporary file and, from the contrib
   repository root, run the approved command. For example:

   ```bash
   python3 add-your-agent/scripts/create_team.py \
     --team trace --agent trace_agent \
     --skills-dir /path/to/skills --prompt-file /path/to/identity-prompt.j2 \
     --description "Builds TRACE models of degradation and failure." \
     --consult-on "Causal degradation and failure pathways" \
     --limitations "Does not independently validate physical truth."
   ```

   The helper refuses existing destination directories, invalid or duplicate
   skill names, and a conflicting generated variation. It copies complete
   skill directories and the default team, preserves the selected
   variation's overrides and its common skill/MCP entries, then writes a new
   `SH_<TEAM>_TEAM_0` variation. It never rewrites the default team. The
   generated identity has terminal and file editor tools; `skills_dir`
   replaces the base identity's skills. Review and adjust the generated
   configuration, prompt and skills for the actual role.
5. Verify skill metadata and loading with `scripts/check_skill_loading.py`,
   `scripts/check_skill_triggers.py`, and targeted SDK tests. No-trigger
   skills must be explicitly read; check how user-invoked upstream skills
   behave in the target SDK rather than assuming compatibility. Resolve
   duplicate triggers and add tests for the agent's real behavior.
6. Test `scripts/unpack.sh --team <team> --variation SH_<TEAM>_TEAM_0
   --sciencehands-root <package-root> --mode copy` on an isolated compatible
   checkout. Confirm inherited identities, custom prompt and all skills load,
   then verify discovery, recruitment, dependencies, communication, and
   end-to-end deliverables in the actual deployment environment. Do not
   modify a live checkout or perform external actions without authorization.

For the TRACE-specific implementation plan, source compatibility and
acceptance checks, see [references/trace-example.md](references/trace-example.md).