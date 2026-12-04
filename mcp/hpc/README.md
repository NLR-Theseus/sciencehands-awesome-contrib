# HPC MCP Server

A FastMCP server that exposes Slurm operations on an HPC login node to LLM
agents. Two backends behind the same eight tool names:

- `HPC_BACKEND=sfapi` (default) — NERSC Perlmutter via the
  [Superfacility API](https://docs.nersc.gov/services/sfapi/) (`sfapi_client`).
- `HPC_BACKEND=ssh` — plain SSH + SFTP (paramiko) to any Slurm login node
  (e.g. Purdue Anvil, NLR Kestrel).

Lets a sciencehands agent submit jobs, write input files, and poll job state
without dropping into a shell.

> **Deployment note.** This server is copied into the checkout's
> `thes_mcp/third_party/hpc/` by `scripts/unpack_sciencehands.py`, beside
> `sciencehands/`. Team configs launch it as
> `{mcp_root}/third_party/hpc/mcp_server.py`. When ScienceHands runs from a
> checkout, it mounts that `thes_mcp/` into the agent container, so after
> editing the server here, reinstall the team and restart the agent; no image
> rebuild is needed.

## Authentication

Generate an SFAPI client at <https://iris.nersc.gov/> → *Profile → Superfacility API Clients*.
The portal gives you a directory containing `clientid.txt` and `priv_key.pem`
Chmod the key to 600: `chmod 600 /Users/$USER/.superfacility/priv_key.pem`. 
You have to choose Red sequrity level. This key expires 2 days. Also choose `Your IP` if you are running this remotely from your computer.

Save your SF API `Client ID` to `clientid.txt` in the same directory as `priv_key.pem`.

![Creating an SFAPI client in the Iris portal](assets/sfapi1.png)
![Creating an SFAPI client in the Iris portal](assets/Red_API.png)

The server resolves credentials in this order:

| `SFAPI_KEY_PATH` value      | Behavior                                                              |
|-----------------------------|-----------------------------------------------------------------------|
| Directory                   | Reads `clientid.txt` + `priv_key.pem` from it (Iris portal layout).   |
| File, with `SFAPI_CLIENT_ID`| Uses the env client ID + the file as the PEM key.                     |
| File (JSON `{client_id, secret}`) | Passed straight to `AsyncClient(key=...)`.                      |

## Configuration

Set in `secrets.env` (loaded automatically) or the environment:

```
HPC_BACKEND=sfapi               # or ssh
SFAPI_KEY_PATH=~/.superfacility/<your_key_dir>
SFAPI_SYSTEM=perlmutter         # default

# Slurm defaults surfaced by hpc_user_info. ALL default to blank; a blank value
# is omitted from the #SBATCH directives. Set only what the target site needs.
NERSC_ACCOUNT=mXXXX
NERSC_PARTITION=                # e.g. shared/wholenode (Anvil); blank on Perlmutter (regular/debug/shared are QoS there)
NERSC_CONSTRAINT=               # e.g. cpu / gpu on Perlmutter; leave blank on Anvil
NERSC_QOS=                      # leave empty unless required

# Login-node command budget in seconds (slurm_command and the internal probes).
HPC_CMD_TIMEOUT=300
```

The Slurm defaults are returned by `hpc_user_info` so the agent uses the
correct `#SBATCH` headers without guessing. The server has no built-in
Slurm values: what suits one site fails on another (the old fallbacks
`partition=regular` / `constraint=cpu` made every `sbatch` fail on Anvil),
so set only what your site needs, as in the examples above.

### SSH backend

```
HPC_BACKEND=ssh
SSH_HOST=anvil.rcac.purdue.edu
SSH_USER=<user>
SSH_KEY_PATH=/work/ssh/id_rsa          # default
SSH_KNOWN_HOSTS=                       # optional
SSH_KEY_PASSPHRASE= / SSH_KEY_PASSPHRASE_FILE=
HPC_SCRATCH=/anvil/scratch/<user>      # scratch root reported by hpc_user_info
```

Put in `/work/ssh` only the access you want to give the agents, such as the SSH
key for your cluster. If the folder exists, everything in it goes into every
agent's container, whichever backend is set, and the agents can read it. Keep
other secrets elsewhere, above all those that could do harm: with a GitHub key,
for example, an agent could push as you. Avoid broken links in the folder too:
on an engine that copies the keys into the container (`main` since December
2026), one of them stops all the keys, the SFAPI ones included.

Every command runs as `timeout --kill-after=10 <HPC_CMD_TIMEOUT> bash -lc '<cmd>'`
on the login node, so the cluster's module/OpenFOAM environment from `.bashrc`
is present and a command that outlives the budget is killed **on the login
node** (SIGTERM, then SIGKILL 10 s later; it returns `rc=124`) instead of being
left behind as an orphan when the SSH channel gives up.

### Guard rails

`slurm_command` (and every internal command) refuses, before anything is sent,
a command containing `find /`, `find ~` or `find $HOME` at the start of a word.
A filesystem-wide `find` hangs the login node and is what the timeout would
otherwise have to kill. The refusal (`success: false`, `return_code: 126`,
`refused: true`) tells the agent to take tool paths from
`plan.environment.tools` (recorded by `cfd-site-recon` from `hpc_user_info`,
`command -v` and `module avail`) and to search inside a known directory with
`cd <dir> && find . ...`.

### Corporate CA / SSL certificate errors

If you are behind a corporate proxy or enterprise MITM TLS inspection, you may
hit `CERTIFICATE_VERIFY_FAILED`, `SSLCertVerificationError`, or related SSL
errors when the NERSC client connects to `sfapi_client`.

Set the path to your organization’s root/intermediate PEM bundle in
`secrets.env`:

```bash
# Example: corporate proxy / TLS-inspection CA bundle
export CORPORATE_SSL_PATH="/path/to/corporate-ca.pem"
```

When `CORPORATE_SSL_PATH` is present, the server merges that certificate bundle
with Python’s default trust store (`certifi`) and sets
`REQUESTS_CA_BUNDLE`/`SSL_CERT_FILE` for the process before creating the SFAPI
client. This is the fix for the common "corporate-ca.pem" case when the
standard CA bundle does not trust your organization’s certificates.
The merged bundle lives in a private temporary directory for the server process
and is cleaned up on normal exit. The server source directory can be read-only;
no certificate files are written there.

If the file is missing or the bundle is incomplete, the server logs a warning
and continues with the default CA set; in that case, fix the file path or export
an updated corporate certificate chain before retrying.

## Running

```bash
# stdio (default — for MCP clients launching a subprocess)
python -m thes_mcp.third_party.hpc.mcp_server

# HTTP — useful when running on Perlmutter and tunneling back over SSH
python -m thes_mcp.third_party.hpc.mcp_server --http --port 5962
```

## Tools

| Tool | Purpose |
|------|---------|
| `hpc_user_info` | Resolve `$HOME`, `$USER`, `$SCRATCH`, and the Slurm defaults (account, and partition/constraint/qos only when configured). Call first — every other tool needs an absolute path. |
| `hpc_module_avail` | `module avail <keyword>` on the target system. Returns exact module strings to use in `module load`. |
| `hpc_write_file` | Write a text file to the HPC filesystem (job scripts, inputs, configs). Creates parent dirs. Use this — local editor tools write to the container, not the cluster. |
| `hpc_upload_file` | Copy a local file to the HPC filesystem (binary-safe). |
| `hpc_download_file` | Copy a file from the HPC filesystem to the local machine (`binary=true` for images/HDF5/npy). |
| `slurm_submit` | `sbatch <script_path>`. Returns the Slurm job ID. |
| `slurm_status` | Query state (`PENDING`/`RUNNING`/`COMPLETED`/`FAILED`), elapsed time, node list. |
| `slurm_command` | Run an arbitrary login-node shell command (`squeue`, `scancel`, `sacct`, `tail` on output files). Killed after `HPC_CMD_TIMEOUT` s (default 300, `rc=124`); rooted `find` is refused — keep it short. |

**Tool names as the agents see them.** The names above are what the server
registers. An agent wired to this server alone (the `cfd_architect`,
`cfd_analyst` and `cfd_judge` sub-agents) sees exactly these bare names. The
`cfd_worker` has two MCP servers, so the SDK prefixes every tool with the
server name `hpc`: `hpc_hpc_user_info`, `hpc_hpc_module_avail`,
`hpc_hpc_write_file`, `hpc_hpc_upload_file`, `hpc_hpc_download_file`,
`hpc_slurm_submit`, `hpc_slurm_status`, `hpc_slurm_command`. Skills under
`skills/cfd_worker/` are written with the prefixed form, skills read by the
single-server agents with the bare form, and the shared `skills/_common/`
skills use the bare name with a note that the worker sees it as `hpc_<name>`.
The earlier `nersc_*` names are gone.

### Expected workflow

1. `hpc_user_info` → pin `$SCRATCH` and `#SBATCH` defaults.
2. `hpc_module_avail` for each piece of software the job needs.
3. `hpc_write_file` for **all** input files first, then the job script.
4. `slurm_command "ls -lh ..."` to verify inputs exist.
5. `slurm_submit` → save the job ID.
6. Poll `slurm_status` until terminal state.
7. `slurm_command "tail ... .out"` to retrieve results.

### `secrets.env` variables

```bash
# NERSC SFAPI — directory layout from the Iris portal
SFAPI_KEY_PATH=~/.superfacility/<your_key_dir>
# (or, if SFAPI_KEY_PATH points at a PEM file directly:)
# SFAPI_CLIENT_ID=<client-id>

# Optional: merge a corporate root/intermediate CA for SSL inspection or MITM proxies
# CORPORATE_SSL_PATH=/path/to/corporate-ca.pem

# Slurm defaults surfaced by hpc_user_info (all blank unless set; blank = omitted)
NERSC_ACCOUNT=mXXXX
NERSC_PARTITION=                   # Anvil: shared / wholenode. Perlmutter: blank (regular / debug / shared are QoS there).
NERSC_CONSTRAINT=cpu               # Perlmutter: cpu / gpu. Leave blank on Anvil.
# NERSC_QOS=                       # only if your account requires one
# SFAPI_SYSTEM=perlmutter          # default
# HPC_CMD_TIMEOUT=300              # login-node command budget in seconds

# LLM — pick one provider
LLM_MODEL=bedrock/us.anthropic.claude-sonnet-4-5-20250929-v1:0
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_SESSION_TOKEN=...              # if using temporary creds
AWS_REGION=us-west-2

# …or Anthropic direct
# LLM_MODEL=anthropic/claude-sonnet-4-5-20250929
# ANTHROPIC_API_KEY=...

# …or a LiteLLM proxy
# LLM_MODEL=litellm_proxy/us.anthropic.claude-haiku-4-5-20251001-v1:0
# LLM_BASE_URL=http://localhost:4000/
# LLM_API_KEY=sk-1234
```

## Tests

Note: You have to first build the container.

```bash
bash docker/build.sh
```

### Interactive chat

`tests/agents/hpc_mcp_chat.py` builds the cosolver agent with the
`with_hpc_no_docker` profile and drops you into a REPL — useful for poking
at the MCP tools without writing a one-shot script.



```bash
source .venv/bin/activate
source secrets.env
python tests/agents/hpc_mcp_chat.py            # chat
python tests/agents/hpc_mcp_chat.py --dry-run  # init only, print MCP config
```

Per-run logs are written to `logs/<timestamp>_hpc_mcp_chat.log` (chat
transcript) and `..._hpc_mcp_steps.log` (full event stream). Type `exit` /
`quit` or Ctrl+C to leave.


A passing run confirms SFAPI auth, file writes with nested dirs, the
submit/poll/read loop, and that the whole cycle is drivable from one Python
process — which is what the sciencehands agent does in production.

## Troubleshooting

- **SSL certificate verification errors / corporate MITM CA issue** — set
  `CORPORATE_SSL_PATH` to your organization's CA bundle (for example,
  `thes_mcp/third_party/hpc/corporate-ca.pem`). The server merges it with the default
  `certifi` bundle before creating the `sfapi_client`, which fixes the common
  `CERTIFICATE_VERIFY_FAILED` / `SSLCertVerificationError` problem behind
  enterprise proxies.
- **401 / token errors** — the SFAPI client expired; regenerate at iris.nersc.gov.
- **`module: command not found`** — `hpc_module_avail` already wraps in
  `bash -l -c`; if you call `module` via `slurm_command`, do the same.
- **Job submitted but file not found** — write inputs *before* the script and
  verify with `slurm_command "ls -lh"` before submitting.
- **`sbatch: error: invalid partition` / `Invalid feature specification`** —
  a `NERSC_PARTITION` / `NERSC_CONSTRAINT` value that does not exist on this
  site. Leave them blank (or set the site's own values); the server no longer
  injects `regular` / `cpu`.
- **`return_code: 124` from `slurm_command`** — the command hit
  `HPC_CMD_TIMEOUT` (default 300 s) and was killed on the login node. Run it as
  a batch job instead, or raise the budget for that deployment.
- **`refused: true` from `slurm_command`** — the command contained a rooted
  `find` (`find /`, `find ~`, `find $HOME`). Use `plan.environment.tools`,
  `command -v`, or `cd <dir> && find . ...`.

## Unit tests

`tests/test_hpc_mcp_server.py` covers the pieces that need no cluster (the
`find` refusal, blank Slurm defaults, `HPC_CMD_TIMEOUT`, and the `timeout`
wrapper): `python -m pytest tests/test_hpc_mcp_server.py -q`, run in the ScienceHands environment as the
repository README's *Running the offline tests* section shows.
