"""FastMCP server exposing HPC Slurm tools. Multi-backend: NERSC Superfacility API
(SFAPI, default) OR SSH (paramiko) for non-SFAPI clusters (e.g. Purdue Anvil).

Backend selection:
  HPC_BACKEND=sfapi   (default) — NERSC SFAPI. Auth via SFAPI_KEY_PATH (dir with
                      clientid.txt + priv_key.pem) or SFAPI_CLIENT_ID + PEM.
                      SFAPI_SYSTEM — target system (default: perlmutter).
  HPC_BACKEND=ssh     — plain SSH+SFTP to a login node. Env:
                          SSH_HOST, SSH_USER, SSH_KEY_PATH (default /work/ssh/id_rsa),
                          SSH_KNOWN_HOSTS (optional), and the key passphrase via
                          SSH_KEY_PASSPHRASE or SSH_KEY_PASSPHRASE_FILE.
                          HPC_SCRATCH — scratch root (e.g. /anvil/scratch/<user>).

Slurm #SBATCH defaults (both backends), from secrets.env:
  NERSC_ACCOUNT / NERSC_PARTITION / NERSC_CONSTRAINT / NERSC_QOS — every one
  defaults to blank, and a blank value is omitted from the directives. (The old
  NERSC-only defaults partition=regular / constraint=cpu made every sbatch fail
  on Anvil.) Set the ones the target site needs.

Login-node command budget: HPC_CMD_TIMEOUT seconds (default 300). On the SSH
backend every command runs under `timeout --kill-after=10 <t> bash -lc ...` so
a command that outlives the budget is killed ON the login node (rc=124) rather
than left behind as an orphan. Filesystem-wide `find /`, `find ~` and
`find $HOME` are refused before they are sent.

The tool NAMES are unchanged across backends so skills/prompts need no edits.
"""

from __future__ import annotations

import argparse
import asyncio
import certifi

import logging
import os
import re
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Dict, Optional, Tuple

from fastmcp import FastMCP
from pydantic import Field

from sciencehands.common import SECRET_CANDIDATES, load_dotenv_into_environ

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

mcp = FastMCP("hpc", mask_error_details=False)
parent_dir = Path(__file__).resolve().parent
_ca_bundle_dir: TemporaryDirectory | None = None


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "")
    if not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("ignoring non-integer %s=%r; using %d", name, raw, default)
        return default


_BACKEND = os.getenv("HPC_BACKEND", "sfapi").lower()
_DEFAULT_SYSTEM = os.getenv("SFAPI_SYSTEM", "perlmutter")

# Slurm job defaults — set via NERSC_ACCOUNT / NERSC_PARTITION / etc. in secrets.env.
# All blank by default: a blank value is omitted from the #SBATCH directives, and the
# old NERSC-only fallbacks (partition=regular, constraint=cpu) are invalid on Anvil.
_DEFAULT_ACCOUNT    = os.getenv("NERSC_ACCOUNT", "")
_DEFAULT_PARTITION  = os.getenv("NERSC_PARTITION", "")
_DEFAULT_CONSTRAINT = os.getenv("NERSC_CONSTRAINT", "")
_DEFAULT_QOS        = os.getenv("NERSC_QOS", "")

# Login-node command budget (seconds) for slurm_command and the internal probes.
_CMD_TIMEOUT        = _env_int("HPC_CMD_TIMEOUT", 300)

# --- SSH backend config ---
_SSH_HOST         = os.getenv("SSH_HOST", "")
_SSH_USER         = os.getenv("SSH_USER", "")
_SSH_KEY_PATH     = os.path.expanduser(os.getenv("SSH_KEY_PATH", "/work/ssh/id_rsa"))
_SSH_KNOWN_HOSTS  = os.getenv("SSH_KNOWN_HOSTS", "")
_HPC_SCRATCH      = os.getenv("HPC_SCRATCH", "")

# Refuse a filesystem-wide `find` before it reaches the login node: `find /`, `find ~`
# and `find $HOME` walk millions of inodes, hang the login node, and are exactly what the
# command timeout otherwise has to kill. Matches `find` at the start of a word followed by
# a path rooted at /, ~ or $HOME (optionally quoted).
_FIND_GUARD = re.compile(
    r"(?:^|(?<=[\s;&|(`{]))find\s+[\"']?(?P<path>(?:/|~|\$HOME\b|\$\{HOME\})[^\s\"';&|)]*)")
# Depth decides: a shallow root (/, /home, /anvil/scratch/<user>, ~, ~/x) is refused because walking it
# hangs the login node for the whole command timeout and leaves an orphan; a study-level directory
# (4+ absolute components, e.g. /anvil/scratch/<user>/<study>, or 2+ components under ~) is allowed.
_FIND_MIN_DEPTH = 4
_FIND_MIN_HOME_DEPTH = 2
_FIND_REFUSAL = (
    "Refused: `{match}` would walk a filesystem root or your home directory on the login node "
    "and hang it (path depth {depth} < {need}). Do not locate binaries, cases or data with a "
    "rooted find: take tool paths from plan.environment.tools (recorded by cfd-site-recon from "
    "hpc_user_info, `command -v` and `module avail`), and search inside a known study directory "
    "(`find /anvil/scratch/<user>/<study> ...` or `cd <dir> && find . ...`)."
)


def _refuse_reason(command: str) -> Optional[str]:
    """Return a human-readable refusal for commands that must never be sent, else None."""
    for match in _FIND_GUARD.finditer(command):
        path = match.group("path")
        home_rooted = path.startswith(("~", "$HOME", "${HOME}"))
        rest = re.sub(r"^(?:~|\$\{HOME\}|\$HOME)", "", path) if home_rooted else path
        depth = len([c for c in rest.split("/") if c])
        need = _FIND_MIN_HOME_DEPTH if home_rooted else _FIND_MIN_DEPTH
        if depth < need:
            return _FIND_REFUSAL.format(match=match.group(0).strip(), depth=depth, need=need)
    return None

def _setup_corporate_ssl() -> None:
    """Merge the corporate CA into the trust store used by httpx/sfapi_client.

    Must run AFTER secrets.env is loaded from disk (in main()), since the MCP
    stdio transport spawns this process with a scrubbed env (only HOME, LOGNAME,
    PATH, SHELL, TERM, USER are inherited) — CORPORATE_SSL_PATH is not visible
    at module-import time even if the parent shell had it exported.
    """
    global _ca_bundle_dir
    corporate_ssl_path = os.getenv("CORPORATE_SSL_PATH")
    if not corporate_ssl_path:
        return
    corporate_ssl_file = Path(os.path.expanduser(corporate_ssl_path)).resolve()
    if not corporate_ssl_file.exists():
        logger.warning(f"CORPORATE_SSL_PATH not found: {corporate_ssl_file}")
        return

    default_ca_bundle = Path(certifi.where()).resolve()

    # Keep public roots and append the corporate root/intermediate certs.
    default_pem = default_ca_bundle.read_text(encoding="utf-8")
    corporate_pem = corporate_ssl_file.read_text(encoding="utf-8")
    # Keep the bundle alive for this process without writing into installed code.
    _ca_bundle_dir = TemporaryDirectory(prefix="hpc-ca-")
    merged_ca_bundle = Path(_ca_bundle_dir.name) / "ca-bundle.pem"
    merged_ca_bundle.write_text(
        f"{default_pem.rstrip()}\n\n{corporate_pem.strip()}\n",
        encoding="utf-8",
    )

    os.environ["REQUESTS_CA_BUNDLE"] = str(merged_ca_bundle)
    os.environ["SSL_CERT_FILE"] = str(merged_ca_bundle)
    # httpx (used by sfapi_client) ignores SSL_CERT_FILE/REQUESTS_CA_BUNDLE and
    # always calls certifi.where() directly, so patch it to return the merged bundle.
    logger.info(f"setting merged SSL CA bundle {merged_ca_bundle}")
    certifi.where = lambda: str(merged_ca_bundle)


# =========================================================================
# SFAPI backend helpers (NERSC) — behaviour identical to the original server
# =========================================================================
def _get_client():
    from sfapi_client import AsyncClient  # type: ignore

    key_path = Path(os.getenv("SFAPI_KEY_PATH", "~/.superfacility/priv_key.pem")).expanduser()
    if key_path.is_dir():
        client_id = (key_path / "clientid.txt").read_text().strip()
        return AsyncClient(client_id=client_id, secret=(key_path / "priv_key.pem").read_text())
    client_id = os.getenv("SFAPI_CLIENT_ID", "")
    if client_id:
        return AsyncClient(client_id=client_id, secret=key_path.read_text())
    return AsyncClient(key=key_path)


# =========================================================================
# SSH backend helpers (paramiko + SFTP), wrapped in threads for the async loop
# =========================================================================
def _ssh_passphrase() -> Optional[str]:
    pw = os.getenv("SSH_KEY_PASSPHRASE")
    if pw:
        return pw
    pf = os.getenv("SSH_KEY_PASSPHRASE_FILE")
    if pf:
        pf = os.path.expanduser(pf)
        if os.path.exists(pf):
            return open(pf).read().strip()
    return None


def _ssh_client():
    import paramiko  # type: ignore

    try:
        key = paramiko.RSAKey.from_private_key_file(_SSH_KEY_PATH, password=_ssh_passphrase())
    except paramiko.ssh_exception.SSHException:
        # not an RSA key — let paramiko auto-detect (Ed25519/ECDSA)
        key = paramiko.PKey.from_path(_SSH_KEY_PATH, passphrase=_ssh_passphrase())  # type: ignore
    cli = paramiko.SSHClient()
    if _SSH_KNOWN_HOSTS and os.path.exists(_SSH_KNOWN_HOSTS):
        try:
            cli.load_host_keys(_SSH_KNOWN_HOSTS)
        except Exception:
            pass
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(
        _SSH_HOST, username=_SSH_USER, pkey=key, timeout=30,
        look_for_keys=False, allow_agent=False, banner_timeout=30, auth_timeout=30,
    )
    return cli


def _ssh_exec_sync(command: str, timeout: Optional[int] = None) -> Tuple[str, str, int]:
    # Run under a login shell so the cluster's OpenFOAM env (sourced in .bashrc) is present.
    # Wrap in coreutils `timeout` so a command that outlives the budget is killed ON the login
    # node (SIGTERM, then SIGKILL 10 s later) instead of becoming an orphan when paramiko gives
    # up on the channel. A timed-out command returns rc=124 with whatever output it produced.
    if timeout is None:
        timeout = _CMD_TIMEOUT
    timeout = int(timeout)
    cli = _ssh_client()
    try:
        full = f"timeout --kill-after=10 {timeout} bash -lc " + shlex.quote(command)
        # The channel budget is slightly longer than the remote one so the remote `timeout`
        # fires first and reports rc=124 cleanly rather than the channel timing out.
        _in, out, err = cli.exec_command(full, timeout=timeout + 15)
        so = out.read().decode("utf-8", errors="replace")
        se = err.read().decode("utf-8", errors="replace")
        rc = out.channel.recv_exit_status()
        return so, se, rc
    finally:
        cli.close()


def _ssh_put_sync(remote_path: str, data: bytes) -> str:
    cli = _ssh_client()
    try:
        parent = str(Path(remote_path).parent)
        _in, out, _err = cli.exec_command("mkdir -p " + shlex.quote(parent))
        out.channel.recv_exit_status()
        sftp = cli.open_sftp()
        with sftp.open(remote_path, "wb") as fh:
            fh.write(data)
        sftp.close()
        return remote_path
    finally:
        cli.close()


def _ssh_get_sync(remote_path: str) -> bytes:
    cli = _ssh_client()
    try:
        sftp = cli.open_sftp()
        with sftp.open(remote_path, "rb") as fh:
            data = fh.read()
        sftp.close()
        return data
    finally:
        cli.close()


async def _ssh_exec(command: str, timeout: Optional[int] = None) -> Tuple[str, str, int]:
    return await asyncio.to_thread(_ssh_exec_sync, command, _CMD_TIMEOUT if timeout is None else timeout)


# =========================================================================
# Backend-agnostic operations — each tool calls these; they dispatch on _BACKEND
# =========================================================================
async def _op_run(command: str, system: str) -> Tuple[str, int]:
    """Run a shell command on a login node. Returns (stdout+stderr-merged, return_code)."""
    reason = _refuse_reason(command)
    if reason:
        raise RuntimeError(reason)
    if _BACKEND == "ssh":
        so, se, rc = await _ssh_exec(command)
        merged = so + (("\n" + se) if se.strip() else "")
        return merged.rstrip("\n"), rc
    # SFAPI: sfapi_client raises on ANY stderr, so merge stderr in and capture the real rc.
    from sfapi_client.compute import Machine  # type: ignore
    async with _get_client() as client:
        machine = getattr(Machine, system, None)
        if machine is None:
            return f"Unknown system: {system}", 1
        compute = await client.compute(machine)
        wrapped = "{\n" + command + "\n} 2>&1\necho \"__SLURMCMD_RC__$?\""
        output = await compute.run(wrapped) or ""
        rc = 0
        if "__SLURMCMD_RC__" in output:
            output, _, tail = output.rpartition("__SLURMCMD_RC__")
            try:
                rc = int(tail.strip().split()[0])
            except Exception:
                rc = 0
        return output.rstrip("\n"), rc


async def _op_scratch(system: str) -> str:
    """Resolve the scratch root for the active backend."""
    if _BACKEND == "ssh":
        if _HPC_SCRATCH:
            return _HPC_SCRATCH
        out, _ = await _op_run("echo ${SCRATCH:-$HOME}", system)
        return out.strip().splitlines()[-1].strip() if out.strip() else ""
    out, _ = await _op_run("echo $SCRATCH", system)
    return out.strip().splitlines()[-1].strip() if out.strip() else ""


# =========================================================================
# MCP tools (names unchanged across backends)
# =========================================================================
@mcp.tool(name="hpc_user_info")
async def hpc_user_info(
    system: Annotated[str, Field(description="HPC system to query (default from env).")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """Return the authenticated user's home directory, username, scratch path, and
    Slurm job defaults (account, partition, constraint, qos).

    ALWAYS call this before constructing any absolute paths or writing any job
    scripts. Use the returned 'account'/'partition'/'constraint'/'qos' as the
    #SBATCH directives in every job script you write.
    """
    try:
        out, rc = await _op_run("echo HOME=$HOME USER=$USER", system)
        env: Dict[str, str] = {}
        for token in out.split():
            if "=" in token:
                k, _, v = token.partition("=")
                env[k] = v
        scratch = await _op_scratch(system)
        sbatch_note = (
            f"#SBATCH --account={_DEFAULT_ACCOUNT}"
            + (f" #SBATCH --partition={_DEFAULT_PARTITION}" if _DEFAULT_PARTITION else "")
            + (f" #SBATCH --constraint={_DEFAULT_CONSTRAINT}" if _DEFAULT_CONSTRAINT else "")
            + (f" #SBATCH --qos={_DEFAULT_QOS}" if _DEFAULT_QOS else "")
        )
        return {
            "success": True,
            "backend": _BACKEND,
            "home": env.get("HOME", ""),
            "user": env.get("USER", ""),
            "scratch": scratch,
            "account": _DEFAULT_ACCOUNT,
            **({"partition": _DEFAULT_PARTITION} if _DEFAULT_PARTITION else {}),
            **({"constraint": _DEFAULT_CONSTRAINT} if _DEFAULT_CONSTRAINT else {}),
            **({"qos": _DEFAULT_QOS} if _DEFAULT_QOS else {}),
            "slurm_defaults_note": (
                "Use account"
                + ("/partition" if _DEFAULT_PARTITION else "")
                + ("/constraint" if _DEFAULT_CONSTRAINT else "")
                + ("/qos" if _DEFAULT_QOS else "")
                + " above in every job script's #SBATCH directives. "
                "Do NOT add directives that are absent from this response. Example: " + sbatch_note
            ),
        }
    except Exception as exc:
        logger.exception("hpc_user_info error")
        return {"success": False, "message": f"Error: {exc}"}


@mcp.tool(name="hpc_module_avail")
async def hpc_module_avail(
    keyword: Annotated[str, Field(description="Software name/partial to search; empty lists all (large).")] = "",
    system: Annotated[str, Field(description="HPC system to query.")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """List available environment modules matching a keyword. Call BEFORE writing a
    job script that loads modules; use the returned exact module names in 'module load'.
    """
    try:
        search = keyword.strip()
        cmd = f"module avail {search} 2>&1 | head -80" if search else "module avail 2>&1 | head -120"
        out, rc = await _op_run(cmd, system)
        return {"success": True, "keyword": search, "output": out.strip(),
                "note": "Use these exact module names in the job script."}
    except Exception as exc:
        logger.exception("hpc_module_avail error")
        return {"success": False, "output": "", "message": f"Error: {exc}"}


@mcp.tool(name="hpc_write_file")
async def hpc_write_file(
    path: Annotated[str, Field(description="Absolute path on the HPC filesystem to write. Resolve $HOME/$SCRATCH via hpc_user_info first.")],
    content: Annotated[str, Field(description="Full text content to write.")],
    system: Annotated[str, Field(description="HPC system.")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """Write a text file to the HPC filesystem (creates/overwrites; parent dir made).
    Use this — not local editor tools — to create job scripts/input files remotely.
    """
    try:
        if _BACKEND == "ssh":
            written = await asyncio.to_thread(_ssh_put_sync, path, content.encode("utf-8"))
            return {"success": True, "path": written, "message": f"File written to {written}"}
        escaped = shlex.quote(content)
        parent = shlex.quote(str(Path(path).parent))
        cmd = f"mkdir -p {parent} && printf %s {escaped} > {shlex.quote(path)} && echo {shlex.quote(path)}"
        out, rc = await _op_run(cmd, system)
        written = out.strip().splitlines()[-1].strip() if out.strip() else path
        if rc != 0:
            return {"success": False, "message": f"Write failed (rc={rc}): {out}"}
        return {"success": True, "path": written, "message": f"File written to {written}"}
    except Exception as exc:
        logger.exception("hpc_write_file error")
        return {"success": False, "message": f"Write error: {exc}"}


@mcp.tool(name="hpc_upload_file")
async def hpc_upload_file(
    local_path: Annotated[str, Field(description="Absolute local path of the file to upload (~ ok).")],
    remote_path: Annotated[str, Field(description="Absolute path on the HPC filesystem (parent must exist / is created).")],
    system: Annotated[str, Field(description="HPC system.")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """Upload a local file to the HPC filesystem."""
    try:
        local = Path(local_path).expanduser()
        if not local.exists() or not local.is_file():
            return {"success": False, "message": f"Local file not found: {local_path}"}
        data = local.read_bytes()
        if _BACKEND == "ssh":
            written = await asyncio.to_thread(_ssh_put_sync, remote_path, data)
            return {"success": True, "remote_path": written, "bytes": len(data),
                    "message": f"Uploaded {local.name} ({len(data)} bytes) to {written}."}
        from io import BytesIO
        from sfapi_client.compute import Machine  # type: ignore
        from sfapi_client._async.paths import AsyncRemotePath  # type: ignore
        async with _get_client() as client:
            machine = getattr(Machine, system, None)
            if machine is None:
                return {"success": False, "message": f"Unknown system: {system}"}
            compute = await client.compute(machine)
            remote = AsyncRemotePath(path=remote_path, compute=compute)
            result = await remote.upload(BytesIO(data))
            return {"success": True, "remote_path": str(result), "bytes": len(data),
                    "message": f"Uploaded {local.name} ({len(data)} bytes) to {str(result)}."}
    except Exception as exc:
        logger.exception("hpc_upload_file error")
        return {"success": False, "message": f"Upload error: {exc}"}


@mcp.tool(name="hpc_download_file")
async def hpc_download_file(
    remote_path: Annotated[str, Field(description="Absolute path on the HPC filesystem of the file to download.")],
    local_path: Annotated[str, Field(description="Absolute local path to save to (parents created; ~ ok).")],
    binary: Annotated[bool, Field(description="True for binary files (images, HDF5, .npy). False for text.")] = False,
    system: Annotated[str, Field(description="HPC system.")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """Download a file from the HPC filesystem to the local machine."""
    try:
        local = Path(local_path).expanduser()
        local.parent.mkdir(parents=True, exist_ok=True)
        if _BACKEND == "ssh":
            data = await asyncio.to_thread(_ssh_get_sync, remote_path)
            local.write_bytes(data)
            return {"success": True, "local_path": str(local), "bytes": len(data),
                    "message": f"Downloaded {remote_path} ({len(data)} bytes) to {str(local)}."}
        from sfapi_client.compute import Machine  # type: ignore
        from sfapi_client._async.paths import AsyncRemotePath  # type: ignore
        async with _get_client() as client:
            machine = getattr(Machine, system, None)
            if machine is None:
                return {"success": False, "message": f"Unknown system: {system}"}
            compute = await client.compute(machine)
            remote = AsyncRemotePath(path=remote_path, compute=compute)
            stream = await remote.download(binary=binary)
            content = stream.read()
            if binary or isinstance(content, bytes):
                local.write_bytes(content if isinstance(content, bytes) else content.encode())
                size = len(content)
            else:
                local.write_text(content)
                size = len(content.encode())
            return {"success": True, "local_path": str(local), "bytes": size,
                    "message": f"Downloaded {remote_path} ({size} bytes) to {str(local)}."}
    except IsADirectoryError:
        return {"success": False, "message": f"Remote path is a directory, not a file: {remote_path}"}
    except Exception as exc:
        logger.exception("hpc_download_file error")
        return {"success": False, "message": f"Download error: {exc}"}


@mcp.tool(name="slurm_submit")
async def slurm_submit(
    script_path: Annotated[str, Field(description="Absolute path on the HPC filesystem to the .sh job script (must already exist).")],
    system: Annotated[str, Field(description="HPC system.")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """Submit a Slurm batch job script (already on the HPC filesystem). Returns the job_id."""
    try:
        if _BACKEND == "ssh":
            out, rc = await _op_run(f"sbatch {shlex.quote(script_path)}", system)
            job_id = None
            for tok in out.split():
                if tok.isdigit():
                    job_id = int(tok)
            if rc != 0 or job_id is None:
                return {"success": False, "job_id": None, "message": f"sbatch failed (rc={rc}): {out}"}
            return {"success": True, "job_id": job_id, "message": f"Job {job_id} submitted (sbatch)."}
        from sfapi_client.compute import Machine  # type: ignore
        async with _get_client() as client:
            machine = getattr(Machine, system, None)
            if machine is None:
                return {"success": False, "job_id": None, "message": f"Unknown system: {system}"}
            compute = await client.compute(machine)
            job = await compute.submit_job(script_path)
            return {"success": True, "job_id": job.jobid, "message": f"Job {job.jobid} submitted on {system}."}
    except Exception as exc:
        logger.exception("slurm_submit error")
        return {"success": False, "job_id": None, "message": f"Submission error: {exc}"}


@mcp.tool(name="slurm_status")
async def slurm_status(
    job_id: Annotated[int, Field(description="Slurm job ID to query.")],
    system: Annotated[str, Field(description="HPC system.")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """Query the state of a Slurm job (PENDING/RUNNING/COMPLETED/FAILED, elapsed, nodes)."""
    try:
        if _BACKEND == "ssh":
            # squeue first (live jobs); fall back to sacct (finished jobs).
            out, _ = await _op_run(f"squeue -j {int(job_id)} -h -o '%T|%M|%N'", system)
            line = out.strip().splitlines()[0].strip() if out.strip() else ""
            if not line:
                out2, _ = await _op_run(f"sacct -j {int(job_id)} -n -X -P -o State,Elapsed,NodeList", system)
                line = out2.strip().splitlines()[0].strip() if out2.strip() else ""
            parts = line.split("|") if line else []
            state = (parts[0] if parts else "UNKNOWN").split()[0].upper() if line else "UNKNOWN"
            elapsed = parts[1] if len(parts) > 1 else ""
            nodes = parts[2] if len(parts) > 2 else ""
            return {"success": True, "job_id": job_id, "state": state, "elapsed": elapsed, "nodes": nodes,
                    "message": f"Job {job_id} is {state}." + (f" Elapsed: {elapsed}." if elapsed else "")}
        from sfapi_client.compute import Machine  # type: ignore
        async with _get_client() as client:
            machine = getattr(Machine, system, None)
            if machine is None:
                return {"success": False, "state": "UNKNOWN", "message": f"Unknown system: {system}"}
            compute = await client.compute(machine)
            job = await compute.job(job_id)
            state = str(job.state).split(".")[-1].upper()
            elapsed = str(getattr(job, "time", "") or "")
            nodes = str(getattr(job, "nodelist", "") or "")
            msg = f"Job {job_id} is {state}." + (f" Elapsed: {elapsed}." if elapsed else "") + (f" Nodes: {nodes}." if nodes else "")
            return {"success": True, "job_id": job_id, "state": state, "elapsed": elapsed, "nodes": nodes, "message": msg}
    except Exception as exc:
        logger.exception("slurm_status error")
        return {"success": False, "job_id": job_id, "state": "UNKNOWN", "message": f"Status error: {exc}"}


@mcp.tool(name="slurm_command")
async def slurm_command(
    command: Annotated[str, Field(description="Shell command to run on the HPC login node (squeue, sacct, sinfo, tail logs, OpenFOAM postProcess, etc.).")],
    system: Annotated[str, Field(description="HPC system.")] = _DEFAULT_SYSTEM,
) -> Dict[str, Any]:
    """Execute a shell command on an HPC login node. Use for Slurm management
    (squeue/scancel/sacct/scontrol/sinfo), reading job output, and OpenFOAM
    postprocessing. Avoid long-running commands; login-node time is limited and
    the command is killed after HPC_CMD_TIMEOUT seconds (default 300, rc=124).
    Filesystem-wide `find /`, `find ~` and `find $HOME` are refused.
    """
    reason = _refuse_reason(command)
    if reason:
        logger.warning("slurm_command refused: %s", command)
        return {"success": False, "stdout": reason, "return_code": 126, "refused": True}
    try:
        out, rc = await _op_run(command, system)
        return {"success": rc == 0, "stdout": out, "return_code": rc}
    except Exception as exc:
        logger.exception("slurm_command error")
        return {"success": False, "stdout": f"Command error: {exc}", "return_code": 1}


def main():
    parser = argparse.ArgumentParser(description="ScienceHands - HPC MCP server (SFAPI or SSH backend)")
    parser.add_argument("--http", action="store_true", help="Serve over HTTP instead of stdio")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5962)
    args = parser.parse_args()

    secrets_path = next(
        (candidate for factory in SECRET_CANDIDATES
         if (candidate := factory()) is not None and candidate.exists()),
        Path("secrets.env"),
    )
    if secrets_path.exists():
        logger.info("Loading secrets from %s", secrets_path)
        load_dotenv_into_environ(secrets_path)
    _setup_corporate_ssl()
    # env may only be populated after loading secrets — refresh backend globals
    global _BACKEND, _SSH_HOST, _SSH_USER, _SSH_KEY_PATH, _SSH_KNOWN_HOSTS, _HPC_SCRATCH
    global _DEFAULT_ACCOUNT, _DEFAULT_PARTITION, _DEFAULT_CONSTRAINT, _DEFAULT_QOS, _CMD_TIMEOUT
    _BACKEND = os.getenv("HPC_BACKEND", _BACKEND).lower()
    _CMD_TIMEOUT = _env_int("HPC_CMD_TIMEOUT", _CMD_TIMEOUT)
    _SSH_HOST = os.getenv("SSH_HOST", _SSH_HOST)
    _SSH_USER = os.getenv("SSH_USER", _SSH_USER)
    _SSH_KEY_PATH = os.path.expanduser(os.getenv("SSH_KEY_PATH", _SSH_KEY_PATH))
    _SSH_KNOWN_HOSTS = os.getenv("SSH_KNOWN_HOSTS", _SSH_KNOWN_HOSTS)
    _HPC_SCRATCH = os.getenv("HPC_SCRATCH", _HPC_SCRATCH)
    _DEFAULT_ACCOUNT = os.getenv("NERSC_ACCOUNT", _DEFAULT_ACCOUNT)
    _DEFAULT_PARTITION = os.getenv("NERSC_PARTITION", _DEFAULT_PARTITION)
    _DEFAULT_CONSTRAINT = os.getenv("NERSC_CONSTRAINT", _DEFAULT_CONSTRAINT)
    _DEFAULT_QOS = os.getenv("NERSC_QOS", _DEFAULT_QOS)
    logger.info(
        "HPC MCP backend=%s host=%s cmd_timeout=%ss partition=%r constraint=%r",
        _BACKEND, _SSH_HOST or _DEFAULT_SYSTEM, _CMD_TIMEOUT, _DEFAULT_PARTITION, _DEFAULT_CONSTRAINT,
    )

    if args.http:
        mcp.run(transport="http", host="127.0.0.1", port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
