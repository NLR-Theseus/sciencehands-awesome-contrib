# Operating Runbook — AI-CFD-on-HPC via ScienceHands

How to bring the system up from a cold start and run a CFD simulation by describing it in a
GitHub issue. Read the **Golden rules** first, then follow **Step 0 → Step 5**. First time on this machine: do the
**Prerequisites** (near the end) before Step 0.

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
| **litellm** | LLM proxy for the CFD agents and FoamAgent → AWS Bedrock (Sonnet 5.5) | host `:4000` |
| **FoamAgent MCP** | generates OpenFOAM cases (LLM through litellm + Qwen RAG) | container `foamagent`, host `:7860` |
| **daemon** | polls GitHub, runs the coadvisor, which starts the CFD team's agents | host process (`sciencehands start`) |
| **CFD agents** | Sonnet 5.5: the lead (`cfd_scientist_agent`) and its workers, using foam_agent + hpc + GitHub | Docker `agent-server-*` |

## Golden rules
- **AWS creds expire every few hours, and only litellm holds them.** The agents and FoamAgent reach the model through litellm (Steps 2 and 3). When the creds have expired, refresh them and **restart litellm** (it captures them at startup and won't pick up new ones). FoamAgent and the daemon hold no creds and need no restart; FoamAgent holds creds of its own only in the legacy Bedrock-direct mode (Step 3, last note).
- **Stop things with `Ctrl+C`, never `Ctrl+Z`** (Ctrl+Z only *suspends* → stale processes pile up).
- You post issues as yourself; the daemon and the agents act on GitHub as a **GitHub App** and post as `<app>[bot]`.
  Since engine v1.9, the current `NLR-Theseus/sciencehands` included, the App is required: a personal access token
  (a bot account's PAT) is not supported.
- On native Linux Docker (not Docker Desktop), an engine without native-Linux support (v1.9.0-alpha, for example)
  leaves the agents unable to read the App's token: the host writes it owner-only, and the agent containers run as
  another user. Use an engine version with that support (see its release notes), or Docker Desktop (this team has
  not been run there yet). Without it, the SFAPI key folder must also stay readable by the container user (folder
  755, files 644): an owner-only key works on the host but fails inside the agents.
- Only one daemon should run at a time (a second one double-polls).

---

## Step 0 — see what's already running
```
echo "== litellm :4000 =="; ss -ltnp 2>/dev/null | grep :4000 || echo "  DOWN"
echo "== foamagent :7860 =="; docker ps --filter name=foamagent --format "{{.Names}} {{.Status}}"; ss -ltnp 2>/dev/null | grep :7860 || echo "  7860 DOWN"
echo "== daemon =="; pgrep -af "app/app.py|run_app.sh" || echo "  DOWN"
echo "== stray sessions =="; docker ps -a --filter name=agent-server --format "{{.Names}} {{.Status}}"; tmux ls 2>&1
```
Decide per part below: **DOWN** → start it; **litellm UP but its creds may be stale** (been running hours) → stop + restart it.

## Step 1 — fresh AWS credentials (Terminal A)
Paste your 3-line block (or `aws sso login`) in the terminal that will start litellm (Step 2): the exports reach
only that shell. Then verify:
```
export AWS_ACCESS_KEY_ID=...
export AWS_SECRET_ACCESS_KEY=...
export AWS_SESSION_TOKEN=...
aws sts get-caller-identity        # want Account/Arn, no "expired"
```

## Step 2 — litellm (Terminal A)
If already up: `ss -ltnp | grep :4000` → `kill -9 <pid>` (it holds old creds). The proxy is a tool of its own,
installed once as the engine's `docs/installation.md` says (*Start the LiteLLM proxy*). Start it in a terminal where
the engine's environment is NOT active: that environment has a `litellm` command too, without the proxy's packages,
and it stops with `No module named 'apscheduler'`.
```
cd /path/to/your/sciencehands
litellm --config litellm/config.yaml --port 4000 --host 172.17.0.1
```
`--host 172.17.0.1` is for native Linux Docker: the agents' containers reach the host at that address (Docker's
default bridge; `ip -4 addr show docker0` shows yours), and the proxy is not open to the network. On Docker Desktop
leave it out, as in the engine's guide, and use `localhost` below.
Verify from Terminal B — want `Pong!`. First put your proxy's master key (`general_settings.master_key` in your
`litellm/config.yaml`) in a shell variable there; Step 3 runs in the same terminal and uses it too:
```
export LITELLM_MASTER_KEY='<your master key>'
curl -s http://172.17.0.1:4000/v1/chat/completions -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"us.anthropic.claude-sonnet-5-5","messages":[{"role":"user","content":"Reply with exactly: Pong!"}],"max_tokens":16}'
```

## Step 3 — FoamAgent MCP (Terminal B) — routed THROUGH litellm (canonical since 2026-08-29)
FoamAgent's LLM goes through the litellm proxy (Step 2), NOT Bedrock-direct. Consequence: **FoamAgent
needs NO AWS creds and never needs a cred-expiry restart** — only litellm holds the creds (Golden rules).
Requires litellm to be up first. FoamAgent gets a model name of its own in `litellm/config.yaml`, so you can change its
model or settings without touching the agents' (add it before Step 2, or restart litellm after):
```yaml
  - model_name: foamagent-llm
    litellm_params:
      model: bedrock/us.anthropic.claude-sonnet-5-5
      aws_region_name: us-west-2
      drop_params: true
      max_tokens: 32000
      additional_drop_params: ["temperature", "top_p", "tool_choice", "parallel_tool_calls"]
      stop: ["</content>"]
```
`max_tokens` leaves room for long files: without it litellm cut each answer at 4,096 tokens (Sonnet 5.5 and Haiku 5.5
on Bedrock). Raise it if a mesh file or a repair still comes out cut short; lower it if your model allows less. The last
two lines are for this model; another model can go there with settings of its own (**Choosing FoamAgent's model**,
below). If restarting: `docker rm -f foamagent` first. Then:
```
docker run -d --name foamagent -p 172.17.0.1:7860:7860 -e FOAMAGENT_SKIP_UPDATE=1 \
  -e FOAMAGENT_MODEL_PROVIDER=openai \
  -e FOAMAGENT_MODEL_VERSION=foamagent-llm \
  -e OPENAI_API_KEY="${LITELLM_MASTER_KEY:?set it first (Step 2)}" \
  -e OPENAI_BASE_URL=http://172.17.0.1:4000 \
  -e OPENAI_API_BASE=http://172.17.0.1:4000 \
  foamagent:local \
  sh -c "cd /home/openfoam/Foam-Agent && python -m src.mcp.fastmcp_server --transport http --host 0.0.0.0 --port 7860"
docker logs foamagent | tail -15    # want "Uvicorn running on http://0.0.0.0:7860"
ss -ltnp 2>/dev/null | grep 7860 || echo "7860 not up yet"
# end-to-end LLM check (container -> litellm -> the model), should print "structured output OK" and some commands:
docker exec -i foamagent /opt/conda/envs/FoamAgent/bin/python - <<'EOF'
import os
from pydantic import BaseModel
from langchain.chat_models import init_chat_model
class Commands(BaseModel):
    commands: list[str]
llm = init_chat_model(os.environ["FOAMAGENT_MODEL_VERSION"], model_provider="openai", temperature=0)
r = llm.with_structured_output(Commands).invoke(
    "Return only the list of OpenFOAM commands that run a lid-driven cavity case with icoFoam, no extra text.")
print("structured output OK:" if r else "NO structured output, the model answered in plain text:", r)
EOF
```
**Choosing FoamAgent's model.** FoamAgent can use any model your proxy serves, as long as it can return structured
output. FoamAgent asks for that by forcing a tool call, and some models or routes do not accept it: hence the check
above (a plain "Pong!" passes even when FoamAgent cannot plan a case). If it fails, the error usually says why. What
we have seen so far, on one small case:
- `tool_choice … not supported for this model` (Sonnet 5.5 on Bedrock): drop `tool_choice` and `parallel_tool_calls`
  together, as in the entry above; dropping only the first gives another error. This model also tends to end a file
  with a stray `</content>` line, which OpenFOAM cannot read; the `stop` line prevents that.
- `Missing required parameter: 'tool_choice.name'` (a Codex model through LiteLLM 1.81): dropping it was not enough, as
  the model then answered one step in plain text. A small LiteLLM hook (`async_pre_call_hook`) that sends `"required"`
  in place of the forced tool's name worked.
- Haiku 5.5 and Sonnet 4.5 on Bedrock took the forced call without `tool_choice` settings.

For another model, start without dropping `tool_choice` and `parallel_tool_calls`; if the check fails, try these two
workarounds. If neither helps, use one of the models above for FoamAgent only; the agents can stay on yours. The check
covers the calls, not the files: any model can still write a wrong entry. The team's own checks are there to catch that,
such as the mesh check, a dry run and the checks on the finished run.

Notes:
- `provider=openai` = Foam-Agent's OpenAI-compatible path (langchain `init_chat_model`), pointed at litellm
  via `OPENAI_BASE_URL`; `LITELLM_MASTER_KEY` is your proxy's master key (Step 2; the `:?` stops the command when the
  variable is empty in this terminal); the model name is FoamAgent's own entry in litellm, above. `172.17.0.1` =
  the docker bridge to the host's :4000 on native Linux Docker. On Docker Desktop that address is
  `host.docker.internal`: change it here and in the team config's FoamAgent URL (`foam_agent_http` in
  `agent_teams/cfd/configs/cfd.yaml`; the architect's reachability check in skill `cfd-site-recon` names the same
  address), then reinstall the team (Prerequisites). This team has not been run on Docker Desktop.
- `-p 172.17.0.1:7860:7860` publishes FoamAgent on the docker bridge only, like the proxy in Step 2: the agents'
  containers reach it at `http://172.17.0.1:7860/mcp`, other machines do not (its MCP asks for no key). On Docker
  Desktop that address is not on the host: leave it out (`-p 7860:7860`), as for the proxy.
- Use **`foamagent:local`** (a snapshot with Foam-Agent already cloned + conda built → fast start). If it's
  gone, run `leoyue123/foamagent:latest` instead (~5-min first boot: it clones + builds), then
  `docker commit foamagent foamagent:local` to make future starts fast.
- The `sh -c` (not `bash -c`) matters: the image entrypoint force-runs an interactive shell if arg 1 is `bash`.
- (Legacy bedrock-direct mode: `FOAMAGENT_MODEL_PROVIDER=bedrock`, a Bedrock model ID as `FOAMAGENT_MODEL_VERSION`
  (`foamagent-llm` exists only in litellm) + the `AWS_*` env passthrough — only if litellm is unavailable; it
  re-introduces the cred-expiry restart problem.)

## Step 4 — the daemon (Terminal C)
If one is already running: kill its PIDs (`pgrep -af "app/app.py|run_app.sh"` → `kill -9 …`), then clear stray sessions: `docker ps -aq --filter name=agent-server | xargs -r docker rm -f` and
`tmux ls -F '#S' 2>/dev/null | grep '^sh_' | xargs -r -n1 tmux kill-session -t` (ScienceHands' sessions are named `sh_…`;
`tmux kill-server` would also end every other tmux session you have).
The daemon signs in as the GitHub App from the prerequisites (its settings are in `~/.config/sciencehands/.env`;
nothing to export). Then:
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
> `@sciencehands` Set up and run 2D incompressible laminar lid-driven cavity flow on Perlmutter, in parallel, with the
> OpenFOAM-10 build at `<path to your project's build>`, and report the results.

The lead replies on the issue it works on (yours, or a tracking issue the coadvisor opens and links in its reply). It
may ask there whether to proceed, or start right away when the task already says what it needs; answer or steer it
there. What to put in the task, and how your comments are picked up: **Writing the task issue**, below.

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
tmux ls -F '#S' 2>/dev/null | grep '^sh_' | xargs -r -n1 tmux kill-session -t   # ScienceHands' sessions only
```

---

## Troubleshooting
| Symptom | Cause → Fix |
|---|---|
| Agent "does nothing" / crashes fast; litellm log shows `security token expired` / 500 | AWS creds expired → refresh creds and **restart litellm** (Step 2); FoamAgent goes through it and needs no restart |
| FoamAgent tool call fails / no case generated | the container is down, or its LLM call through litellm failed (expired creds at the proxy, a wrong master key, a model name the proxy does not serve, a model that does not accept the forced tool call: Step 3, **Choosing FoamAgent's model**) → `docker logs foamagent` shows which; fix the proxy side, or `docker rm -f foamagent` + restart (Step 3) |
| daemon logs `tmux gone — marking CRASHED` with no reason | read `runner.log` in the session dir (`~/.sciencehands_runs/…/runner.log`) — it captures the real traceback |
| `slurm_status` returns UNKNOWN | `sacct` accounting lag → the agent falls back to `scontrol show job <id>` (already in the prompt) |
| `Trying to use the dummy Pstream library` (or `libmpi.so.40` not found) in `log.<solver>` | the build's MPI library was not picked up → the job script must carry the site's `env_lines` (`docs/shared-source-of-truth/HPC_SITES.md`; its `env_lines_note` names the other causes). On Perlmutter `echo $FOAM_MPI` must print `mpi-system`; if not, a personal `~/.OpenFOAM/10/prefs.sh` is being read (Prerequisites) |
| `start` / `init` / `doctor` stop with a GitHub App error | no App settings (engines since v1.9 have no token sign-in) → set up the App (Prerequisites) |
| `start` refuses ("SCIENCEHANDS_APP_SLUG is not set"), or the daemon answers its own comments | the App slug is missing or wrong → set it to the last part of the App's URL (`…/apps/<slug>`); `sciencehands init` asks for it |
| SFAPI 401 / auth errors | the NERSC Superfacility key expired (~2 days) → regenerate at iris.nersc.gov, replace `.superfacility/perlmutter_key/` |
| stray/duplicate daemons or `agent-server` containers | Ctrl+Z pile-up → kill by PID + `docker rm -f` + end the `sh_…` tmux sessions (Step 0/4) |

## Prerequisites (assumed already set up on this machine)
- A GitHub App installed on the run repo (Only select repositories), with its settings in
  `~/.config/sciencehands/.env`: `SCIENCEHANDS_GH_APP_CLIENT_ID`, `SCIENCEHANDS_GH_APP_PRIVATE_KEY_PATH` (the `.pem`,
  outside the repo, mode 600) and `SCIENCEHANDS_APP_SLUG`. Join your team's App
  (`sciencehands github-app join <team-app.env> --key <your key>.pem`, with the settings and a key of your own from
  whoever set it up) or create one (`sciencehands github-app create`, add `--org <org>` for an organization); then
  `sciencehands init --repo <owner>/<run repo>`. Team management (the coadvisor's roster) also needs the Team Renderer
  App. Details: the engine's `docs/sciencehands/github-app.md`.
- `secrets.env` with `NERSC_ACCOUNT=<your NERSC project>`, `SFAPI_KEY_PATH`, etc. (gitignored; `init` writes it and
  removes `GH_TOKEN`/`GITHUB_TOKEN`). The App key never goes in it: every agent container can read it. `init` also
  asks for the Slurm defaults (partition, constraint, QoS), after `y` at "Configure an SFAPI credentials directory for
  HPC?" (on a first set-up Enter there means no). Give the ones your site needs and clear the others with `-`: on a
  first set-up Enter accepts `init`'s suggestions, partition `debug` and constraint `gpu`, which do not fit CPU runs.
  Example, OpenFOAM on Perlmutter (what we ran with): `-` for the partition (its queue names are QoS values), `cpu`
  for the constraint, `shared` for the QoS (billed by the part of a node used; at most half a node, 64 ranks). The
  QoS is only a default: a queue the task names for a kind of job comes first (premium only that way), else the
  agents take each job's from the site's row in `docs/shared-source-of-truth/HPC_SITES.md` (`debug` for a dry run, `shared` up to half a
  node, `regular` for full nodes). Wrong values already saved? Run `sciencehands init`
  again and answer the same way.
- `.superfacility/perlmutter_key/` with a valid SFAPI key (regenerate every ~2 days)
- `foamagent:local` Docker image (or `leoyue123/foamagent:latest` to bootstrap it)
- `litellm/config.yaml` with the Bedrock models and a master key of your own (`general_settings.master_key`; `init`
  asks for the same value as the API key). On native Linux Docker the proxy URL to give `init` ("as seen from a
  container") is `http://172.17.0.1:4000/`, the address Step 2 binds; the engine's guide shows the Docker Desktop
  one, `http://host.docker.internal:4000/`. The CFD team config
  (`agent_teams/cfd/configs/cfd.yaml`) asks for `us.anthropic.claude-sonnet-5-5` (agents) and
  `us.anthropic.claude-haiku-5-5` (condenser), and FoamAgent for `foamagent-llm` (its entry is in Step 3): each must
  be a `model_name` in it (the engine's example config has none of them). Our working entries for the first two also set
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
- On Perlmutter: a project's own OpenFOAM-10 build, readable by the project's members (e.g. in its community file
  system, `/global/cfs/cdirs/<project>/…`). Name its path in the task text: the site table leaves it `must_verify`,
  and its rule 4 tells the agents to ask when the task does not give it. Such a build's `etc/prefs.sh` can select the
  Cray-MPICH Pstream; job scripts and troubleshooting may sit in a README beside it. A personal
  `~/.OpenFOAM/10/prefs.sh` replaces the build's (OpenFOAM reads only the first `prefs.sh` it finds, the user's
  first), and runs then fail with `libmpi.so.40` or the dummy
  Pstream: rename or remove the personal file (deleting only its `WM_MPLIB` line is not enough; checked 2026-11-18). Another site: its own build, in its `docs/shared-source-of-truth/HPC_SITES.md` row.

## Writing the task issue
Brief the team as you would a colleague: what you want, what is fixed, what you leave to them, and where you would like
to be asked. Much of how a run goes follows from this text. Only the `@sciencehands` mention is needed; the other points
are hints, most of them from our own runs, not a form to fill in, so use the ones that matter for your task.
- Put `@sciencehands` in the issue's description (a mention only in the title is not seen), with the task in plain
  words (Step 5). The coadvisor hands it to the CFD lead and says in its reply which issue the lead works on: your own
  (as in our test runs) or a tracking issue it opened for the task. The lead may first ask there whether to proceed and
  for any guidance, a good moment to settle open points together (its plan, your limits); when the task looked complete
  to it, it has also started right away. Answer on that issue, with `@sciencehands` anywhere in your comment: without
  the mention a comment is picked up only when the issue carries the `sciencehands` label.
- If it matters to you how you work together, say so: where you want to be asked ("show me the plan and wait for my OK
  before the first job"), or who should do what ("the architect plans, the judge reviews the result"). In one small run
  that named no roles, a single worker did everything; in a larger one that named them, they all took part.
- Name the OpenFOAM-10 build to use on the cluster, e.g. "Use the OpenFOAM-10 build at `<path>`". The site table
  leaves that path open for Perlmutter, so without it the agents ask first.
- State the limits in the task: jobs and wall time on the cluster, the folder it may write to, the total time. Write
  the limits you mean: in our test run the lead took them literally.
- Say what to do when a job fails: stop and report, or correct the set-up and resubmit once. Our test task did not
  say, and the lead stopped after the first failed job and waited for us, though the fix was one word. The lead plans
  around the retries you allow: with few of them it may leave out the separate dry run to save them, as it once did.
  That can be fine; if you want the dry run anyway, say so.
- A later comment (a changed limit, a go-ahead) does not interrupt the lead. In our test run the coadvisor relayed
  it and said so on the issue, and the lead acted on it when its current step ended.

An example with all three parts (the task, the limits, what to do on a failure); the numbers are yours to choose:
> `@sciencehands` Run 2D lid-driven cavity flow at Re = 100 on Perlmutter and report the minimum u-velocity on the
> vertical centerline. Use the OpenFOAM-10 build at `<path to your project's build>`. Limits: at most 10 minutes of
> wall time per job, write only under your scratch folder, stop after 60 minutes in total and report where you are.
> If a job fails on a set-up error, correct it and resubmit once; if it fails again, stop and report.

To work more closely together, add for example: "Show me the mesh and the plan before the first job and wait for my
answer." To leave more to the team: "Choose the mesh and the time step yourself, and tell me what you chose and why."
