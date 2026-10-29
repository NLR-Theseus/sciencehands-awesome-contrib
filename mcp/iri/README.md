# IRI MCP Server

A FastMCP server for the DOE Integrated Research Infrastructure facility APIs.
It follows the [HPC server](../hpc/README.md)'s user-info, file, submission, and
status workflow, with additional IRI resource, task, project, and allocation
tools. It uses direct facility REST APIs, not SFAPI/SSH or the AmSC RIG gateway.

The implementation follows
[the Genesis examples](https://github.com/doe-iri/iri-facility-api-examples/tree/main/genesis_hackathon),
especially resource discovery, and the repository's v1/v2 filesystem notebooks.

## HPC-style tools

| HPC tool | IRI tool | Behavior/differences |
|---|---|---|
| `hpc_user_info` | `iri_user_info` | Resource IDs, user paths, account/queue hints. v2 uses `whoami` and storage locations; v1 reports explicitly configured identity/paths, not a verified login identity. Unknown paths are null. |
| `hpc_module_avail` | `iri_module_avail` | Explicit unsupported-operation error: IRI has no login-node module endpoint. Use HPC instead. |
| `hpc_write_file` | `iri_write_file` | UTF-8 upload; creates parents, overwrites the destination, waits for completion. |
| `hpc_upload_file` | `iri_upload_file` | Binary-safe multipart upload; creates parents, waits for completion. |
| `hpc_download_file` | `iri_download_file` | Waits for a download task, retrieves its HTTPS URL, atomically saves locally. Both values of the compatibility `binary` flag preserve bytes. |
| `slurm_submit` | `iri_submit` | Runs an existing remote script with `/bin/bash`; requires explicit `options` scheduling metadata. |
| `slurm_status` | `iri_status` | String job IDs (including PBS IDs); uppercased IRI state plus the full raw job. `QUEUED` is not renamed to Slurm's `PENDING`. |
| `slurm_command` | `iri_command` | Explicit unsupported-operation error. Never silently submits a batch job. Use HPC instead. |

These are analogous interfaces, **not drop-in Slurm replacements**:

- IRI does not execute `sbatch` or interpret `#SBATCH`/`#PBS` headers. Set queue,
  allocation, resource counts, walltime, and log paths in `options`.
- `facility` replaces HPC's `system`. All tools default to `IRI_FACILITY`
  (`nersc` if unset). Resource IDs are distinct from facility/system names.
- Modules and arbitrary login-node commands are deliberately unsupported.
- File transfers are limited to **5 MiB**, matching the documented small-file
  API. Use a facility bulk-transfer service for larger data.
- Not every facility implements every endpoint. For example, the examples
  describe OLCF as status/compute-only. Inspect resource metadata/advertised
  links; missing operations produce errors, not SSH fallbacks.
- Download tasks must return an HTTPS URL in `result.output`. An opaque
  identifier or a different facility-specific result format produces an
  explicit error rather than writing corrupt content.

### Additional tools

| Tool | Purpose |
|---|---|
| `iri_get_resources` | Unauthenticated `GET /status/resources`; optional case-insensitive exact `resource_name` filter. Preserves resource metadata, including `current_status`. |
| `iri_get_resource` | Public metadata/status by resource ID. |
| `iri_submit_job` | Explicitly submit a batch command string via `/bin/bash -lc`, using the same `options` as `iri_submit`. |
| `iri_list_jobs` | Historical/live jobs with `limit`, `offset`, and facility-specific `filters`. |
| `iri_cancel_job` | Request cancellation; poll status to confirm. |
| `iri_view_file` | Read a text byte range, defaulting to the first 1,000 bytes; waits for the task. |
| `iri_get_task` | Raw filesystem task status/result, useful after timeout or failure. |
| `iri_get_projects` | Authenticated projects; optional case-insensitive exact name filter. |
| `iri_get_project` | Project metadata by ID. |
| `iri_get_allocations` | Allocations for a project. No compute/filesystem defaults required. |

## Configuration and authentication

Use the same Python environment as ScienceHands/HPC: Python 3.12+, `sciencehands`,
FastMCP (tested with 3.0.2), `httpx`, `certifi`, and Pydantic. No example-repository
imports, SFAPI keys, or SSH credentials are needed.

Like HPC, startup loads the first existing ScienceHands `SECRET_CANDIDATES`
file (including `SECRETS_FILE`, the configured project secrets file, and
`secrets.env`). The shared loader's file values overwrite matching environment
values. Configuration is resolved after loading; `.env` is not automatically
loaded. To use the examples' `.env`, set `SECRETS_FILE` to its absolute path.

**All three settings are mandatory at startup:** `CORPORATE_SSL_PATH`,
`IRI_TOKEN_NERSC`, and `NERSC_USERNAME`. Missing/blank values or an unreadable/
invalid CA bundle prevent the server from starting, for both stdio and HTTP.
This server requires the NERSC configuration even when selecting an additional
facility; additional facilities require their own tokens for authenticated calls.
Presence validation does not prove that the token is valid: HTTP 401 tells you
to refresh the token in the secrets file and restart the server; HTTP 403 reports
an authorization/scopes/permissions failure.

| `facility` | Default API base | Token environment variable |
|---|---|---|
| `alcf` | `https://api.alcf.anl.gov/api/v1` | `IRI_TOKEN_ALCF` |
| `nersc` | `https://api.iri.nersc.gov/api/v1` | `IRI_TOKEN_NERSC` |
| `esnet` | `https://iri-dev.ppg.es.net/api/v2` | `AMSC_TOKEN` |
| `olcf-open` | `https://amsc-open.s3m.olcf.ornl.gov/api/v2` | `IRI_TOKEN_OLCF` |
| `olcf-moderate` | `https://amsc-moderate.s3m.olcf.ornl.gov/api/v2` | `IRI_TOKEN_OLCF` |

The resource-discovery endpoint needs no token and never receives one, but the
server still requires the three startup settings above. Other API calls use
Bearer authentication. ESnet also accepts a token file from `AMSC_TOKEN_FILE`
(default `/tmp/amsc-token.txt`) when `AMSC_TOKEN` is empty/unset.
Token acquisition follows the Genesis README: `alcf-tokens`/`nersc-tokens`,
an AmSC PAT for ESnet, or an OLCF S3M token. Token renewal is operator-managed.

```dotenv
IRI_FACILITY=nersc
IRI_TOKEN_NERSC=<your-token>
NERSC_USERNAME=<your-nersc-username>
CORPORATE_SSL_PATH=/absolute/path/to/corporate-ca.pem

# IDs from iri_get_resources, not guessed resource names:
IRI_NERSC_COMPUTE_RESOURCE_ID=<compute-id>
IRI_NERSC_FILESYSTEM_RESOURCE_ID=<filesystem-id>

# Optional informational hints for iri_user_info, especially on v1:
IRI_NERSC_HOME=/absolute/home/path
IRI_NERSC_SCRATCH=/absolute/scratch/path
IRI_NERSC_ACCOUNT=<allocation>
IRI_NERSC_QUEUE=regular

# Override only when the facility serves the desired version:
# IRI_NERSC_BASE_URL=https://api.iri.nersc.gov/api/v2

IRI_HTTP_TIMEOUT=30
IRI_TASK_TIMEOUT=180
```

NERSC user info uses `NERSC_USERNAME` (the same variable as the examples),
not `IRI_NERSC_USERNAME`. On v1 it remains configured identity, not proof of
authentication. Home/scratch paths must still be configured explicitly.

The prefix is facility-specific: `IRI_ALCF_*`, `IRI_ESNET_*`,
`IRI_OLCF_OPEN_*`, or `IRI_OLCF_MODERATE_*`. `compute_resource_id` and
`filesystem_resource_id` tool arguments override configured IDs. Account/queue
hints are informational; scheduling options must be explicit on submission.
Base URL overrides must be HTTPS and end in `/api/v1` or `/api/v2`.

TLS verification is always enabled. `SSL_CERT_FILE` selects the initial CA
bundle (otherwise certifi); `CORPORATE_SSL_PATH` adds corporate certificates
in memory without patching certifi or writing a merged bundle. Invalid
certificate configuration fails explicitly.

## Running

From this repository, using the ScienceHands environment:

```bash
/path/to/sciencehands/.venv/bin/python -u mcp/iri/mcp_server.py
/path/to/sciencehands/.venv/bin/python -u mcp/iri/mcp_server.py --http --port 5963
```

Stdio is the default. HTTP binds to `127.0.0.1`; `--host` can override it.
The server has no inbound HTTP authentication: do not expose it on an
untrusted network. It can submit jobs and read/write files with your tokens.

### Optional ScienceHands team integration

Existing teams are intentionally unchanged. To install IRI with a team, add
this entry to its `mcp_servers` manifest:

```yaml
mcp_servers:
  # Keep the team's other entries.
  - source: iri
    target: third_party/iri
```

After running the team installer, add an MCP entry to the desired identity:

```yaml
mcpServers:
  iri:
    command: bash
    args:
      - -lc
      - >-
        export PROJECT_ROOT="{project_root}"
        && cd "{project_root}"
        && .venv/bin/python -u {package_root}/thes_mcp/third_party/iri/mcp_server.py
    timeout: 420
```

For Docker, follow the HPC launch pattern: source `/run/secrets/secrets.env`,
run from `/workspace`, and use `/agent-server/.venv/bin/python`.
Reinstall the team and rebuild the image after server changes. If multiple
MCP servers are attached, ScienceHands may prefix tools with the server name
(e.g. `iri_iri_get_resources`).

## Workflow

1. `iri_get_resources` / `iri_user_info`: choose resource IDs and confirmed paths.
2. `iri_get_projects` / `iri_get_allocations`: select an allocation.
3. Use HPC for module discovery when needed; write inputs and scripts with
   `iri_write_file` / `iri_upload_file`.
4. Submit a script with explicit metadata:

   ```json
   {
     "script_path": "/absolute/work/job.sh",
     "options": {
       "account": "your-allocation",
       "queue": "regular",
       "nodes": 1,
       "walltime_sec": 300,
       "working_directory": "/absolute/work",
       "stdout_path": "/absolute/work/job.out",
       "stderr_path": "/absolute/work/job.err"
     },
     "facility": "nersc"
   }
   ```

   GPU jobs can set `gpu_cores_per_process` and facility-specific
   `custom_attributes`, e.g. `{"constraint": "gpu"}` at NERSC. ESnet may require
   `container_image`. Set `reservation` or facility-specific reservation
   attributes according to the site's documentation. Defaults are not inferred.
5. Poll `iri_status` with the returned string `job_id`.
6. Read logs with `iri_view_file`, or download artifacts with `iri_download_file`.

Filesystem reads use GET query parameters on v1 and POST JSON on v2; uploads
use multipart POST on both. File operations poll every two seconds, bounded by
`IRI_TASK_TIMEOUT` per task. Creating parents and uploading are two tasks, so
configure the MCP client timeout above twice this budget plus HTTP overhead.
On timeout, the error includes the task ID for `iri_get_task`; no automatic
retry or cancellation occurs. Job submission is never retried automatically.
HTTP/network errors, failed tasks, invalid responses, and unsupported tools
surface as MCP errors, not successful empty results.

## Offline validation

```bash
/path/to/sciencehands/.venv/bin/python -m pytest \
  tests/test_iri_mcp_server.py tests/test_hpc_mcp_server.py -q
```

The IRI offline tests validate required configuration, TLS setup, and local input
validation only. They do **not** mock authenticated operations or claim to
validate authentication. Live tests are skipped unless explicitly enabled.

## Live authentication validation

Run against your actual credentials, without printing or copying tokens:

```bash
IRI_LIVE_TESTS=1 \
IRI_LIVE_SECRETS_FILE=/absolute/path/to/iri-facility-api-examples/.env \
/path/to/sciencehands/.venv/bin/python -m pytest \
  tests/test_iri_mcp_server.py -k LiveAuthenticationTests -q
```

These tests launch the real stdio MCP subprocess, load the selected secrets
file, verify TLS with your corporate CA, and call authenticated project and
allocation endpoints. Invalid/expired credentials fail the tests, not skip them.
No HTTP transport or facility response is mocked.

Optional read-only coverage:

- `IRI_LIVE_FACILITY`: defaults to `nersc`.
- `IRI_LIVE_COMPUTE_RESOURCE_ID`: enables job listing and status of the first
  returned job; `IRI_LIVE_JOB_ID` can select an existing job explicitly.
- `IRI_LIVE_FILESYSTEM_RESOURCE_ID` and `IRI_LIVE_FILE_PATH`: enable a 32-byte
  read of a file you select. File contents are not printed.

These live tests do not submit/cancel compute jobs or write remote files.
Submission and transfer mutations require a separate, explicitly authorized
live exercise; passing the read-only suite does not validate those operations.
