# CFD on HPC — running OpenFOAM on NERSC Perlmutter from a plain-English GitHub issue

The CFD team makes the ScienceHands
pipeline turn a plain-English CFD request (a GitHub issue) into a **real, parallel
OpenFOAM simulation on NERSC Perlmutter**, and post the results back to the issue.

---

## 1. What it does (in one line)

Plain-English CFD GitHub issue → **coadvisor** → **cosolver** → **cfd_worker** sub-agent →
**FoamAgent** (generates the OpenFOAM case) + **NERSC/SFAPI** (runs it in parallel on
Perlmutter) → results posted back to the issue.

---

## 2. Architecture

<!-- Architecture diagram: add the image file at docs/shared-source-of-truth/cfd-on-hpc-architecture.png, then
     uncomment the next line so it renders on GitHub: -->
<!-- ![CFD on HPC architecture](docs/shared-source-of-truth/cfd-on-hpc-architecture.png) -->

**Three containers on the local host + one host process (litellm), driving NERSC:**

| Component | What it is | Notes |
|---|---|---|
| **coadvisor** agent-server container | orchestrator/router | watches the repo, routes each issue to a per-issue cosolver |
| **cosolver** agent-server container | per-issue coordinator | spawns the cfd_worker and **posts results to GitHub**; the **cfd_worker runs *inside* this container** as a delegated sub-agent |
| **FoamAgent** container (`:7860`) | OpenFOAM case generation | a **separate** service; its LLM calls go through litellm, and it has its own embeddings |
| **litellm** (host process, `:4000`) | LLM gateway → AWS Bedrock | used by **all** agents and by FoamAgent; it is a host process, not a container |
| **NERSC Perlmutter** | the HPC cluster | where the parallel OpenFOAM jobs actually run, reached via SFAPI |

**Step-by-step (numbers match the diagram):**

1. ① a CFD issue is posted on the demo repo.
2. ② the **coadvisor** polls GitHub and picks it up.
3. ③ it **delegates** to a per-issue **cosolver** (Layer A — async, file/outbox JSON, *across* containers).
4. ④ the cosolver **spawns + delegates** to the **cfd_worker** (Layer B — in-process, *inside* the cosolver's container).
5. ⑤ the cfd_worker calls the **FoamAgent MCP over HTTP** to generate the OpenFOAM case.
6. ⑥ the cfd_worker calls the **NERSC MCP (SFAPI)** to stage the case to `$SCRATCH`, submit the Slurm job, poll status, and read logs.
7. ⑦ **Slurm** runs the parallel job (`srun -n N <solver> -parallel`, cray-mpich; `blockMesh → decomposePar → solver → reconstructPar`). *The pipeline picks the solver + rank count per case; the verified lid-driven-cavity run used `icoFoam` on 4 ranks.*
8. ⑧ the cfd_worker returns a **text report** to the cosolver.
9. ⑨ the cosolver **posts the results** to the issue (`post_issue_PR_comment`).

> Two nested levels of parallelism: an **ensemble** (multiple cases via a Slurm job array)
> where **each case** itself runs across **N MPI ranks**.

---

## 3. FoamAgent — source, running it, and how ScienceHands accesses it

**Source.** FoamAgent is a *separate* project (not part of this repo) — the "brain" that
authors OpenFOAM case files from a natural-language description. We run it as a Docker
container exposing an **MCP (Model Context Protocol) HTTP server**.

- Image: `leoyue123/foamagent:latest` (published Foam-Agent 2.0), or a locally built twin (`foamagent:local`).
- It reasons with the model the agents use (Claude on AWS Bedrock), reached through the litellm proxy over its
  OpenAI-compatible path, and uses **Qwen** open-source embeddings: no OpenAI account, and no AWS credentials in the
  container.

> ⚠️ **External / illustrative.** The image name, the module path (`src.mcp.fastmcp_server`),
> and the env-var names in its run command belong to the **external FoamAgent project** and are **not defined
> in this repo** — confirm them against FoamAgent itself. The only thing this repo pins is the
> *client* wiring: the cfd_worker reaches FoamAgent at `http://172.17.0.1:7860/mcp` over HTTP
> (`agent_teams/cfd/configs/cfd.yaml` in this repo, installed as `sciencehands/agents/config/cosolver/cfd.yaml`).

**Run it as an MCP server on `:7860`:** the command is Step 3 of `docs/shared-source-of-truth/operating_runbook.md`. Its LLM calls go
through the litellm proxy, so the container holds no AWS credentials and needs no restart when they expire: only
litellm does (the runbook's Golden rules).

FoamAgent exposes several MCP tools (defined by the external project). **This pipeline uses only
`foam_agent_plan` + `foam_agent_input_writer`** (case generation), and the cfd_worker prompt also
references `review` / `apply_fixes` to repair a case if a run fails. OpenFOAM actually runs
*on Perlmutter*, in parallel — **not** inside the FoamAgent container.


**How ScienceHands accesses it.** The `cfd_worker` subagent declares FoamAgent directly as
an HTTP MCP server in the team's role config (`agent_teams/cfd/configs/cfd.yaml`, installed as
`sciencehands/agents/config/cosolver/cfd.yaml`):
```yaml
foam_agent_http: &foam_agent_http
  url: "http://172.17.0.1:7860/mcp"   # host's FoamAgent container, reached from inside the agent container
  transport: "http"
...
cosolver_subagents:
  - name: cfd_worker
    mcpServers:
      hpc: *hpc_docker
      foam_agent: *foam_agent_http
```

`172.17.0.1` is the **Docker host gateway** — how the cosolver's agent-server container
reaches the FoamAgent container on the host. At runtime the tools appear to the cfd_worker
as `foam_agent_plan`, `foam_agent_input_writer`, … The exact call shapes the cfd_worker uses
are in skill `cfd-foamagent` (Steps 1 and 3) and skill `cfd-error-triage` (§CONSULT).

---

## 4. Running the full pipeline

The full procedure, with every prerequisite, the start order, shutdown and troubleshooting, is
`docs/shared-source-of-truth/operating_runbook.md`. In short:

**Prerequisites**
1. **litellm** proxy on `:4000` (→ Bedrock), started as in Step 2 of `docs/shared-source-of-truth/operating_runbook.md` (the proxy is its
   own install, not the engine environment's `litellm` command; on native Linux Docker it takes `--host 172.17.0.1`)
2. **FoamAgent** container on `:7860` (see §3)
3. **NERSC SFAPI key** at `.superfacility/perlmutter_key/` (`clientid.txt` + `priv_key.pem`)
4. **Agent-server image**: the engine's own, pulled or built as its `docs/getting-started.md` says (section
   *Agent-server image*). The CFD team needs no image of its own: its HPC server comes with the team install.
5. The **GitHub App** set up and the **CFD team** installed (`SCIENCEHANDS_TEAM=SH_CFD_TEAM_0_BA`): the runbook's
   Prerequisites.

**Launch the daemon**
```bash
sciencehands start --repo <owner>/<demo-repo> --agent-role coadvisor --clear-sessions
```
Then open a GitHub issue on the demo repo whose description mentions `@sciencehands` and describes a CFD case, e.g.
*"@sciencehands 2D lid-driven cavity, Re=100, run in parallel on Perlmutter."*
The pipeline picks it up; the lead may first ask whether to proceed (on your issue, or on a tracking issue the coadvisor
links in its reply), and posts the results there when done. How to brief it: "Writing the task issue" in
`docs/shared-source-of-truth/operating_runbook.md`.

---

## 5. Verified end-to-end

Verified against Perlmutter's own `sacct` + solver logs (not the agent's prose):

- **Single job** (`55784495`): 2D lid-driven cavity, 4-rank parallel, converged, clean `Finalising parallel run`.
- **Parametric sweep** (`55785788`): 10 Reynolds numbers (50–500) submitted as a Slurm **array**, each a 4-rank parallel run — all COMPLETED and converged, with execution time rising with Re (physically sensible).
