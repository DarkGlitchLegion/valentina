import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.tools.adapters import LocalToolService
from src.tools.catalog import ToolCatalog, ToolRecord


def record(name, path, capabilities=(), integration="detected-only", version=None):
    return ToolRecord(
        tool_id=f"{name}-test", name=name, path=str(path) if path else None,
        category="test", description="test utility",
        availability="available" if path else "missing", configuration_status="unknown",
        version=version, package=None, capabilities=tuple(capabilities),
        integration_status=integration if path else "unavailable",
        integration_method=integration, required_permissions=(),
        risk_class="read-only" if integration != "detected-only" else "not-executable",
        confirmation_required=False, timeout_seconds=2, output_limit_bytes=512,
    )


class ToolCatalogTests(unittest.TestCase):
    def test_discovery_is_shallow_and_unknown_tool_stays_unintegrated(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            binary = root / "mystery-tool"
            binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            binary.chmod(0o700)
            nested = root / "nested"
            nested.mkdir()
            hidden = nested / "nested-tool"
            hidden.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            hidden.chmod(0o700)
            catalog = ToolCatalog(root / "cache" / "tools.json", path_value=temp)
            with patch.object(ToolCatalog, "_pacman_owner", return_value=None), patch.object(
                ToolCatalog, "_safe_version", return_value=None
            ):
                catalog.refresh()
            found = catalog.find("mystery-tool")
            self.assertIsNotNone(found)
            self.assertEqual(found.integration_status, "detected-only")
            self.assertEqual(found.capabilities, ())
            self.assertIsNone(catalog.find("nested-tool"))
            self.assertTrue((root / "cache" / "tools.json").exists())
            if os.name == "posix":
                self.assertEqual((root / "cache").stat().st_mode & 0o777, 0o700)
                self.assertEqual((root / "cache" / "tools.json").stat().st_mode & 0o777, 0o600)

    def test_known_missing_tools_remain_searchable_by_reviewed_capability(self):
        with tempfile.TemporaryDirectory() as temp:
            catalog = ToolCatalog(Path(temp) / "tools.json", path_value="")
            with patch.object(ToolCatalog, "_pacman_owner", return_value=None):
                catalog.refresh()
            nmap = catalog.find("nmap")
            self.assertEqual(nmap.availability, "missing")
            self.assertTrue(nmap.confirmation_required)
            self.assertTrue(catalog.search("network.port_discovery"))

    def test_custom_directory_is_discovered_one_level_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            custom = root / "custom"
            custom.mkdir()
            binary = custom / "custom-tool"
            binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            binary.chmod(0o700)
            nested = custom / "nested"
            nested.mkdir()
            deeper = nested / "deeper-tool"
            deeper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            deeper.chmod(0o700)
            catalog = ToolCatalog(root / "tools.json", custom_paths=(custom,), path_value="")
            with patch.object(ToolCatalog, "_pacman_owner", return_value=None), patch.object(
                ToolCatalog, "_safe_version", return_value=None
            ):
                catalog.refresh()
            self.assertEqual(catalog.find("custom-tool").path, str(binary))
            self.assertIsNone(catalog.find("deeper-tool"))

    def test_only_allowlisted_names_receive_version_probes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            known = root / "python"
            known.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            known.chmod(0o700)
            unknown = root / "mystery"
            unknown.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            unknown.chmod(0o700)
            catalog = ToolCatalog(root / "tools.json", path_value=temp)
            with patch.object(ToolCatalog, "_pacman_owner", return_value=None), patch(
                "src.tools.catalog.subprocess.run", return_value=SimpleNamespace(
                    returncode=0, stdout="Python 3.12", stderr=""
                )
            ) as probe:
                catalog.refresh()
            probed_names = [Path(call.args[0][0]).name for call in probe.call_args_list]
            self.assertEqual(probed_names, ["python"])


class AdapterTests(unittest.TestCase):
    def make_service(self, base_url="https://api.example.test", allow_external=False, workdirs=()):
        settings = SimpleNamespace(
            tool_catalog_path=Path("/tmp/unused-tool-catalog.json"),
            tool_custom_paths=(), tool_approved_workdirs=workdirs,
            tool_allow_external_results=allow_external, base_url=base_url,
            tool_timeout_seconds=2, tool_output_limit_bytes=512, tool_max_operations=2,
        )
        service = LocalToolService(settings)
        return service

    def test_remote_endpoint_gets_catalog_search_only_by_default(self):
        service = self.make_service()
        definitions = service.definitions("show system information")
        self.assertEqual([item["function"]["name"] for item in definitions], ["search_local_tools"])
        self.assertIn("Blocked", service.execute("get_system_info", {"section": "cpu"}))

    def test_loopback_endpoint_exposes_only_prompt_matched_read_only_operations(self):
        service = self.make_service("http://127.0.0.1:11434/v1")
        service.catalog.records = {
            "git": record("git", "/usr/bin/git", ("git.repository_status",), "native"),
            "python": record("python", "/usr/bin/python", ("development.runtime_info",), "metadata", "Python 3"),
        }
        service.workspaces = ()
        names = {item["function"]["name"] for item in service.definitions("show python version")}
        self.assertIn("get_runtime_version", names)
        self.assertNotIn("get_git_status", names)
        self.assertNotIn("get_docker_status", names)

    def test_git_arguments_are_fixed_and_workspace_is_selected_from_allowlist(self):
        with tempfile.TemporaryDirectory() as temp:
            service = self.make_service("http://localhost:8000", workdirs=(Path(temp),))
            service.catalog.records = {"git": record("git", "/usr/bin/git", ("git.repository_status",), "native")}
            with patch.object(service, "_run", return_value="Operation status: completed.\n## main") as run:
                result = service.execute("get_git_status", {"workspace": "workspace_1"})
            self.assertIn("## main", result)
            argv, cwd, _ = run.call_args.args
            self.assertEqual(argv[1:], ("-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-C", temp, "status", "--short", "--branch", "--no-optional-locks"))
            self.assertEqual(cwd, Path(temp))
            self.assertEqual(run.call_args.kwargs["extra_env"]["GIT_OPTIONAL_LOCKS"], "0")
            self.assertIn("Unavailable", service.execute("get_git_status", {"workspace": "../../etc"}))

    def test_unknown_operation_and_injection_arguments_are_rejected(self):
        service = self.make_service("http://localhost")
        with patch("src.tools.adapters.subprocess.Popen") as popen:
            self.assertIn("not registered", service.execute("run_command", {"command": "id"}))
            self.assertIn("Rejected", service.execute("get_system_info", {"section": "cpu; id"}))
            self.assertFalse(popen.called)

    @unittest.skipUnless(os.name == "posix", "mock executable uses a POSIX shebang")
    def test_process_runner_enforces_output_limit_timeout_cancellation_and_redaction(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            service = self.make_service("http://localhost")
            service.output_limit_bytes = 512
            noisy = root / "noisy"
            noisy.write_text(f"#!{sys.executable}\nprint('API_KEY=example-secret')\nprint('x' * 2048)\n", encoding="utf-8")
            noisy.chmod(0o700)
            result = service._run((str(noisy),), None)
            self.assertIn("output limit reached", result)
            self.assertNotIn("example-secret", result)
            self.assertLessEqual(len(result.encode()), 512)

            sleeper = root / "sleeper"
            sleeper.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(5)\n", encoding="utf-8")
            sleeper.chmod(0o700)
            service.timeout_seconds = 1
            self.assertIn("timed out", service._run((str(sleeper),), None))

            service.timeout_seconds = 5
            cancellation = threading.Event()
            timer = threading.Timer(0.15, cancellation.set)
            timer.start()
            try:
                self.assertIn("cancelled", service._run((str(sleeper),), None, cancellation))
            finally:
                timer.cancel()


if __name__ == "__main__":
    unittest.main()
