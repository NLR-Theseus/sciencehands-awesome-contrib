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

## The one rule
Every field in `plan.environment` is READ from the live cluster (`hpc_user_info`, `ls`, a reachability
check) and its `verified_by` command recorded. **If you cannot read a fact, it is `must_verify` / `must_ask` —
never a guess.** A fabricated account/partition/launcher is the exact failure this role exists to prevent.

## Steps

### 1. DETECT the active site (always first)
Call `hpc_user_info`. It returns `scratch`, `account`, `partition`, `constraint`, `qos`, `home`, `username`
for the authenticated cluster. Map the **scratch prefix** (and/or login host) to a site with the `detect` keys of
the rows in **`HPC_SITES.md`** (in this skill's directory). No row matches → STOP, `must_ask` ("unknown HPC site:
`<scratch>` — need its launcher and OF-source").

### 2. TAKE these from `hpc_user_info` VERBATIM (allocation facts — never from a table, never invented)
`scratch`, `account`, `partition`, `constraint`, `qos`. Record them exactly, with `verified_by: hpc_user_info`.

### 3. TAKE launcher / MPI / OpenFOAM-source from the active site's row in `HPC_SITES.md` (a build fact)
Copy the row's `name` (as `site_name`), `backend`, `login_node.internet` (as `login_internet`), and from
`cpu_parallel` the `launcher`, `of_source`, `env_lines` and `cpus_per_task` into `plan.environment`. A `must_verify`
value is left out (listed under `must_verify`) until you verify it; then record it with its `verified_by`.

VERIFY the OF-source before trusting it: `slurm_command("ls <of_bashrc> && command -v blockMesh checkMesh plot3dToFoam")` (where the row's `of_source` says the login shell sources OpenFOAM: `command -v blockMesh checkMesh plot3dToFoam` alone) — record that as `verified_by`. If a binary is missing, `must_verify`. (The batch-script ASSEMBLY from these facts is the worker's job, skill `cfd-hpc-site` — you only RESOLVE + RECORD them.)

### 4. PROBE the CFD services (record up/down, don't assume)
- **FoamAgent MCP** — configured at `http://172.17.0.1:7860/mcp`. Lightweight reachability check (Terminal):
  `curl -s -o /dev/null -w '%{http_code}' -X POST http://172.17.0.1:7860/mcp -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}'`
  — `200` = up; `000` = DOWN (note it: the worker must hand-author dicts / the cosolver should restart FoamAgent). Record the code in `verified_by`.
- **litellm / model backend** — if a service check is available, note reachability; else record "assumed up (agents are running), worker verifies on first call."
- Record OpenFOAM-10 availability (from step 3's `command -v`).

### 5. EMIT plan.environment
```
"environment": { "site": "<the row key>", "site_name": "<the row's name>", "backend": "sfapi|ssh",
  "launcher": "<the row's template>", "env_lines": [...], "cpus_per_task": <n>, "login_internet": true|false,
  "scratch": "...", "account": "...", "partition": "...", "constraint": "<if returned>", "qos": "<if returned>",
  "of_source": "...", "of_verified": true, "must_verify": ["<keys not verified yet>"],
  "services_up": {"foamagent": true|false, "litellm": "assumed"},
  "verified_by": ["hpc_user_info", "ls <of_bashrc> + command -v", "POST :7860/mcp -> 200"] }
```

## Anti-patterns (Do NOT)
- **Do NOT invent** a partition/account/QoS/launcher/OF-path — read it or flag it. (Foam-Agent's fabricated
  `default_cluster`/`default_account` is the canonical failure.)
- **Do NOT write the sbatch script** — that is the worker (`cfd-hpc-site`). You resolve + record the facts.
- **Do NOT assume FoamAgent is up** — probe it; a down FoamAgent changes the worker's plan (hand-author vs generate).

## The launcher is a batch submission
Record `environment.launcher` as a batch submission and `environment.of_source` as the site's verified OF-10 source:
your prompt's job 1 (PLANEXEC, PLANOFVER). `of_verified` means the version was checked, not that a module exists;
the 1-step parallel dry-run is a batch job too.
