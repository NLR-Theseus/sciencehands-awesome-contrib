# HPC MCP Server

A FastMCP server that exposes NERSC Slurm operations to LLM agents via the
[Superfacility API](https://docs.nersc.gov/services/sfapi/) (`sfapi_client`).
Lets a sciencehands agent submit jobs, write input files, and poll job state
on Perlmutter without dropping into a shell.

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
SFAPI_KEY_PATH=~/.superfacility/<your_key_dir>
SFAPI_SYSTEM=perlmutter         # default

NERSC_ACCOUNT=mXXXX             # surfaces in hpc_user_info
NERSC_PARTITION=regular
NERSC_CONSTRAINT=cpu            # or gpu
NERSC_QOS=                      # leave empty unless required
```

The Slurm defaults are returned by `hpc_user_info` so the agent uses the
correct `#SBATCH` headers without guessing.

### Corporate CA / SSL certificate errors

If you are behind a corporate proxy or enterprise MITM TLS inspection, you may
hit `CERTIFICATE_VERIFY_FAILED`, `SSLCertVerificationError`, or related SSL
errors when the NERSC client connects to `sfapi_client`.

Set the path to your organization’s root/intermediate PEM bundle in
`secrets.env`:

```bash
# Example: corporate proxy / TLS-inspection CA bundle
export CORPORATE_SSL_PATH="/Users/$USER/Workspace/NLR-Theseus/cfd-on-hpc/thes_mcp/third_party/hpc/corporate-ca.pem"
```

When `CORPORATE_SSL_PATH` is present, the server merges that certificate bundle
with Python’s default trust store (`certifi`) and sets
`REQUESTS_CA_BUNDLE`/`SSL_CERT_FILE` for the process before creating the SFAPI
client. This is the fix for the common "corporate-ca.pem" case when the
standard CA bundle does not trust your organization’s certificates.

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
| `hpc_user_info` | Resolve `$HOME`, `$USER`, `$SCRATCH`, and the Slurm defaults (account, partition, constraint, qos). Call first — every other tool needs an absolute path. |
| `hpc_module_avail` | `module avail <keyword>` on the target system. Returns exact module strings to use in `module load`. |
| `hpc_write_file` | Write a file to the NERSC filesystem (job scripts, QE inputs, configs). Creates parent dirs. Use this — local editor tools write to your laptop, not Perlmutter. |
| `slurm_submit` | `sbatch <script_path>`. Returns the Slurm job ID. |
| `slurm_status` | Query state (`PENDING`/`RUNNING`/`COMPLETED`/`FAILED`), elapsed time, node list. |
| `slurm_command` | Run an arbitrary login-node shell command (`squeue`, `scancel`, `sacct`, `tail` on output files). Subject to the SFAPI command timeout — keep it short. |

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

# Slurm defaults surfaced by hpc_user_info
NERSC_ACCOUNT=mXXXX
NERSC_PARTITION=regular            # or debug
NERSC_CONSTRAINT=cpu               # or gpu
# NERSC_QOS=                       # only if your account requires one
# SFAPI_SYSTEM=perlmutter          # default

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
