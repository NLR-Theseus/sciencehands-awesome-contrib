"""Local configuration checks and opt-in REAL authenticated MCP integration tests.

No HTTP transport, facility response, or authenticated operation is mocked.
Enable live tests with IRI_LIVE_TESTS=1 and IRI_LIVE_SECRETS_FILE=/absolute/path.
"""

from __future__ import annotations

import importlib.util
import os
import ssl
import sys
import unittest
from pathlib import Path
from unittest import mock

import certifi
from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from fastmcp.exceptions import ToolError
from pydantic import ValidationError

SERVER_PATH = Path(__file__).resolve().parents[1] / "mcp" / "iri" / "mcp_server.py"
spec = importlib.util.spec_from_file_location("iri_mcp_server_under_test", SERVER_PATH)
assert spec is not None and spec.loader is not None
server = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = server
spec.loader.exec_module(server)


class ConfigurationTests(unittest.TestCase):
    """Validate local configuration, NOT whether a credential authenticates."""

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {
            "CORPORATE_SSL_PATH": certifi.where(),
            "IRI_TOKEN_NERSC": "unused-local-validation-value",
            "NERSC_USERNAME": "testuser",
        }, clear=True))

    def test_all_three_variables_are_required(self):
        for key in server.REQUIRED_ENV:
            for value in (None, "", "   "):
                with self.subTest(key=key, value=value):
                    with mock.patch.dict(os.environ):
                        if value is None:
                            os.environ.pop(key)
                        else:
                            os.environ[key] = value
                        with self.assertRaisesRegex(ToolError, key):
                            server._validate_configuration()

    def test_all_missing_variables_are_reported_without_values(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ToolError) as caught:
                server._validate_configuration()
        for key in server.REQUIRED_ENV:
            self.assertIn(key, str(caught.exception))

    def test_present_settings_only_validate_configuration_not_authentication(self):
        server._validate_configuration()
        self.assertEqual(server._required_env("NERSC_USERNAME"), "testuser")

    def test_tls_verification_is_required_and_invalid_ca_fails(self):
        context = server._ssl_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        os.environ["CORPORATE_SSL_PATH"] = "/no/such/iri-test-ca.pem"
        with self.assertRaisesRegex(ToolError, "Cannot load TLS certificates"):
            server._ssl_context()
        os.environ.pop("CORPORATE_SSL_PATH")
        with self.assertRaisesRegex(ToolError, "CORPORATE_SSL_PATH"):
            server._ssl_context()

    def test_invalid_configuration_is_not_silently_defaulted(self):
        for value in ("0", "-1", "nan", "inf", "invalid"):
            os.environ["IRI_HTTP_TIMEOUT"] = value
            with self.assertRaisesRegex(ToolError, "positive, finite"):
                server._seconds("IRI_HTTP_TIMEOUT", 30)
        os.environ["IRI_FACILITY"] = "unknown"
        with self.assertRaisesRegex(ToolError, "Unknown IRI facility"):
            server._facility(None)
        for value in ("http://example.org/api/v1", "https://example.org/api/v3",
                      "https://example.org/api/v1?token=bad"):
            os.environ["IRI_NERSC_BASE_URL"] = value
            with self.assertRaisesRegex(ToolError, "HTTPS URL ending"):
                server._base_url("nersc")

    def test_job_options_validate_counts_paths_and_unknown_fields(self):
        defaults = {"account": "project", "queue": "regular",
                    "stdout_path": "/scratch/job.out", "stderr_path": "/scratch/job.err"}
        for overrides in ({"nodes": 0}, {"walltime_sec": 299}, {"gpu_cores_per_process": 0},
                          {"stdout_path": "relative"}, {"account": ""}, {"unexpected": True}):
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                server.JobOptions(**{**defaults, **overrides})


@unittest.skipUnless(os.getenv("IRI_LIVE_TESTS") == "1", "Set IRI_LIVE_TESTS=1 to test real credentials")
class LiveAuthenticationTests(unittest.IsolatedAsyncioTestCase):
    """Real subprocess -> secrets loading -> TLS -> facility authentication.

    These tests never submit jobs, cancel jobs, upload files, or write remotely.
    Explicit file reads create the facility's asynchronous read task.
    Failed authentication FAILS the test; it is never converted into a skip.
    """

    async def asyncSetUp(self):
        secrets_file = os.getenv("IRI_LIVE_SECRETS_FILE", "")
        if not secrets_file or not Path(secrets_file).expanduser().is_file():
            self.fail("Set IRI_LIVE_SECRETS_FILE to an existing secrets file; do not put tokens in test code.")
        self.facility = os.getenv("IRI_LIVE_FACILITY", "nersc")
        transport = StdioTransport(
            command=sys.executable,
            args=["-u", str(SERVER_PATH)],
            env={"SECRETS_FILE": str(Path(secrets_file).expanduser().resolve()),
                 "IRI_FACILITY": self.facility},
        )
        self.client = await self.enterAsyncContext(Client(transport))

    async def call(self, tool, **arguments):
        result = await self.client.call_tool(tool, {"facility": self.facility, **arguments}, raise_on_error=False)
        if result.is_error:
            messages = [block.text for block in result.content if hasattr(block, "text")]
            self.fail(f"{tool} failed against the real facility: {'; '.join(messages)}")
        return result.data

    async def test_real_authenticated_projects(self):
        projects = await self.call("iri_get_projects")
        self.assertIsInstance(projects, list)
        # Do not include private project/account metadata in failure output.
        self.assertTrue(all(isinstance(project, dict) and "id" in project for project in projects),
                        "Facility returned an invalid project list.")

    async def test_real_project_details_and_allocations(self):
        projects = await self.call("iri_get_projects")
        self.assertIsInstance(projects, list)
        if not projects:
            self.skipTest("Authentication succeeded, but this account has no projects to inspect.")
        project_id = projects[0]["id"]
        project = await self.call("iri_get_project", project_id=project_id)
        self.assertIsInstance(project, dict)
        self.assertTrue(project.get("id") == project_id, "Requested project ID did not match the response.")
        allocations = await self.call("iri_get_allocations", project_id=project_id)
        self.assertIsInstance(allocations, list)

    async def test_real_job_listing_and_status(self):
        resource_id = os.getenv("IRI_LIVE_COMPUTE_RESOURCE_ID")
        if not resource_id:
            self.skipTest("Set IRI_LIVE_COMPUTE_RESOURCE_ID to enable read-only job checks.")
        jobs = await self.call("iri_list_jobs", compute_resource_id=resource_id, limit=1)
        self.assertIsInstance(jobs, list)
        job_id = os.getenv("IRI_LIVE_JOB_ID") or (str(jobs[0]["id"]) if jobs else None)
        if job_id:
            status = await self.call("iri_status", compute_resource_id=resource_id, job_id=job_id)
            self.assertTrue(status.get("success"), "Job status request did not succeed.")
            self.assertTrue(isinstance(status.get("state"), str) and bool(status["state"]),
                            "No job state returned.")

    async def test_real_file_read(self):
        resource_id = os.getenv("IRI_LIVE_FILESYSTEM_RESOURCE_ID")
        path = os.getenv("IRI_LIVE_FILE_PATH")
        if not resource_id or not path:
            self.skipTest("Set IRI_LIVE_FILESYSTEM_RESOURCE_ID and IRI_LIVE_FILE_PATH to enable a remote read.")
        result = await self.call("iri_view_file", filesystem_resource_id=resource_id, path=path, size=32)
        self.assertIsInstance(result, dict)
        output = result.get("output")
        self.assertTrue(isinstance(output, dict) and isinstance(output.get("content"), str),
                        "File task did not return text content.")


if __name__ == "__main__":
    unittest.main()
