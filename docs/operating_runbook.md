# Operating Runbook — AI-CFD-on-HPC via ScienceHands

How to bring the system up from a cold start and run a CFD simulation by describing it in a
GitHub issue. Read the **Golden rules** first, then follow **Step 0 → Step 5**.

---

## What this system does
Post a GitHub issue describing a CFD problem (`@sciencehands …`) → the ScienceHands daemon runs
the coadvisor, which hands the task to the CFD team's lead (`cfd_scientist_agent`) → the lead's
workers use **FoamAgent** to generate the OpenFOAM case, stage it to **NERSC Perlmutter** and run it
**in parallel** → the results are posted back to the issue.

```
 GitHub issue ──▶ DAEMON (host, polls repo) ──▶ COADVISOR ──▶ CFD LEAD + its workers (Docker; Sonnet 5.5 via litellm)
                                                                ├─▶ foam_agent MCP (:7860) → generates the case
                                                                ├─▶ hpc MCP (SFAPI)        → stage + parallel run on Perlmutter
                                                                └─▶ GitHub (as the App)    → posts the result back
```

## The four moving parts
| Part | What | Where |
|---|---|---|
| **litellm** | LLM proxy for the CFD agent → AWS Bedrock (Sonnet 5.5) | host `:4000` |
| **FoamAgent MCP** | generates OpenFOAM cases (own Bedrock brain + Qwen RAG) | container `foamagent`, host `:7860` |
| **daemon** | polls GitHub, runs the coadvisor, which starts the CFD team's agents | host process (`sciencehands start`) |
| **CFD agents** | Sonnet 5.5: the lead (`cfd_scientist_agent`) and its workers, using foam_agent + hpc + GitHub | Docker `agent-server-*` |

## Golden rules
- **AWS creds expire every few hours.** Both **litellm** and **FoamAgent** talk to Bedrock, so both need live creds. If either has been running a while, **restart it with fresh creds** (each captures creds at startup and won't pick up new ones).
- **Stop things with `Ctrl+C`, never `Ctrl+Z`** (Ctrl+Z only *suspends* → stale processes pile up).
- You post issues as yourself; the daemon and the agents act on GitHub as a **GitHub App** and post as `<app>[bot]`.
  Since engine v1.9 the App is required: a personal access token (a bot account's PAT) is not supported.
- On native Linux Docker (not Docker Desktop), the agents on v1.9.0-alpha cannot read the App's token: the host
  writes it owner-only, and the agent containers run as another user. Use an engine version with native-Linux
  Docker support (see its release notes), or Docker Desktop. Without that support, the SFAPI key folder must also
  stay readable by the container user (folder 755, files 644): an owner-only key works on the host but fails
  inside the agents.
- Only one daemon should run at a time (a second one double-polls).

---

## Step 0 — see what's already running
```
echo "== litellm :4000 =="; ss -ltnp 2>/dev/null | grep :4000 || echo "  DOWN"
echo "== foamagent :7860 =="; docker ps --filter name=foamagent --format "{{.Names}} {{.Status}}"; ss -ltnp 2>/dev/null | grep :7860 || echo "  7860 DOWN"
echo "== daemon =="; pgrep -af "app/app.py|run_app.sh" || echo "  DOWN"
echo "== stray sessions =="; docker ps -a --filter name=agent-server --format "{{.Names}} {{.Status}}"; tmux ls 2>&1
```
Decide per part below: **DOWN** → start it; **UP but creds may be stale** (been running hours) → stop + restart it.

## Step 1 — fresh AWS credentials (any terminal)
Paste your 3-line block (or `aws sso login`), then verify:
```
export AWS_ACCESS_KEY_ID=...
export AWS_SECRET_ACCESS_KEY=...
export AWS_SESSION_TOKEN=...
aws sts get-caller-identity        # want Account/Arn, no "expired"
```

## Step 2 — litellm (Terminal A)
If already up: `ss -ltnp | grep :4000` → `kill -9 <pid>` (it holds old creds). Then:
```
cd /path/to/your/sciencehands && source .venv/bin/activate
litellm --config litellm/config.yaml --port 4000
```
Verify (another terminal) — want `Pong!`:
```
curl -s http://localhost:4000/v1/chat/completions -H "Authorization: Bearer sk-1234" \
  -H "Content-Type: application/json" \
  -d '{"model":"us.anthropic.claude-sonnet-5-5","messages":[{"role":"user","content":"Reply with exactly: Pong!"}],"max_tokens":16}'
```

## Step 3 — FoamAgent MCP (Terminal B) — routed THROUGH litellm (canonical since 2026-08-29)
FoamAgent's LLM goes through the litellm proxy (Step 2), NOT Bedrock-direct. Consequence: **FoamAgent
needs NO AWS creds and never needs a cred-expiry restart** — only litellm holds (and refreshes) the creds.
Requires litellm to be up first. If restarting: `docker rm -f foamagent` first. Then:
```
docker run -d --name foamagent -p 7860:7860 -e FOAMAGENT_SKIP_UPDATE=1 \
  -e FOAMAGENT_MODEL_PROVIDER=openai \
  -e FOAMAGENT_MODEL_VERSION=us.anthropic.claude-sonnet-5-5 \
  -e OPENAI_API_KEY=sk-1234 \
  -e OPENAI_BASE_URL=http://172.17.0.1:4000 \
  -e OPENAI_API_BASE=http://172.17.0.1:4000 \
  foamagent:local \
  sh -c "cd /home/openfoam/Foam-Agent && python -m src.mcp.fastmcp_server --transport http --host 0.0.0.0 --port 7860"
docker logs foamagent | tail -15    # want "Uvicorn running on http://0.0.0.0:7860"
ss -ltnp 2>/dev/null | grep 7860 || echo "7860 not up yet"
# end-to-end LLM check (container -> litellm -> Bedrock -> Sonnet), should print Pong!:
docker exec foamagent sh -c '/opt/conda/envs/FoamAgent/bin/python -c "
import os
from langchain.chat_models import init_chat_model
print(init_chat_model(os.environ[\"FOAMAGENT_MODEL_VERSION\"], model_provider=\"openai\", temperature=0).invoke(\"reply with exactly: Pong!\").content)"'
```
Notes:
- `provider=openai` = Foam-Agent's OpenAI-compatible path (langchain `init_chat_model`), pointed at litellm
  via `OPENAI_BASE_URL`; `sk-1234` is the litellm master key; the model name is litellm's registered
  Sonnet-on-Bedrock entry. `172.17.0.1` = the docker bridge to the host's :4000.
- Use **`foamagent:local`** (a snapshot with Foam-Agent already cloned + conda built → fast start). If it's
  gone, run `leoyue123/foamagent:latest` instead (~5-min first boot: it clones + builds), then
  `docker commit foamagent foamagent:local` to make future starts fast.
- The `sh -c` (not `bash -c`) matters: the image entrypoint force-runs an interactive shell if arg 1 is `bash`.
- (Legacy bedrock-direct mode: `FOAMAGENT_MODEL_PROVIDER=bedrock` + the `AWS_*` env passthrough — only if
  litellm is unavailable; it re-introduces the cred-expiry restart problem.)

## Step 4 — the daemon (Terminal C)
If one is already running: kill its PIDs (`pgrep -af "app/app.py|run_app.sh"` → `kill -9 …`), then clear stray sessions: `docker ps -aq --filter name=agent-server | xargs -r docker rm -f` and `tmux kill-server`. Then:
The daemon signs in as the GitHub App from the prerequisites (its settings are in `~/.config/sciencehands/.env`;
nothing to export).
```
cd /path/to/your/sciencehands && source .venv/bin/activate
export PYTHONPATH=/path/to/your/sciencehands:$PYTHONPATH
sciencehands doctor --repo <owner>/<run repo>    # pre-flight: App, image, LLM, MCP servers, HPC key (changes no
                                                 # settings; sends one small LLM test request, pulls the image if missing)
sciencehands start --repo <owner>/<run repo> --agent-role coadvisor --clear-sessions
```
`--clear-sessions` fits this cold start (the clean-up above removed the old containers). To continue earlier sessions
instead, leave it out and use `sciencehands resume --repo <owner>/<run repo>`.
Wait for `Self login: <app>[bot]` → `polling…` (no traceback).

## Step 5 — run a simulation
Open a GitHub issue on `<owner>/<run repo>` (as `<you>`) with `@sciencehands`
and the problem in plain English, e.g.:
> `@sciencehands` Set up and run 2D incompressible laminar lid-driven cavity flow on Perlmutter, in parallel, and report the results.

Watch it:
```
tail -f ~/.sciencehands_runs/sh_coadvisor_<owner>__<run repo>_0/runner.log        # the coadvisor
tail -f ~/.sciencehands_runs/sh_cosolver_<owner>__<run repo>__issue<N>/runner.log  # the CFD lead on its issue <N>
docker logs -f foamagent                                                                            # generation calls
```
The App (`<app>[bot]`) posts the results comment when done.

## Shutdown
```
# Ctrl+C the litellm terminal and the daemon terminal (NOT Ctrl+Z)
docker rm -f foamagent
docker ps -aq --filter name=agent-server | xargs -r docker rm -f
tmux kill-server 2>/dev/null
```

---

## Troubleshooting
| Symptom | Cause → Fix |
|---|---|
| Agent "does nothing" / crashes fast; litellm log shows `security token expired` / 500 | AWS creds expired → refresh creds, **restart litellm** (Step 2) and **FoamAgent** (Step 3) |
| FoamAgent tool call fails / no case generated | FoamAgent creds expired or container down → `docker logs foamagent`; `docker rm -f foamagent` + restart (Step 3) |
| daemon logs `tmux gone — marking CRASHED` with no reason | read `runner.log` in the session dir (`~/.sciencehands_runs/…/runner.log`) — it captures the real traceback |
| `slurm_status` returns UNKNOWN | `sacct` accounting lag → the agent falls back to `scontrol show job <id>` (already in the prompt) |
| `Trying to use the dummy Pstream library` (or `libmpi.so.40` not found) in `log.<solver>` | the build's MPI library was not picked up → the job script must carry the site's `env_lines` (`docs/HPC_SITES.md`; its `env_lines_note` names the other causes). On Perlmutter `echo $FOAM_MPI` must print `mpi-system`; if not, a personal `~/.OpenFOAM/10/prefs.sh` is being read (Prerequisites) |
| `start` / `init` / `doctor` stop with a GitHub App error | no App settings (engine v1.9 has no token sign-in) → set up the App (Prerequisites) |
| `start` refuses ("SCIENCEHANDS_APP_SLUG is not set"), or the daemon answers its own comments | the App slug is missing or wrong → set it to the last part of the App's URL (`…/apps/<slug>`); `sciencehands init` asks for it |
| SFAPI 401 / auth errors | the NERSC Superfacility key expired (~2 days) → regenerate at iris.nersc.gov, replace `.superfacility/perlmutter_key/` |
| stray/duplicate daemons or `agent-server` containers | Ctrl+Z pile-up → kill by PID + `docker rm -f` + `tmux kill-server` (Step 0/4) |

## Prerequisites (assumed already set up on this machine)
- A GitHub App installed on the run repo (Only select repositories), with its settings in
  `~/.config/sciencehands/.env`: `SCIENCEHANDS_GH_APP_CLIENT_ID`, `SCIENCEHANDS_GH_APP_PRIVATE_KEY_PATH` (the `.pem`,
  outside the repo, mode 600) and `SCIENCEHANDS_APP_SLUG`. Join your team's App
  (`sciencehands github-app join <team-app.env> --key <your key>.pem`, with the settings and a key of your own from
  whoever set it up) or create one (`sciencehands github-app create`, add `--org <org>` for an organization); then
  `sciencehands init --repo <owner>/<run repo>`. Team management (the coadvisor's roster) also needs the Team Renderer
  App. Details: the engine's `docs/sciencehands/github-app.md`.
- `secrets.env` with `NERSC_ACCOUNT=<your NERSC project>`, `SFAPI_KEY_PATH`, etc. (gitignored; `init` writes it and
  removes `GH_TOKEN`/`GITHUB_TOKEN`). The App key never goes in it: every agent container can read it.
- `.superfacility/perlmutter_key/` with a valid SFAPI key (regenerate every ~2 days)
- `foamagent:local` Docker image (or `leoyue123/foamagent:latest` to bootstrap it)
- `litellm/config.yaml` with the Bedrock models + master key `sk-1234`. The CFD team config
  (`agent_teams/cfd/configs/cfd.yaml`) asks for `us.anthropic.claude-sonnet-5-5` (agents) and
  `us.anthropic.claude-haiku-5-5` (condenser), and FoamAgent (Step 3) for `us.anthropic.claude-sonnet-5-5`: each must
  be a `model_name` in it (the engine's example config has neither). Our working entries for these 5.x models also set
  `drop_params: true` and `additional_drop_params: ["temperature", "top_p"]`; if a call fails on those parameters,
  add the same. The engine's own coadvisor config (`sciencehands/agents/config/coadvisor/default.yaml`) names
  `litellm_proxy/gpt-5.4` and `gpt-5-mini` upstream: register those too, or point its model lines at the names above.
- The CFD team installed: always set `SCIENCEHANDS_TEAM=SH_CFD_TEAM_0_BA` (in your settings,
  `~/.config/sciencehands/.env`, or the shell). `sciencehands init` and the daemon install the configured team; left
  unset, `init` installs the default `SH_DEFAULT_TEAM_0` over ours. Both skip a team that is already installed, and
  the agents read the installed copies, not this repo: after pulling an update of this repo, reinstall by hand with
  `scripts/unpack.sh --team cfd --variation SH_CFD_TEAM_0_BA --sciencehands-root <your ScienceHands checkout>/sciencehands
  --mode copy`.
- An engine that resolves `{mcp_root}` (the current `NLR-Theseus/sciencehands`): the team's configs launch the HPC
  server as `{mcp_root}/third_party/hpc/mcp_server.py`, from the `thes_mcp/` the team install fills. Older engines,
  v1.9.0-alpha included, leave the placeholder as it is, and the HPC server does not start; with those, use this
  repo at commit `698e269`, which launches the copy baked into the agent image.
- On Perlmutter: the shared OpenFOAM-10 build at `/global/cfs/cdirs/m4789/theseus_application/OpenFOAM-10`
  (readable by members of project m4789; its `etc/prefs.sh` selects the Cray-MPICH Pstream; job scripts and
  troubleshooting in the `README.txt` beside it). A personal `~/.OpenFOAM/10/prefs.sh` replaces the build's (OpenFOAM
  reads only the first `prefs.sh` it finds, the user's first), and runs then fail with `libmpi.so.40` or the dummy
  Pstream: rename or remove the personal file (deleting only its `WM_MPLIB` line is not enough; checked 2026-11-18). Another site: its own build, in its `docs/HPC_SITES.md` row.

## Issue-prompt template: the AUTONOMY CONTRACT block (paste into every task issue)
To prevent permission-seeking pauses (observed: 11 human interventions on one task, ~80% zero-information),
include a standing authorization in the issue body:

> **Autonomy contract:** You are authorized to proceed through the FULL pipeline (plan → implement →
> validate → run → analyst → judge) without asking for confirmation, within ~$BUDGET / N hours. Resolve
> forks by cheap experiments (never ask when a <10-min probe can decide). Milestone reports are FYI —
> post and proceed immediately. Escalate ONLY for: a blocker no experiment can resolve, the budget
> ceiling, or a scope change. Honesty rules are unchanged: never report an untested conclusion.

## Routing + steering guidance for ML/optimization tasks (added after the first ml_scientist shakedown)
- **In every task issue**, extend the autonomy-contract block with: *"Route any modelling/optimization
  through your `ml_scientist` / `optimizer` specialist (spawned via your in-session delegate tool) — inline
  modelling in the cosolver session is not an accepted deliverable."*
- **Steer the right layer:** instructions for the *cosolver* must be posted on the **cosolver's own working
  issue** (the one it introduced itself on), not the intake issue — comments on the intake issue reach the
  *coadvisor*, which interprets names against its Identity-Class roster. `ml_scientist`/`optimizer` are
  **delegate agent_types inside the cosolver's session**, not Identity Classes — name the mechanism
  explicitly ("use your in-session delegate tool") when steering.
