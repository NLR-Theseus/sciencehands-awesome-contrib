# Operating Runbook — AI-CFD-on-HPC via ScienceHands

How to bring the system up from a cold start and run a CFD simulation by describing it in a
GitHub issue. Read the **Golden rules** first, then follow **Step 0 → Step 5**.

---

## What this system does
Post a GitHub issue describing a CFD problem (`@sciencehands …`) → the ScienceHands daemon
spawns a `cfd_docker` agent → the agent uses **FoamAgent** to generate the OpenFOAM case →
stages it to **NERSC Perlmutter** and runs it **in parallel** → posts the results back to the issue.

```
 GitHub issue ──▶ DAEMON (host, polls repo) ──▶ CFD AGENT (Docker; brain = Sonnet 4.5 via litellm)
                                                   ├─▶ foam_agent MCP (:7860)  → generates the case (Bedrock + Qwen)
                                                   ├─▶ hpc MCP (SFAPI)       → stage + parallel run on Perlmutter
                                                   └─▶ github MCP              → posts the result back
```

## The four moving parts
| Part | What | Where |
|---|---|---|
| **litellm** | LLM proxy for the CFD agent → AWS Bedrock (Sonnet 4.5) | host `:4000` |
| **FoamAgent MCP** | generates OpenFOAM cases (own Bedrock brain + Qwen RAG) | container `foamagent`, host `:7860` |
| **daemon** | polls GitHub, spawns the `cfd_docker` agent session | host process (`run_app.sh` → `app.py`) |
| **CFD agent** | Sonnet 4.5, orchestrates foam_agent + hpc + github | spawned per trigger, Docker `agent-server-*` |

## Golden rules
- **AWS creds expire every few hours.** Both **litellm** and **FoamAgent** talk to Bedrock, so both need live creds. If either has been running a while, **restart it with fresh creds** (each captures creds at startup and won't pick up new ones).
- **Stop things with `Ctrl+C`, never `Ctrl+Z`** (Ctrl+Z only *suspends* → stale processes pile up).
- Repo owner = `rabipathak9` (you post issues here); bot / `GH_TOKEN` owner = `rabi-pathak` (the daemon logs in as this).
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
cd /work/science_hands_rabi_branch && source .venv/bin/activate
litellm --config litellm/config.yaml --port 4000
```
Verify (another terminal) — want `Pong!`:
```
curl -s http://localhost:4000/v1/chat/completions -H "Authorization: Bearer sk-1234" \
  -H "Content-Type: application/json" \
  -d '{"model":"us.anthropic.claude-sonnet-4-5-20250929-v1:0","messages":[{"role":"user","content":"Reply with exactly: Pong!"}],"max_tokens":16}'
```

## Step 3 — FoamAgent MCP (Terminal B) — routed THROUGH litellm (canonical since 2026-08-29)
FoamAgent's LLM goes through the litellm proxy (Step 2), NOT Bedrock-direct. Consequence: **FoamAgent
needs NO AWS creds and never needs a cred-expiry restart** — only litellm holds (and refreshes) the creds.
Requires litellm to be up first. If restarting: `docker rm -f foamagent` first. Then:
```
docker run -d --name foamagent -p 7860:7860 -e FOAMAGENT_SKIP_UPDATE=1 \
  -e FOAMAGENT_MODEL_PROVIDER=openai \
  -e FOAMAGENT_MODEL_VERSION=us.anthropic.claude-sonnet-4-5-20250929-v1:0 \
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
```
cd /work/science_hands_rabi_branch && source .venv/bin/activate
export PYTHONPATH=/work/science_hands_rabi_branch:$PYTHONPATH
export GH_TOKEN=<your rabi-pathak PAT>
bash scripts/run_app.sh --repo rabipathak9/sciencehands-cfd-demo --agent-role cosolver --agent-role-profile cfd_docker --clear-sessions
```
Wait for `Self login: rabi-pathak` → `polling…` (no traceback).

## Step 5 — run a simulation
Open a GitHub issue on `rabipathak9/sciencehands-cfd-demo` (as `rabipathak9`) with `@sciencehands`
and the problem in plain English, e.g.:
> `@sciencehands` Set up and run 2D incompressible laminar lid-driven cavity flow on Perlmutter, in parallel, and report the results.

Watch it:
```
tail -f /home/rabi/.sciencehands_runs/sh_cosolver_rabipathak9__sciencehands-cfd-demo_0/runner.log   # agent reasoning
docker logs -f foamagent                                                                            # generation calls
```
The bot (`rabi-pathak`) posts the results comment when done.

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
| `Trying to use the dummy Pstream library` in `log.<solver>` | the `LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system` line is missing → it's baked into the cfd_worker prompt; check the generated job script |
| SFAPI 401 / auth errors | the NERSC Superfacility key expired (~2 days) → regenerate at iris.nersc.gov, replace `.superfacility/perlmutter_key/` |
| stray/duplicate daemons or `agent-server` containers | Ctrl+Z pile-up → kill by PID + `docker rm -f` + `tmux kill-server` (Step 0/4) |

## Prerequisites (assumed already set up on this machine)
- `secrets.env` with `GH_TOKEN`/`GITHUB_TOKEN`, `NERSC_ACCOUNT=m4756`, `SFAPI_KEY_PATH`, etc. (gitignored)
- `.superfacility/perlmutter_key/` with a valid SFAPI key (regenerate every ~2 days)
- `foamagent:local` Docker image (or `leoyue123/foamagent:latest` to bootstrap it)
- `litellm/config.yaml` with the Bedrock models + master key `sk-1234`
- `cfd_docker` profile + `cfd_worker` prompt (in the repo)
- On NERSC m4756: the OpenFOAM-10 install + the user-space cray-mpich Pstream at `$FOAM_USER_LIBBIN/mpi-system` and `~/.OpenFOAM/10/prefs.sh` (see `docs/hpc_cfd_integration_findings.md` §4.1)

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
