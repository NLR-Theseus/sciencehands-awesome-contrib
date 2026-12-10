"""Opt-in live launch-hpc-job test plus offline checks. See the repository README."""

from __future__ import annotations

import asyncio
import json
import math
import os
import platform
import shlex
import shutil
import signal
import tempfile
import unittest
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit


ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = ROOT / "tests" / "fixtures" / "mnist_gpu.py"
IDENTITY = "computational_scientist_agent"
CONTAINER_PACKAGE = Path("/workspace/sciencehands_overlay")
# Where ScienceHands mounts the checkout's thes_mcp/ beside the package overlay;
# {mcp_root} resolves to it.
CONTAINER_MCP = Path("/workspace/sciencehands_mcp_overlay")
SYSTEM_PROMPT = """You are a ScienceHands cosolver in a standalone HPC integration test.
{% include identity_class_prompt_filename %}
The human has authorized this test. There is no GitHub issue or team intake
workflow in this harness. All tools and skills from your identity remain available.
Use the installed launch-hpc-job skill and HPC MCP
tools to execute the user's task. Never read credentials or print the environment.
Only use the local workspace and the unique remote run directory for this test.
Do not modify the supplied training payload or fabricate results.
"""


def make_builder(workspace: Path):
    """Stage an isolated identity overlay; never install over a developer checkout."""
    import yaml
    from sciencehands.agents import ScienceHandsAgent

    host_root = workspace / "agent_package"
    prompts = host_root / "agents" / "prompts"
    shutil.copytree(Path(str(files("sciencehands"))) / "agents" / "prompts", prompts)
    role_prompts = prompts / "cosolver"
    (role_prompts / "hpc_test.aa.j2").write_text(SYSTEM_PROMPT, encoding="utf-8")
    team = ROOT / "agent_teams" / "default"
    source_config = team / "configs" / "computational_scientist.yaml"
    overlay = yaml.safe_load(source_config.read_text(encoding="utf-8"))
    if overlay["identity_class"] != IDENTITY:
        raise ValueError(f"Expected contributed identity {IDENTITY}")
    identity_prompt = role_prompts / overlay["prompt"]
    identity_prompt.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(team / overlay["prompt"], identity_prompt)
    for skill_dir in overlay["skills_dir"]:
        shutil.copytree(ROOT / skill_dir, host_root / skill_dir)
    manifest = yaml.safe_load((team / "team_config.yaml").read_text(encoding="utf-8"))
    for server in manifest["mcp_servers"]:
        shutil.copytree(
            ROOT / "mcp" / server["source"],
            workspace / "agent_thes_mcp" / server["target"],
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    shutil.copyfile(__file__, host_root / "hpc_test.py")
    config_dir = host_root / "agents" / "config" / "cosolver"
    config_dir.mkdir(parents=True)
    shutil.copyfile(source_config, config_dir / f"{IDENTITY}.yaml")
    config = {
        "role": "cosolver",
        "default": {"system_prompt": {"filename": "hpc_test.aa.j2"}},
    }
    (config_dir / "default.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return ScienceHandsAgent(
        role="cosolver",
        execution_environment="default",
        project_root=str(container_workspace(workspace)),
        host_root=host_root,
        docker_volume=str(CONTAINER_PACKAGE),
        identity_class=IDENTITY,
        identity="MNISTSmokeTest",
        agent_config=config,
    )


def container_workspace(workspace: Path) -> Path:
    return Path("/workspace/runs") / workspace.name


def docker_volumes(workspace: Path, secrets: Path, wrapper_dir: Path) -> list[str]:
    key = Path(os.environ["SFAPI_KEY_PATH"]).expanduser().resolve()
    if not key.exists():
        raise FileNotFoundError(f"Missing SFAPI key path: {key}")
    wrapper = wrapper_dir / "secrets.env"
    lines = [
        "source /run/secrets/host.env",
        "export SFAPI_KEY_PATH=/run/secrets/sfapi",
        "export HPC_BACKEND=sfapi",
        "export SFAPI_SYSTEM=perlmutter",
        "export NERSC_QOS=debug",
        "export NERSC_CONSTRAINT=gpu",
    ]
    if os.environ.get("NERSC_PARTITION") == "debug":
        lines.append('export NERSC_PARTITION=""')
    volumes = [
        f"{workspace}:{container_workspace(workspace)}",
        f"{workspace / 'agent_package'}:{CONTAINER_PACKAGE}",
        f"{workspace / 'agent_thes_mcp'}:{CONTAINER_MCP}:ro",
        f"{secrets}:/run/secrets/host.env:ro",
        f"{wrapper}:/run/secrets/secrets.env:ro",
        f"{key}:/run/secrets/sfapi:ro",
    ]
    ca = os.environ.get("CORPORATE_SSL_PATH")
    if ca:
        ca_path = Path(ca).expanduser().resolve()
        if not ca_path.is_file():
            raise FileNotFoundError(f"Missing corporate CA: {ca_path}")
        volumes.append(f"{ca_path}:/run/secrets/corporate-ca.pem:ro")
        lines.append("export CORPORATE_SSL_PATH=/run/secrets/corporate-ca.pem")
    wrapper.write_text("\n".join(lines) + "\n", encoding="utf-8")
    wrapper.chmod(0o600)
    return volumes


def docker_llm_url(url: str | None) -> str | None:
    if not url:
        return url
    parsed = urlsplit(url)
    if parsed.hostname in {"localhost", "127.0.0.1", "0.0.0.0"}:
        return urlunsplit(parsed._replace(
            netloc=parsed.netloc.replace(parsed.hostname, "host.docker.internal", 1)
        ))
    return url


def task_prompt(workspace: Path) -> str:
    return f"""Use launch-hpc-job to run the supplied mnist_gpu.py on Perlmutter.
Read the skill and its references before submitting. Resolve hpc_user_info first.
The MCP profile uses the GPU constraint and debug QoS; use its account verbatim.
Use a unique $SCRATCH/sciencehands-mnist/{workspace.name} directory.
Use ONE sbatch job, one node, one task, one GPU, four CPUs, and 00:05:00 walltime.
Never train locally or on a login node. Do not retry failed submissions/jobs.
Discover/load the site's PyTorch module (including torchvision).
Upload the supplied mnist_gpu.py WITHOUT editing it. Before submission, stage
MNIST on the login node with `python mnist_gpu.py --data-dir <remote-data-dir>
--download-only`; this only downloads data, it does not train.
Write job.sh with set -euo pipefail and explicit stdout/stderr paths.
In the job, use srun python mnist_gpu.py --data-dir <remote-data-dir>
--output <remote-run-dir>/metrics.json. Do not use --download-only in the job.
The payload trains a small CNN for 60-120 seconds and evaluates all 10,000 test images.
Submit with slurm_submit and record the ID immediately in manifest.json locally.
Poll with slurm_status, sleeping about 15 seconds between polls. If accounting
lags, inspect scontrol/sacct. Stay with the job until terminal; never finish at
"submitted". Stop after 20 minutes including queue time, cancel your job, and
report a failure. Never cancel other jobs.
On success require COMPLETED and ExitCode=0:0, not just an output file.
Use hpc_download_file to retrieve metrics.json, job.sh, mnist_gpu.py (as
submitted_mnist_gpu.py), stdout.log, and stderr.log into {workspace}/results/.
On failure retrieve available logs and report the actual error, not success.
Complete manifest.json with job_id, remote_dir, state, exit_code, and local paths.
In your final response include a standalone line MNIST_RESULT=<JSON object>
with job_id, test_error (fraction misclassified, NOT percent), and test_loss
copied exactly from metrics.json. Explain the test-set error percentage as well.
Do not write or modify downloaded metrics/logs locally. Do not read secrets.
"""


def check_metrics(metrics: dict, job_id: str) -> None:
    assert str(metrics["job_id"]) == job_id, "Metrics belong to a different job"
    assert metrics["device"].startswith("cuda"), "CPU training is not a pass"
    assert metrics["gpu_name"] and metrics["hostname"]
    assert metrics["train_examples"] == 60000
    assert metrics["test_examples"] == 10000
    assert metrics["epochs"] >= 2
    assert 60 <= metrics["training_seconds"] <= 120
    error, loss = metrics["test_error"], metrics["test_loss"]
    assert math.isfinite(error) and 0 <= error < 0.05, f"MNIST error too high: {error}"
    assert math.isfinite(loss) and loss > 0, f"Invalid test loss: {loss}"
    incorrect = metrics["test_incorrect"]
    assert type(incorrect) is int and 0 <= incorrect <= 10000
    assert math.isclose(error, incorrect / 10000, abs_tol=1e-12)


def observation_data(event: dict) -> dict | None:
    """Extract the structured JSON block from an SDK MCP observation."""
    for block in event.get("observation", {}).get("content", []):
        text = block.get("text", "").strip()
        if text.startswith("{"):
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                return data.get("data", data)
    return None


def check_accounting(text: str, job_id: str) -> None:
    rows = [line.strip().split("|") for line in text.splitlines()]
    row = next((row for row in rows if row[0] == job_id), None)
    assert row is not None, f"No accounting record for {job_id}"
    assert len(row) >= 5, f"Incomplete accounting record: {row}"
    assert row[1:3] == ["COMPLETED", "0:0"], row
    assert row[3] in {"debug", "gpu_debug"}, row
    allocated = dict(item.split("=", 1) for item in row[4].split(","))
    assert allocated.get("node") == "1", row
    # Perlmutter debug can grant an exclusive four-GPU node for a one-GPU request.
    assert allocated.get("gres/gpu") in {"1", "4"}, row


@contextmanager
def conversation_deadline():
    def expired(_signum, _frame):
        raise TimeoutError("HPC cosolver exceeded the 30-minute harness deadline")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(1800)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


async def inspect_jobs(mcp_config: dict, job_ids: set[str], output: Path, *, cancel: bool):
    from fastmcp import Client

    async with Client(mcp_config) as client:
        for job_id in sorted(job_ids):
            if not job_id.isdigit():
                raise ValueError(f"Invalid submitted job ID: {job_id!r}")
            if cancel:
                command = "squeue --me -h -o '%A'"
            else:
                command = (
                    f"sacct -X -n -P -j {job_id} "
                    "--format=JobIDRaw,State,ExitCode,QOS,AllocTRES"
                )
            # sacct can lag behind a terminal slurm_status result.
            for attempt in range(7):
                result = await client.call_tool("slurm_command", {"command": command})
                data = result.data
                if not isinstance(data, dict) or data.get("success") is not True:
                    raise RuntimeError(f"Slurm verification/cleanup failed: {data}")
                rows = [line.strip().split("|") for line in data["stdout"].splitlines()]
                row = next((row for row in rows if row[0] == job_id), None)
                if cancel or (row and len(row) >= 5 and row[1] not in {"PENDING", "RUNNING", "COMPLETING"}):
                    break
                if attempt < 6:
                    await asyncio.sleep(10)
            if cancel:
                if job_id in data["stdout"].split():
                    result = await client.call_tool(
                        "slurm_command", {"command": f"scancel {job_id}"}
                    )
                    if not isinstance(result.data, dict) or not result.data.get("success"):
                        raise RuntimeError(f"Failed to cancel test job {job_id}: {result.data}")
            else:
                (output / "accounting.txt").write_text(data["stdout"], encoding="utf-8")
                check_accounting(data["stdout"], job_id)


def inspect_jobs_in_docker(docker, workspace: Path, job_ids: set[str], *, cancel: bool) -> None:
    remote = container_workspace(workspace)
    code = (
        "import asyncio,json,sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(CONTAINER_PACKAGE)!r}); "
        "from hpc_test import inspect_jobs; "
        "asyncio.run(inspect_jobs(json.loads(Path(sys.argv[1]).read_text()), "
        "set(json.loads(sys.argv[2])), Path(sys.argv[3]), cancel=sys.argv[4]=='1'))"
    )
    result = docker.execute_command(shlex.join([
        "/agent-server/.venv/bin/python", "-c", code,
        str(remote / "mcp.json"), json.dumps(sorted(job_ids)), str(remote),
        "1" if cancel else "0",
    ]), timeout=180)
    if result.exit_code != 0 or result.timeout_occurred:
        raise RuntimeError(f"Docker Slurm verification/cleanup failed:\n{result.stdout}\n{result.stderr}")


@unittest.skipUnless(
    os.environ.get("RUN_HPC_MNIST") == "1",
    "Set RUN_HPC_MNIST=1 explicitly; this test spends LLM tokens and NERSC GPU time",
)
class HPCMNISTLiveTest(unittest.TestCase):
    def test_cosolver_trains_and_returns_mnist_error(self) -> None:
        from openhands.sdk import LLM, Conversation
        from openhands.workspace import DockerWorkspace
        from pydantic import SecretStr

        secrets = Path(os.environ.get(
            "HPC_MNIST_SECRETS", str(ROOT.parent / "sciencehands" / "secrets.env")
        )).expanduser().resolve()
        self.assertTrue(secrets.is_file(), f"Missing secrets file: {secrets}")
        for name in ("LLM_MODEL", "NERSC_ACCOUNT", "SFAPI_KEY_PATH", "SCIENCEHANDS_AGENT_SERVER_IMAGE"):
            self.assertTrue(os.environ.get(name), f"Source secrets.env and set {name}")
        artifact_root = Path(os.environ.get(
            "HPC_MNIST_OUTPUT_DIR", str(Path(tempfile.gettempdir()) / "sciencehands-hpc-tests")
        )).expanduser().resolve()
        artifact_root.mkdir(parents=True, exist_ok=True)
        workspace = Path(tempfile.mkdtemp(prefix="mnist-", dir=artifact_root))
        print(f"\nHPC MNIST artifacts (retained on failure): {workspace}", flush=True)
        shutil.copyfile(PAYLOAD, workspace / "mnist_gpu.py")
        (workspace / "results").mkdir()
        builder = make_builder(workspace)
        # Unlike build_mcp_config(), this is the path create() uses to merge identities.
        mcp_config = builder._build_mcp()
        self.assertEqual(set(mcp_config["mcpServers"]), {"hpc"})
        self.assertIn("launch-hpc-job", {skill.name for skill in builder._build_agent_context().skills})
        (workspace / "mcp.json").write_text(json.dumps(mcp_config), encoding="utf-8")
        events: list[dict] = []
        job_ids: set[str] = set()

        def capture(event) -> None:
            data = event.model_dump(mode="json")
            events.append(data)
            with (workspace / "events.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(data) + "\n")
            if data.get("tool_name", "").endswith("slurm_submit") and "observation" in data:
                result = observation_data(data)
                if result and result.get("success") and result.get("job_id"):
                    job_ids.add(str(result["job_id"]))

        api_key = os.environ.get("LLM_API_KEY")
        agent = builder.create(LLM(
            model=os.environ["LLM_MODEL"],
            api_key=SecretStr(api_key) if api_key else None,
            base_url=docker_llm_url(os.environ.get("LLM_BASE_URL")),
            timeout=120,
            num_retries=1,
        ))
        with (
            tempfile.TemporaryDirectory(prefix="mnist-secrets-") as tmp,
            DockerWorkspace(
                server_image=os.environ["SCIENCEHANDS_AGENT_SERVER_IMAGE"],
                platform="linux/arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "linux/amd64",
                working_dir=str(container_workspace(workspace)),
                volumes=docker_volumes(workspace, secrets, Path(tmp)),
                forward_env=["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
                             "AWS_DEFAULT_REGION", "AWS_REGION"],
                read_timeout=1800,
            ) as docker,
        ):
            try:
                conversation = Conversation(
                    agent=agent, workspace=docker, callbacks=[capture],
                    max_iteration_per_run=100,
                )
                try:
                    with conversation_deadline():
                        conversation.send_message(task_prompt(container_workspace(workspace)))
                        conversation.run()
                finally:
                    # Reconcile remote events before stopping the websocket callback.
                    for event in conversation.state.events:
                        if event.id not in {item["id"] for item in events}:
                            capture(event)
                    conversation.close()
                self.assertEqual(len(job_ids), 1, f"Expected exactly one successful submission: {job_ids}")
                inspect_jobs_in_docker(docker, workspace, job_ids, cancel=False)
            finally:
                if job_ids:
                    inspect_jobs_in_docker(docker, workspace, job_ids, cancel=True)

        self._verify_results(workspace, events, job_ids)

    def _verify_results(self, workspace: Path, events: list[dict], job_ids: set[str]) -> None:
        self.assertEqual(len(job_ids), 1, f"Expected exactly one successful submission: {job_ids}")
        job_id = next(iter(job_ids))
        check_accounting((workspace / "accounting.txt").read_text(encoding="utf-8"), job_id)
        successful_tools = {
            event["tool_name"]
            for event in events
            if "observation" in event
            and (observation_data(event) or {}).get("success")
        }
        # A single MCP server may expose bare names rather than hpc-prefixed names.
        for tool in ("hpc_user_info", "slurm_submit", "slurm_status"):
            self.assertTrue(
                {tool, f"hpc_{tool}"} & successful_tools, f"No successful {tool} call"
            )
        downloads = [
            observation_data(event)
            for event in events
            if event.get("tool_name", "").endswith("hpc_download_file")
            and "observation" in event
        ]
        downloaded = {
            workspace / Path(data["local_path"]).relative_to(container_workspace(workspace))
            for data in downloads if data and data.get("success")
        }
        results = workspace / "results"
        for name in ("metrics.json", "job.sh", "submitted_mnist_gpu.py", "stdout.log", "stderr.log"):
            path = results / name
            self.assertTrue(path.is_file(), f"Missing artifact: {path}")
            self.assertIn(path, downloaded, f"Not downloaded through HPC MCP: {path}")
        self.assertEqual((results / "submitted_mnist_gpu.py").read_bytes(), PAYLOAD.read_bytes())
        metrics = json.loads((results / "metrics.json").read_text(encoding="utf-8"))
        check_metrics(metrics, job_id)
        manifest = json.loads((workspace / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(str(manifest["job_id"]), job_id)
        self.assertEqual(manifest["state"], "COMPLETED")
        self.assertEqual(manifest["exit_code"], "0:0")
        replies = []
        for event in events:
            if event.get("tool_name") == "finish" and event.get("action"):
                replies.append(event["action"]["message"])
            elif event.get("source") == "agent" and "llm_message" in event:
                replies.append("\n".join(
                    block.get("text", "") for block in event["llm_message"]["content"]
                ))
        self.assertTrue(replies, "Agent did not return a final response")
        final = replies[-1]
        (workspace / "final_response.txt").write_text(final, encoding="utf-8")
        line = next((line for line in final.splitlines() if line.startswith("MNIST_RESULT=")), None)
        if line is None:
            self.fail(f"Final response omitted MNIST_RESULT: {final}")
        reported = json.loads(line.split("=", 1)[1])
        self.assertEqual(str(reported["job_id"]), job_id)
        for key in ("test_error", "test_loss"):
            self.assertEqual(reported[key], metrics[key], f"Agent reported incorrect {key}")
        (workspace / "verification.json").write_text(json.dumps({
            "passed": True, "job_id": job_id, "metrics": metrics,
        }, indent=2) + "\n", encoding="utf-8")
        print(f"\nPASS: job {job_id}; MNIST test error={metrics['test_error']:.2%}; "
              f"test loss={metrics['test_loss']:.6f}; artifacts={workspace}")


class HPCMNISTOfflineTests(unittest.TestCase):
    def test_metrics_require_real_cuda_training_and_valid_error(self) -> None:
        metrics = {
            "job_id": "123", "device": "cuda:0", "gpu_name": "A100", "hostname": "nid001",
            "train_examples": 60000, "test_examples": 10000, "epochs": 3,
            "training_seconds": 65, "test_incorrect": 150,
            "test_error": 0.015, "test_loss": 0.05,
        }
        check_metrics(metrics, "123")
        for key, value in (
            ("device", "cpu"), ("job_id", "456"), ("test_error", float("nan")),
            ("test_error", 0.05), ("test_loss", float("inf")), ("test_incorrect", 0),
            ("training_seconds", 2), ("training_seconds", 121), ("epochs", 0),
            ("test_examples", 100), ("train_examples", 100),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(AssertionError):
                check_metrics({**metrics, key: value}, "123")

    def test_observation_parses_bare_and_wrapped_results(self) -> None:
        data = {"success": True, "job_id": 123}
        for payload in (data, {"data": data}):
            event = {"observation": {"content": [
                {"text": "[Tool executed.]"}, {"text": json.dumps(payload)},
            ]}}
            self.assertEqual(observation_data(event), data)
        self.assertIsNone(observation_data({"action": {}}))
        self.assertIsNone(observation_data({"observation": {"content": [{"text": "{not JSON"}]}}))

    def test_accounting_rejects_failed_wrong_or_non_gpu_jobs(self) -> None:
        valid = "123|COMPLETED|0:0|debug|cpu=4,gres/gpu=1,node=1|\n"
        check_accounting(valid, "123")
        check_accounting(valid.replace("debug", "gpu_debug").replace("gpu=1", "gpu=4"), "123")
        for invalid in (
            "", valid.replace("123", "124"), valid.replace("COMPLETED", "TIMEOUT"),
            valid.replace("0:0", "1:0"), valid.replace("debug", "regular"),
            valid.replace("gpu=1", "gpu=8"), valid.replace("gres/gpu=1,", ""),
            valid.replace("node=1", "node=2"),
            "123|COMPLETED",
        ):
            with self.subTest(accounting=invalid), self.assertRaises(AssertionError):
                check_accounting(invalid, "123")

    def test_verification_and_cleanup_through_mcp(self) -> None:
        from fastmcp import Client, FastMCP

        server = FastMCP("offline-slurm")
        commands: list[str] = []

        @server.tool
        def slurm_command(command: str) -> dict:
            commands.append(command)
            if command.startswith("sacct "):
                stdout = "123|COMPLETED|0:0|debug|cpu=4,gres/gpu=1,node=1|\n"
            elif command.startswith("squeue "):
                stdout = "123\n999\n"
            elif command == "scancel 123":
                stdout = ""
            else:
                raise AssertionError(f"Unexpected command: {command}")
            return {"success": True, "stdout": stdout, "return_code": 0}

        async def exercise(output: Path) -> None:
            with patch("fastmcp.Client", return_value=Client(server)):
                await inspect_jobs({}, {"123"}, output, cancel=False)
            with patch("fastmcp.Client", return_value=Client(server)):
                await inspect_jobs({}, {"123"}, output, cancel=True)
            self.assertTrue((output / "accounting.txt").is_file())
            self.assertEqual(commands[-1], "scancel 123")
            self.assertNotIn("scancel 999", commands)

        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(exercise(Path(tmp)))

    def test_identity_skill_and_mcp_wiring_without_network(self) -> None:
        import yaml
        from jinja2 import Environment, FileSystemLoader
        from openhands.sdk import LLM
        from pydantic import SecretStr

        with tempfile.TemporaryDirectory() as tmp:
            builder = make_builder(Path(tmp))
            source_config = ROOT / "agent_teams/default/configs/computational_scientist.yaml"
            original = yaml.safe_load(source_config.read_text(encoding="utf-8"))
            self.assertEqual(builder.identity_overlay, original)
            self.assertEqual(
                (builder.host_root / f"agents/config/cosolver/{IDENTITY}.yaml").read_bytes(),
                source_config.read_bytes(),
            )
            self.assertEqual(builder.identity_class, IDENTITY)
            self.assertEqual(builder.role, "cosolver")
            self.assertEqual(builder.execution_environment, "default")
            self.assertEqual(
                {skill.name for skill in builder._build_agent_context().skills},
                {"launch-hpc-job", "pytorch-lightning"},
            )
            self.assertEqual(
                [tool.name for tool in builder._build_tools()],
                [tool["name"] for tool in original["openhands_tools"]],
            )
            prompt, kwargs = builder._build_prompt()
            prompt = prompt.replace(str(CONTAINER_PACKAGE), str(builder.host_root))
            kwargs = {
                key: value.replace(str(CONTAINER_PACKAGE), str(builder.host_root))
                if isinstance(value, str) else value for key, value in kwargs.items()
            }
            rendered = Environment(loader=FileSystemLoader("/")).get_template(
                prompt.lstrip("/")
            ).render(**kwargs)
            self.assertIn("Computational Scientist Agent", rendered)
            self.assertIn("launch-hpc-job", rendered)
            config = builder._build_mcp()
            self.assertEqual(set(config["mcpServers"]), {"hpc"})
            command = config["mcpServers"]["hpc"]["args"][-1]
            self.assertEqual(
                config["mcpServers"]["hpc"],
                {**original["hpc_docker"], "args": [
                    arg.replace("{mcp_root}", str(CONTAINER_MCP))
                    for arg in original["hpc_docker"]["args"]
                ]},
            )
            self.assertIn("/run/secrets/secrets.env", command)
            self.assertIn(str(CONTAINER_MCP / "third_party/hpc/mcp_server.py"), command)
            agent = builder.create(LLM(
                model="litellm_proxy/gpt-5-mini", api_key=SecretStr("offline-test-key")
            ))
            self.assertEqual(agent.mcp_config, config)
            self.assertEqual(
                {skill.name for skill in agent.agent_context.skills}, {"launch-hpc-job", "pytorch-lightning"}
            )

    def test_docker_mounts_preserve_secrets_and_map_host_paths(self) -> None:
        from dotenv import dotenv_values

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secrets = root / "host.env"
            secrets.write_text("export NERSC_PARTITION=debug\n", encoding="utf-8")
            key = root / "key"
            key.mkdir()
            with patch.dict(os.environ, {
                "SFAPI_KEY_PATH": str(key), "CORPORATE_SSL_PATH": "", "NERSC_PARTITION": "debug",
            }):
                volumes = docker_volumes(root, secrets, root)
            self.assertIn(f"{secrets}:/run/secrets/host.env:ro", volumes)
            self.assertIn(f"{key.resolve()}:/run/secrets/sfapi:ro", volumes)
            self.assertEqual(secrets.read_text(), "export NERSC_PARTITION=debug\n")
            self.assertIn("source /run/secrets/host.env", (root / "secrets.env").read_text())
            values = dotenv_values(root / "secrets.env")
            for name, value in {
                "HPC_BACKEND": "sfapi", "SFAPI_SYSTEM": "perlmutter",
                "NERSC_QOS": "debug", "NERSC_CONSTRAINT": "gpu", "NERSC_PARTITION": "",
            }.items():
                self.assertEqual(values[name], value)
            self.assertEqual(docker_llm_url("http://localhost:4000/v1"),
                             "http://host.docker.internal:4000/v1")
            self.assertEqual(docker_llm_url("https://proxy.example/v1"), "https://proxy.example/v1")


if __name__ == "__main__":
    unittest.main()
