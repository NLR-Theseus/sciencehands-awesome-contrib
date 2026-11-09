---
name: cfd-site-recon
description: >
  Use this when the architect fills plan.environment before any compute: environment + service reconnaissance. DETECT
  the active HPC site and READ its scratch/account/partition/OpenFOAM-source/MPI-launcher VERBATIM from the cluster,
  and probe which CFD services are up (FoamAgent MCP, litellm) — then record them in plan.environment with the exact
  command that verified each fact. It NEVER reasons or guesses a site fact (the Foam-Agent failure mode: LLM-memorized
  Slurm + fabricated cluster defaults). Any fact it cannot read is `must_verify`/`must_ask`, never invented.
triggers: ["/cfd-site-recon", "which cluster", "site profile", "environment recon", "is foamagent up", "probe the site", "plan.environment"]
version: 1.0.0
---

# cfd-site-recon — probe the environment, never reason it

## When to use
Step 2 of `cfd-plan`, on every task. Produces `plan.environment` — the resolved, verified site + services the
worker and analyst will trust and NOT rediscover.

## The one rule
Every field in `plan.environment` is READ from the live cluster (`hpc_user_info`, `ls`, a reachability
check) and its `verified_by` command recorded. **If you cannot read a fact, it is `must_verify` / `must_ask` —
never a guess.** A fabricated account/partition/launcher is the exact failure this role exists to prevent.

## Steps

### 1. DETECT the active site (always first)
Call `hpc_user_info`. It returns `scratch`, `account`, `partition`, `constraint`, `qos`, `home`, `username`
for the authenticated cluster. Map the **scratch prefix** (and/or login host) to the site:

| scratch prefix / host signature | site | backend | canonical name |
|---|---|---|---|
| `/pscratch/…` · `*.nersc.gov`/`perlmutter` | perlmutter | sfapi | NERSC Perlmutter |
| `/anvil/scratch/…` · `*.anvil.rcac.purdue.edu` | anvil | ssh | Purdue Anvil |
| `/kfs*/…` or `/scratch/…` · `*.hpc.nrel.gov`/`kestrel` | kestrel | ssh | NREL Kestrel |

Prefix matches none → STOP, `must_ask` ("unknown HPC site: `<scratch>` — need launcher/OF-source for this site").

### 2. TAKE these from `hpc_user_info` VERBATIM (allocation facts — never from a table, never invented)
`scratch`, `account`, `partition`, `constraint`, `qos`. Record them exactly, with `verified_by: hpc_user_info`.

### 3. TAKE launcher / MPI / OpenFOAM-source from the SITE TABLE (what the tool does not know — a build fact)
| site | launcher | MPI | OpenFOAM-10 source |
|---|---|---|---|
| perlmutter | `srun -n <N> <solver> -parallel` | cray-mpich (`module load PrgEnv-gnu cray-mpich`) | `source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc` |
| anvil | `mpirun -np <N> <solver> -parallel` | OpenMPI | the site's OpenFOAM-10 source as skill `cfd-hpc-site` gives it (there: auto-sourced by the login shell) |

VERIFY the OF-source before trusting it: `slurm_command("ls <of_bashrc> && command -v blockMesh checkMesh plot3dToFoam")` (where the login shell sources OpenFOAM, as on Anvil: `command -v blockMesh checkMesh plot3dToFoam` alone) — record that as `verified_by`. If a binary is missing, `must_verify`. (The batch-script ASSEMBLY from these facts is the worker's job, skill `cfd-hpc-site` — you only RESOLVE + RECORD them.)

### 4. PROBE the CFD services (record up/down, don't assume)
- **FoamAgent MCP** — configured at `http://172.17.0.1:7860/mcp`. Lightweight reachability check (Terminal):
  `curl -s -o /dev/null -w '%{http_code}' -X POST http://172.17.0.1:7860/mcp -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}'`
  — `200` = up; `000` = DOWN (note it: the worker must hand-author dicts / the cosolver should restart FoamAgent). Record the code in `verified_by`.
- **litellm / model backend** — if a service check is available, note reachability; else record "assumed up (agents are running), worker verifies on first call."
- Record OpenFOAM-10 availability (from step 3's `command -v`).

### 5. EMIT plan.environment
```
"environment": { "site": "...", "backend": "sfapi|ssh", "launcher": "...", "scratch": "...",
  "account": "...", "partition": "...", "of_source": "...", "of_verified": true,
  "services_up": {"foamagent": true|false, "litellm": "assumed"},
  "verified_by": ["hpc_user_info", "ls <of_bashrc> + command -v", "POST :7860/mcp -> 200"] }
```

## Anti-patterns (Do NOT)
- **Do NOT invent** a partition/account/QoS/launcher/OF-path — read it or flag it. (Foam-Agent's fabricated
  `default_cluster`/`default_account` is the canonical failure.)
- **Do NOT write the sbatch script** — that is the worker (`cfd-hpc-site`). You resolve + record the facts.
- **Do NOT assume FoamAgent is up** — probe it; a down FoamAgent changes the worker's plan (hand-author vs generate).

## NEVER SYNCHRONOUS COMPUTE ON A LOGIN NODE — ALWAYS sbatch
A real solve is **submitted as a batch job**, never run in the foreground on a login node. This is not a style
preference:
* **Login nodes are shared infrastructure.** The centre monitors them, kills the process, and can suspend the
  account for repeat offences. That is the serious one.
* **You lose the machine.** A login node gives you a couple of cores; a compute node gives the whole node. A
  real case is simply not runnable there.
* **It dies with the connection.** A foreground run is tied to the ssh session; a batch job survives.
* **The allocation is never charged** — `sacct` shows nothing, so the work has no record.
* **It blocks the agent.** Foreground means holding a turn open next to a running solver. With `sbatch` you
  submit, get a `job_id` immediately, and poll cheaply — which is also the only way a campaign's
  `--array` economics work at all.

Observed in one run: the plan said *"foreground, no sbatch"*, `plancheck` had no row for it and PASSed 6/6,
the solve itself took 5.5 minutes, and the conversation hit its 9000-second ceiling **34 minutes after the
science was already finished** — with nothing committed and `sacct` empty. `gate.sh plancheck` now FAILs
**PLANEXEC** on a foreground/login-node launcher unless `environment.foreground_justification` is set, which is
reserved for things that genuinely are not solves (a sub-minute dry-run, a `checkMesh`).

**And the OpenFOAM you name is part of this decision.** `module load openfoam/<x>` is a SYSTEM module: the wrong
version and silently different physics. Use the ACTIVE site's VERIFIED OF-10 source. `gate.sh plancheck` FAILs
**PLANOFVER** on a `module load openfoam` in `environment.of_source` — and note that marking `of_verified: true`
because the module *exists* is not the same as it being the right version. That exact mistake shipped in one case
(`module load openfoam/8-20210316`, `of_verified: true`).
