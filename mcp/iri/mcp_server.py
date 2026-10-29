"""FastMCP tools for IRI facilities, following the HPC server's workflow."""

from __future__ import annotations

import argparse
import asyncio
import logging
import math
import os
import ssl
import tempfile
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, NoReturn
from urllib.parse import quote, urlsplit

import certifi
import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import BaseModel, ConfigDict, Field

from sciencehands.common import SECRET_CANDIDATES, load_dotenv_into_environ

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)
mcp = FastMCP("iri", mask_error_details=False)

Facility = Literal["alcf", "nersc", "esnet", "olcf-open", "olcf-moderate"]
RemotePath = Annotated[str, Field(pattern=r"^/", description="Absolute remote filesystem path.")]
Identifier = Annotated[str, Field(min_length=1)]
FACILITIES = {
    "alcf": ("https://api.alcf.anl.gov/api/v1", "IRI_TOKEN_ALCF"),
    "nersc": ("https://api.iri.nersc.gov/api/v1", "IRI_TOKEN_NERSC"),
    "esnet": ("https://iri-dev.ppg.es.net/api/v2", "AMSC_TOKEN"),
    "olcf-open": ("https://amsc-open.s3m.olcf.ornl.gov/api/v2", "IRI_TOKEN_OLCF"),
    "olcf-moderate": ("https://amsc-moderate.s3m.olcf.ornl.gov/api/v2", "IRI_TOKEN_OLCF"),
}
MAX_FILE_BYTES = 5 * 1024 * 1024
REQUIRED_ENV = ("CORPORATE_SSL_PATH", "IRI_TOKEN_NERSC", "NERSC_USERNAME")


class JobOptions(BaseModel):
    """IRI scheduling metadata; scheduler directives in scripts are NOT parsed."""

    model_config = ConfigDict(extra="forbid")
    account: str = Field(min_length=1)
    queue: str = Field(min_length=1)
    stdout_path: RemotePath
    stderr_path: RemotePath
    name: str = Field(default="iri-job", min_length=1)
    nodes: int = Field(default=1, ge=1)
    walltime_sec: int = Field(default=300, ge=300)
    working_directory: RemotePath | None = None
    reservation: str | None = None
    gpu_cores_per_process: int | None = Field(default=None, ge=1)
    custom_attributes: dict[str, Any] = Field(default_factory=dict)
    container_image: str | None = None


def _fail(message: str) -> NoReturn:
    logger.error("%s", message)
    raise ToolError(message)


def _required_env(variable: str) -> str:
    value = os.getenv(variable, "").strip()
    if not value:
        _fail(f"Missing required configuration: {variable}. Set it in SECRETS_FILE or the environment.")
    return value


def _facility(facility: str | None) -> str:
    name = (facility if facility is not None else os.getenv("IRI_FACILITY", "nersc")).lower()
    if name not in FACILITIES:
        _fail(f"Unknown IRI facility. Choose one of: {', '.join(FACILITIES)}.")
    return name


def _setting(facility: str, suffix: str) -> str:
    return os.getenv(f"IRI_{facility.upper().replace('-', '_')}_{suffix}", "").strip()


def _base_url(facility: str) -> str:
    url = (_setting(facility, "BASE_URL") or FACILITIES[facility][0]).rstrip("/")
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment or not parts.path.endswith(("/api/v1", "/api/v2"))):
        _fail("IRI base URL must be an HTTPS URL ending in /api/v1 or /api/v2.")
    return url


def _resource(facility: str, kind: str, resource_id: str | None) -> str:
    value = resource_id if resource_id is not None else _setting(facility, f"{kind}_RESOURCE_ID")
    if not value:
        _fail(f"Supply {kind.lower()}_resource_id or set "
              f"IRI_{facility.upper().replace('-', '_')}_{kind}_RESOURCE_ID. "
              "Use iri_get_resources to discover IDs; they are not display names.")
    return _segment(value)


def _segment(value: str) -> str:
    if not value.strip() or value in {".", ".."}:
        _fail("IRI identifiers must be nonempty and cannot be '.' or '..'.")
    return quote(value, safe="")


def _seconds(variable: str, default: float) -> float:
    try:
        value = float(os.getenv(variable, str(default)))
    except ValueError:
        _fail(f"{variable} must be a positive, finite number of seconds.")
    if not math.isfinite(value) or value <= 0:
        _fail(f"{variable} must be a positive, finite number of seconds.")
    return value


def _headers(facility: str) -> dict[str, str]:
    variable = FACILITIES[facility][1]
    token = os.getenv(variable, "").strip()
    if not token and facility == "esnet":
        path = Path(os.getenv("AMSC_TOKEN_FILE", "/tmp/amsc-token.txt")).expanduser()
        if path.exists() or "AMSC_TOKEN_FILE" in os.environ:
            try:
                token = path.read_text().strip()
            except OSError:
                _fail("Cannot read AMSC_TOKEN_FILE.")
    if not token:
        _fail(f"Set {variable} for authenticated IRI operations at {facility}.")
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


def _ssl_context() -> ssl.SSLContext:
    corporate = _required_env("CORPORATE_SSL_PATH")
    try:
        context = ssl.create_default_context(cafile=os.getenv("SSL_CERT_FILE") or certifi.where())
        context.load_verify_locations(cafile=str(Path(corporate).expanduser()))
        return context
    except (OSError, ssl.SSLError):
        _fail("Cannot load TLS certificates; check SSL_CERT_FILE and CORPORATE_SSL_PATH.")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        verify=_ssl_context(), timeout=_seconds("IRI_HTTP_TIMEOUT", 30), follow_redirects=False,
    )


async def _request(
    facility: str,
    method: str,
    path: str,
    *,
    authenticated: bool = True,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    files: dict[str, tuple[str, bytes, str]] | None = None,
) -> Any:
    headers = _headers(facility) if authenticated else {"Accept": "application/json"}
    try:
        async with _client() as client:
            response = await client.request(
                method, f"{_base_url(facility)}{path}", headers=headers,
                params=params, json=body, files=files,
            )
    except httpx.RequestError:
        _fail(f"IRI {facility} {method} {path} failed: network/TLS error or timeout. "
              "If submitting a job or task, check its status before retrying.")
    if authenticated and response.status_code == 401:
        _fail(f"IRI {facility} authentication rejected (HTTP 401). "
              f"Refresh {FACILITIES[facility][1]} in your secrets file and restart the MCP server.")
    if authenticated and response.status_code == 403:
        _fail(f"IRI {facility} authorization denied (HTTP 403). "
              "Check the token's scopes and your permissions/allocation at the facility.")
    if not response.is_success:
        _fail(f"IRI {facility} {method} {path} returned HTTP {response.status_code}. "
              "Check credentials, resource IDs, and facility support for this operation.")
    if response.status_code == 204:
        return {"success": True, "message": "Request accepted (HTTP 204)."}
    try:
        return response.json()
    except ValueError:
        _fail(f"IRI {facility} {method} {path} returned invalid JSON.")


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail("IRI returned an invalid response: expected a JSON object.")
    return value


def _items(value: Any, name: str | None = None) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        _fail("IRI returned an invalid response: expected a list of JSON objects.")
    if name is None:
        return value
    if any(not isinstance(item.get("name"), str) for item in value):
        _fail("IRI returned a list entry without a string name.")
    return [item for item in value if item["name"].lower() == name.lower()]


async def _filesystem(
    facility: str, operation: str, resource_id: str, body: dict[str, Any],
) -> dict[str, Any]:
    path = f"/filesystem/{operation}/{resource_id}"
    if _base_url(facility).endswith("/v1") and operation != "mkdir":
        result = await _request(facility, "GET", path, params=body)
    else:
        result = await _request(facility, "POST", path, body=body)
    return _object(result)


async def _wait_task(facility: str, submitted: dict[str, Any]) -> dict[str, Any]:
    task_id = submitted.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        _fail("IRI did not return a task_id for the filesystem operation.")
    try:
        async with asyncio.timeout(_seconds("IRI_TASK_TIMEOUT", 180)):
            while True:
                task = _object(await _request(facility, "GET", f"/task/{_segment(task_id)}"))
                status = task.get("status")
                if status == "completed":
                    result = _object(task.get("result"))
                    # Some adapters report command failure inside a completed task.
                    if result.get("error") or result.get("return_code", 0) != 0:
                        _fail(f"IRI task {task_id} completed with an operation error; inspect iri_get_task.")
                    return result
                if status not in {"pending", "active"}:
                    _fail(f"IRI task {task_id} ended with status {status!r}; inspect iri_get_task.")
                await asyncio.sleep(2)
    except TimeoutError:
        _fail(f"Timed out waiting for IRI task {task_id}; it may still be running. "
              "Use iri_get_task before retrying.")


@mcp.tool()
async def iri_get_resources(
    resource_name: str | None = None, facility: Facility | None = None,
) -> list[dict[str, Any]]:
    """Discover resources and current_status without authentication. Name filter is case-insensitive/exact."""
    return _items(await _request(_facility(facility), "GET", "/status/resources", authenticated=False), resource_name)


@mcp.tool()
async def iri_get_resource(resource_id: Identifier, facility: Facility | None = None) -> dict[str, Any]:
    """Get public resource metadata/status by ID, including advertised operations."""
    return _object(await _request(
        _facility(facility), "GET", f"/status/resources/{_segment(resource_id)}", authenticated=False,
    ))


@mcp.tool()
async def iri_user_info(
    facility: Facility | None = None, filesystem_resource_id: str | None = None,
) -> dict[str, Any]:
    """Call first for resource IDs, user paths and scheduling defaults. v1 paths are operator configuration,
    NOT authenticated identity discovery. v2 queries whoami and storage locations when a filesystem ID is set.
    Never invent home/scratch paths when these are null.
    """
    name = _facility(facility)
    fs_id = filesystem_resource_id or _setting(name, "FILESYSTEM_RESOURCE_ID")
    result: dict[str, Any] = {
        "success": True, "backend": "iri", "facility": name, "base_url": _base_url(name),
        "compute_resource_id": _setting(name, "COMPUTE_RESOURCE_ID") or None,
        "filesystem_resource_id": fs_id or None,
        "user": _required_env("NERSC_USERNAME") if name == "nersc" else _setting(name, "USERNAME") or None,
        "home": _setting(name, "HOME") or None,
        "scratch": _setting(name, "SCRATCH") or None,
        "account": _setting(name, "ACCOUNT") or None, "queue": _setting(name, "QUEUE") or None,
        "identity_source": "configuration (v1 has no whoami endpoint)",
        "resources": await iri_get_resources(facility=facility),
        "note": "IRI does not parse #SBATCH/#PBS directives. Supply explicit JobOptions to iri_submit.",
    }
    if _base_url(name).endswith("/v2"):
        identity = _object(await _request(name, "GET", "/account/whoami"))
        if not isinstance(identity.get("username"), str) or not identity["username"]:
            _fail("IRI whoami returned no username.")
        result.update(user=identity["username"], identity_source="account/whoami")
        if fs_id:
            locations = _items(await _request(name, "GET", f"/storage/locations/{_segment(fs_id)}"))
            result["storage_locations"] = locations
            for kind in ("home", "scratch"):
                result[kind] = next(
                    (item.get("path") for item in locations if item.get("logical_name") == kind), None,
                )
    return result


@mcp.tool()
async def iri_module_avail(keyword: str = "", facility: Facility | None = None) -> dict[str, Any]:
    """Unsupported: IRI has no login-node module discovery. Use HPC's hpc_module_avail instead."""
    _fail("IRI has no login-node module endpoint. Use hpc_module_avail on the HPC MCP server; "
          "this tool does not submit a batch job.")


@mcp.tool()
async def iri_command(command: str, facility: Facility | None = None) -> dict[str, Any]:
    """Unsupported: IRI has no arbitrary login-node shell endpoint. Use HPC's slurm_command instead."""
    _fail("IRI has no login-node command endpoint. Use slurm_command on the HPC MCP server, "
          "or explicitly submit a batch job with iri_submit_job. No command was executed.")


async def _upload(facility: str, resource_id: str, path: str, data: bytes) -> dict[str, Any]:
    if len(data) > MAX_FILE_BYTES:
        _fail("IRI small-file transfers are limited to 5 MiB. Use a facility bulk-transfer service.")
    parent = str(PurePosixPath(path).parent)
    await _wait_task(facility, await _filesystem(facility, "mkdir", resource_id, {"path": parent, "parent": True}))
    submitted = _object(await _request(
        facility, "POST", f"/filesystem/upload/{resource_id}", params={"path": path},
        files={"file": (PurePosixPath(path).name, data, "application/octet-stream")},
    ))
    await _wait_task(facility, submitted)
    return {"success": True, "remote_path": path, "bytes": len(data), "task_id": submitted["task_id"]}


@mcp.tool()
async def iri_write_file(
    path: RemotePath, content: str, facility: Facility | None = None, filesystem_resource_id: str | None = None,
) -> dict[str, Any]:
    """Write UTF-8 text remotely (overwrite), creating parents. Waits for filesystem tasks; max 5 MiB."""
    name = _facility(facility)
    result = await _upload(name, _resource(name, "FILESYSTEM", filesystem_resource_id), path, content.encode("utf-8"))
    return {**result, "path": path}


@mcp.tool()
async def iri_upload_file(
    local_path: str, remote_path: RemotePath,
    facility: Facility | None = None, filesystem_resource_id: str | None = None,
) -> dict[str, Any]:
    """Upload a local file, binary-safe, creating remote parents. Local means the MCP server host; max 5 MiB."""
    name = _facility(facility)
    resource = _resource(name, "FILESYSTEM", filesystem_resource_id)
    try:
        with Path(local_path).expanduser().open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
    except OSError:
        _fail("Cannot read local upload file; use a readable file on the MCP server host.")
    return await _upload(name, resource, remote_path, data)


async def _download(facility: str, url: str, local: Path) -> int:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        _fail("IRI download result is not an HTTPS URL; this facility's download format is unsupported.")
    base = urlsplit(_base_url(facility))
    # Signed cross-origin download URLs must never receive the facility bearer token.
    headers = _headers(facility) if (parsed.hostname, parsed.port) == (base.hostname, base.port) else {}
    temporary: Path | None = None
    try:
        local.parent.mkdir(parents=True, exist_ok=True)
        async with _client() as client:
            async with client.stream("GET", url, headers=headers) as response:
                if not response.is_success:
                    _fail(f"IRI download URL returned HTTP {response.status_code}; redirects are not followed.")
                size = 0
                with tempfile.NamedTemporaryFile(dir=local.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_FILE_BYTES:
                            _fail("Download exceeds the 5 MiB small-file limit.")
                        stream.write(chunk)
                temporary.replace(local)
                return size
    except httpx.RequestError:
        _fail("IRI file download failed: network/TLS error or timeout. Local target was not replaced.")
    except OSError:
        _fail("Cannot write the local download file on the MCP server host.")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@mcp.tool()
async def iri_download_file(
    remote_path: RemotePath, local_path: str, binary: bool = False,
    facility: Facility | None = None, filesystem_resource_id: str | None = None,
) -> dict[str, Any]:
    """Download a small file to the MCP server host, creating local parents. Both binary modes preserve bytes.
    Waits for the IRI task, then retrieves its HTTPS download URL. Max 5 MiB; existing target survives failure.
    """
    name = _facility(facility)
    resource = _resource(name, "FILESYSTEM", filesystem_resource_id)
    submitted = await _filesystem(name, "download", resource, {"path": remote_path})
    result = await _wait_task(name, submitted)
    url = result.get("output")
    if not isinstance(url, str):
        _fail("IRI download task did not return a URL in result.output; inspect iri_get_task.")
    local = Path(local_path).expanduser()
    size = await _download(name, url, local)
    return {"success": True, "local_path": str(local), "bytes": size, "task_id": submitted["task_id"]}


async def _submit(
    arguments: list[str], options: JobOptions, facility: str | None, resource_id: str | None,
) -> dict[str, Any]:
    name = _facility(facility)
    resource = _resource(name, "COMPUTE", resource_id)
    payload: dict[str, Any] = {
        "executable": "/bin/bash", "arguments": arguments, "name": options.name,
        "stdout_path": options.stdout_path, "stderr_path": options.stderr_path,
        "resources": {"node_count": options.nodes},
        "attributes": {
            "duration": options.walltime_sec, "queue_name": options.queue,
            "account": options.account, "custom_attributes": options.custom_attributes,
        },
    }
    if options.working_directory:
        payload["directory"] = options.working_directory
    if options.reservation:
        payload["attributes"]["reservation_id"] = options.reservation
    if options.gpu_cores_per_process is not None:
        payload["resources"]["gpu_cores_per_process"] = options.gpu_cores_per_process
    if options.container_image:
        payload["container"] = {"image": options.container_image}
    result = _object(await _request(name, "POST", f"/compute/job/{resource}", body=payload))
    if not isinstance(result.get("id"), (str, int)) or not str(result["id"]):
        _fail("IRI job submission returned no job ID. Check iri_list_jobs before retrying.")
    return {"success": True, "job_id": str(result["id"]), "stdout_path": options.stdout_path,
            "stderr_path": options.stderr_path, "job": result}


@mcp.tool()
async def iri_submit(
    script_path: RemotePath, options: JobOptions,
    facility: Facility | None = None, compute_resource_id: str | None = None,
) -> dict[str, Any]:
    """Submit an existing remote shell script. Unlike sbatch, #SBATCH/#PBS headers are NOT interpreted:
    supply scheduling/log paths in options. Returns a string job_id (supports PBS as well as Slurm).
    """
    return await _submit([script_path], options, facility, compute_resource_id)


@mcp.tool()
async def iri_submit_job(
    commands: Annotated[str, Field(min_length=1)], options: JobOptions,
    facility: Facility | None = None, compute_resource_id: str | None = None,
) -> dict[str, Any]:
    """Explicitly submit commands as a batch job (/bin/bash -lc), NOT as a login-node command.
    GPU jobs need facility-specific custom_attributes (e.g. constraint=gpu at NERSC) or a container at ESnet.
    """
    return await _submit(["-lc", commands], options, facility, compute_resource_id)


@mcp.tool()
async def iri_status(
    job_id: Identifier, facility: Facility | None = None, compute_resource_id: str | None = None,
) -> dict[str, Any]:
    """Get job state and raw IRI status. IRI states (e.g. QUEUED) are not renamed to Slurm states."""
    name = _facility(facility)
    resource = _resource(name, "COMPUTE", compute_resource_id)
    job = _object(await _request(name, "GET", f"/compute/status/{resource}/{_segment(job_id)}"))
    status = _object(job.get("status"))
    if not isinstance(status.get("state"), str) or not status["state"]:
        _fail("IRI job status returned no state.")
    return {"success": True, "job_id": job_id, "state": status["state"].upper(), "job": job}


@mcp.tool()
async def iri_list_jobs(
    facility: Facility | None = None, compute_resource_id: str | None = None,
    historical: bool = True, limit: Annotated[int, Field(ge=1)] = 50,
    offset: Annotated[int, Field(ge=0)] = 0, filters: dict[str, Any] | None = None,
) -> Any:
    """List jobs with optional facility filters and pagination, including completed jobs by default."""
    name = _facility(facility)
    resource = _resource(name, "COMPUTE", compute_resource_id)
    return await _request(name, "POST", f"/compute/status/{resource}",
                          params={"historical": str(historical).lower(), "limit": limit, "offset": offset},
                          body=filters or {})


@mcp.tool()
async def iri_cancel_job(
    job_id: Identifier, facility: Facility | None = None, compute_resource_id: str | None = None,
) -> dict[str, Any]:
    """Request cancellation of a job; poll iri_status to confirm the final state."""
    name = _facility(facility)
    resource = _resource(name, "COMPUTE", compute_resource_id)
    return _object(await _request(name, "DELETE", f"/compute/cancel/{resource}/{_segment(job_id)}"))


@mcp.tool()
async def iri_view_file(
    path: RemotePath, size: Annotated[int, Field(ge=1, le=MAX_FILE_BYTES)] = 1000,
    offset: Annotated[int, Field(ge=0)] = 0,
    facility: Facility | None = None, filesystem_resource_id: str | None = None,
) -> dict[str, Any]:
    """Read a byte range of remote text (e.g. job logs), waiting for the filesystem task."""
    name = _facility(facility)
    resource = _resource(name, "FILESYSTEM", filesystem_resource_id)
    return await _wait_task(name, await _filesystem(name, "view", resource, {"path": path, "size": size, "offset": offset}))


@mcp.tool()
async def iri_get_task(task_id: Identifier, facility: Facility | None = None) -> dict[str, Any]:
    """Inspect raw filesystem task status/result, including failed/canceled tasks or a previously timed-out task."""
    return _object(await _request(_facility(facility), "GET", f"/task/{_segment(task_id)}"))


@mcp.tool()
async def iri_get_projects(project_name: str | None = None, facility: Facility | None = None) -> list[dict[str, Any]]:
    """List authenticated projects, optionally matching a case-insensitive exact project name."""
    return _items(await _request(_facility(facility), "GET", "/account/projects"), project_name)


@mcp.tool()
async def iri_get_project(project_id: Identifier, facility: Facility | None = None) -> dict[str, Any]:
    """Get an authenticated project's metadata by ID."""
    return _object(await _request(_facility(facility), "GET", f"/account/projects/{_segment(project_id)}"))


@mcp.tool()
async def iri_get_allocations(project_id: Identifier, facility: Facility | None = None) -> Any:
    """Get project allocations/usage. Requires a token, not compute or filesystem configuration."""
    return await _request(_facility(facility), "GET", f"/account/projects/{_segment(project_id)}/project_allocations")


def _validate_configuration() -> None:
    missing = [key for key in REQUIRED_ENV if not os.getenv(key, "").strip()]
    if missing:
        _fail(f"Missing required configuration: {', '.join(missing)}. "
              "Set these in SECRETS_FILE or the environment before starting the IRI server.")
    _base_url(_facility(None))
    _ssl_context()
    _seconds("IRI_HTTP_TIMEOUT", 30)
    _seconds("IRI_TASK_TIMEOUT", 180)


def main() -> None:
    parser = argparse.ArgumentParser(description="ScienceHands - IRI MCP server")
    parser.add_argument("--http", action="store_true", help="Serve over HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5963)
    args = parser.parse_args()
    secrets_path = next(
        (candidate for factory in SECRET_CANDIDATES
         if (candidate := factory()) is not None and candidate.exists()),
        Path("secrets.env"),
    )
    if secrets_path.exists():
        logger.info("Loading secrets from %s", secrets_path)
        load_dotenv_into_environ(secrets_path)
    # Resolve configuration after secrets loading, also when a tool is called.
    _validate_configuration()
    if args.http:
        mcp.run(transport="http", host=args.host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
