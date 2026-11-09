"""Unit tests for the guard rails in mcp/hpc/mcp_server.py.

These exercise the pieces that need no cluster: the `find` refusal, the blank
Slurm defaults, the HPC_CMD_TIMEOUT override, and the `timeout --kill-after`
wrapper the SSH backend puts around every login-node command. paramiko is
imported lazily by the server, so a fake SSH client is enough here.
"""

from __future__ import annotations

import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = REPO_ROOT / "mcp" / "hpc" / "mcp_server.py"
_ENV_KEYS = ("NERSC_PARTITION", "NERSC_CONSTRAINT", "HPC_CMD_TIMEOUT", "HPC_BACKEND")


def _load_server(**env: str):
    scrubbed = {k: v for k, v in os.environ.items() if k not in _ENV_KEYS}
    with mock.patch.dict(os.environ, {**scrubbed, **env}, clear=True):
        spec = importlib.util.spec_from_file_location("hpc_mcp_server_under_test", SERVER_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class _FakeChannel:
    def recv_exit_status(self):
        return 0


class CorporateSSLTests(unittest.TestCase):
    def test_bundle_uses_private_temp_directory_with_read_only_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            public = root / "public.pem"
            corporate = root / "corporate.pem"
            public.write_text("public roots\n", encoding="utf-8")
            corporate.write_text("corporate roots\n", encoding="utf-8")
            original_write_text = Path.write_text

            def guarded_write_text(path, *args, **kwargs):
                if path.is_relative_to(source):
                    raise PermissionError(f"Read-only source directory: {path}")
                return original_write_text(path, *args, **kwargs)

            servers = [_load_server(), _load_server()]
            bundles = []
            with (
                mock.patch.dict(os.environ, {"CORPORATE_SSL_PATH": str(corporate)}),
                mock.patch("certifi.where", return_value=str(public)) as where,
                mock.patch.object(Path, "write_text", guarded_write_text),
            ):
                for server in servers:
                    server.parent_dir = source
                    where.return_value = str(public)
                    # Reset the shared certifi module between independent server launches.
                    server.certifi.where = where
                    server._setup_corporate_ssl()
                    self.addCleanup(server._ca_bundle_dir.cleanup)
                    bundle = Path(os.environ["SSL_CERT_FILE"])
                    bundles.append(bundle)
                    self.assertFalse(bundle.is_relative_to(source))
                    self.assertEqual(os.environ["REQUESTS_CA_BUNDLE"], str(bundle))
                    self.assertEqual(server.certifi.where(), str(bundle))
                    self.assertEqual(
                        bundle.read_text(encoding="utf-8"),
                        "public roots\n\ncorporate roots\n",
                    )
                self.assertNotEqual(bundles[0].parent, bundles[1].parent)
                self.assertTrue(all(bundle.is_file() for bundle in bundles))
                self.assertEqual(list(source.iterdir()), [])
                for server, bundle in zip(servers, bundles):
                    server._ca_bundle_dir.cleanup()
                    self.assertFalse(bundle.exists())

    def test_unset_or_missing_corporate_ca_does_not_change_trust_store(self):
        server = _load_server()
        with tempfile.TemporaryDirectory() as directory:
            for value in ("", str(Path(directory) / "missing.pem")):
                with (
                    self.subTest(value=value),
                    mock.patch.dict(os.environ, {"CORPORATE_SSL_PATH": value}),
                    mock.patch.object(server, "TemporaryDirectory") as temporary_directory,
                    mock.patch("certifi.where") as where,
                ):
                    before = dict(os.environ)
                    server._setup_corporate_ssl()
                    self.assertEqual(dict(os.environ), before)
                    temporary_directory.assert_not_called()
                    where.assert_not_called()


class _FakeStream(io.BytesIO):
    channel = _FakeChannel()


class _FakeSSHClient:
    def __init__(self):
        self.calls = []

    def exec_command(self, full, timeout=None):
        self.calls.append((full, timeout))
        return io.BytesIO(b""), _FakeStream(b"ok\n"), _FakeStream(b"")

    def close(self):
        pass


class FindRefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = _load_server()

    def test_rooted_find_is_refused(self):
        for command in (
            "find / -name blockMesh",
            "find ~ -name '*.foam'",
            "find ~/cases -name log.simpleFoam",
            "find $HOME -type d -name periodicHill",
            'find "$HOME" -name x',
            "find ${HOME}/x -name y",
            "cd /tmp; find / -maxdepth 2",
            "ls && find   /anvil/scratch -name '*.dat'",
            "find /anvil/scratch/x-rpathak -iname 'KKW_DNS*'",          # the #208 orphan: 3 components
            "find /home/x-rpathak/OpenFOAM-10 -name SpalartAllmaras.C",  # the 1h55m orphan: 3 components
        ):
            with self.subTest(command=command):
                reason = self.server._refuse_reason(command)
                self.assertIsNotNone(reason)
                self.assertIn("plan.environment.tools", reason)

    def test_bounded_find_and_lookalikes_are_allowed(self):
        for command in (
            "find . -name '*.dat'",
            "cd $SCRATCH/case && find . -name 'log.*'",
            "find postProcessing -type f",
            "find /anvil/scratch/x-rpathak/pehill_issue208_sa_calib -name verdict.json",   # study dir: 4 components
            "find /home/x-rpathak/OpenFOAM-10/src -name SpalartAllmaras.C",                # bounded source tree
            "find ~/OpenFOAM-10/src/TurbulenceModels -name '*.C'",                           # 3 under home
            "findmnt /",
            "ls /anvil/scratch/x; command -v blockMesh",
            "grep -r find src/",
            "squeue -u $USER",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.server._refuse_reason(command))

    def test_op_run_refuses_before_sending(self):
        import asyncio

        with mock.patch.object(self.server, "_ssh_client", side_effect=AssertionError("must not connect")):
            with self.assertRaises(RuntimeError) as context:
                asyncio.run(self.server._op_run("find / -name x", "anvil"))
        self.assertIn("plan.environment.tools", str(context.exception))


class DefaultsAndTimeoutTests(unittest.TestCase):
    def test_slurm_defaults_are_blank_and_timeout_is_300(self):
        server = _load_server()
        self.assertEqual(server._DEFAULT_PARTITION, "")
        self.assertEqual(server._DEFAULT_CONSTRAINT, "")
        self.assertEqual(server._CMD_TIMEOUT, 300)

    def test_env_overrides_still_apply(self):
        server = _load_server(NERSC_PARTITION="shared", NERSC_CONSTRAINT="cpu", HPC_CMD_TIMEOUT="42")
        self.assertEqual(server._DEFAULT_PARTITION, "shared")
        self.assertEqual(server._DEFAULT_CONSTRAINT, "cpu")
        self.assertEqual(server._CMD_TIMEOUT, 42)

    def test_non_integer_timeout_falls_back_to_default(self):
        server = _load_server(HPC_CMD_TIMEOUT="soon")
        self.assertEqual(server._CMD_TIMEOUT, 300)

    def test_ssh_command_is_wrapped_in_timeout_and_login_shell(self):
        server = _load_server()
        fake = _FakeSSHClient()
        with mock.patch.object(server, "_ssh_client", return_value=fake):
            out, err, rc = server._ssh_exec_sync("echo hi; sleep 1")
        self.assertEqual((out, err, rc), ("ok\n", "", 0))
        full, channel_timeout = fake.calls[0]
        self.assertEqual(full, "timeout --kill-after=10 300 bash -lc 'echo hi; sleep 1'")
        self.assertEqual(channel_timeout, 315)

    def test_explicit_timeout_is_honoured(self):
        server = _load_server(HPC_CMD_TIMEOUT="120")
        fake = _FakeSSHClient()
        with mock.patch.object(server, "_ssh_client", return_value=fake):
            server._ssh_exec_sync("squeue", timeout=30)
            server._ssh_exec_sync("sacct")
        self.assertTrue(fake.calls[0][0].startswith("timeout --kill-after=10 30 bash -lc "))
        self.assertTrue(fake.calls[1][0].startswith("timeout --kill-after=10 120 bash -lc "))


if __name__ == "__main__":
    unittest.main()
