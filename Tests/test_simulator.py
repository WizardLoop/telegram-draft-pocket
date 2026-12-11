"""Owned device lifecycle, startup evidence, and framebuffer prerequisites."""

import json
import copy
import hashlib
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import package
from simulator import SimulatorSession, select_simulator, _SimulatorCommandFailure


class SimulatorInventoryTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {"name": "iOS 27.0", "version": "27.0", "isAvailable": True,
                        "identifier": "com.apple.CoreSimulator.SimRuntime.iOS-27-0"}
        self.device = {"name": "iPhone 17", "identifier": "com.apple.CoreSimulator.SimDeviceType.iPhone-17"}
        self.runtimes = {"runtimes": [self.runtime]}
        self.devices = {"devicetypes": [self.device]}

    def select(self):
        return select_simulator(self.runtimes, self.devices, "iPhone 17", "27.0")

    def test_exact_available_selection_is_pure_and_preserves_older_minimal_inventory(self):
        original = copy.deepcopy((self.runtimes, self.devices))
        with mock.patch("simulator.subprocess.run") as execute:
            runtime, device = self.select()
        self.assertIs(runtime, self.runtime)
        self.assertIs(device, self.device)
        self.assertEqual((self.runtimes, self.devices), original)
        execute.assert_not_called()

    def test_only_another_available_ios_version_is_not_a_substitute(self):
        for change in ({"version": "27.2"}, {"isAvailable": False}, {"isAvailable": "true"},
                       {"name": "visionOS 27.0"}):
            with self.subTest(change=change):
                self.runtimes = {"runtimes": [{**self.runtime, **change}]}
                with self.assertRaisesRegex(package.PackageError, "unavailable or ambiguous"):
                    self.select()

    def test_missing_or_ambiguous_device_or_runtime_fails(self):
        cases = (([], [self.device]), ([self.runtime, dict(self.runtime)], [self.device]),
                 ([self.runtime], []), ([self.runtime], [self.device, dict(self.device)]),
                 ([self.runtime], [{**self.device, "name": "iPhone 18 Pro"}]))
        for runtimes, devices in cases:
            with self.subTest(runtimes=runtimes, devices=devices):
                self.runtimes, self.devices = {"runtimes": runtimes}, {"devicetypes": devices}
                with self.assertRaisesRegex(package.PackageError, "unavailable or ambiguous"):
                    self.select()

    def test_runtime_supported_device_identifier_must_match_exactly_once(self):
        self.runtime["supportedDeviceTypes"] = [dict(self.device)]
        self.assertEqual(self.select(), (self.runtime, self.device))
        for supported in ([], [{**self.device, "identifier": "other-device"}],
                          [dict(self.device), dict(self.device)]):
            with self.subTest(supported=supported):
                self.runtime["supportedDeviceTypes"] = supported
                with self.assertRaisesRegex(package.PackageError, "unsupported or ambiguous"):
                    self.select()

    def test_invalid_inventory_or_selected_identifier_is_not_an_availability_success(self):
        for payload in (None, [], {}, {"runtimes": None}, {"runtimes": [None]}):
            with self.subTest(payload=payload), self.assertRaises(package.PackageError):
                select_simulator(payload, self.devices, "iPhone 17", "27.0")
        for payload in (None, [], {}, {"devicetypes": "wrong"}, {"devicetypes": [17]}):
            with self.subTest(payload=payload), self.assertRaises(package.PackageError):
                select_simulator(self.runtimes, payload, "iPhone 17", "27.0")
        for target in (self.runtime, self.device):
            original = target["identifier"]
            for invalid in (None, "", 27):
                target["identifier"] = invalid
                with self.subTest(invalid=invalid), self.assertRaisesRegex(package.PackageError, "invalid identifier"):
                    self.select()
            target["identifier"] = original

    def test_invalid_supported_metadata_fails_instead_of_ignoring_it(self):
        for invalid in (None, {}, [None], [{}], [{"identifier": ""}]):
            self.runtime["supportedDeviceTypes"] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(package.PackageError, "invalid supported-device"):
                self.select()

    def test_invalid_requested_device_or_version_fails(self):
        for device, version in ((None, "27.0"), ("", "27.0"), ("iPhone 17", 27), ("iPhone 17", "latest")):
            with self.subTest(device=device, version=version), self.assertRaisesRegex(package.PackageError, "Invalid exact"):
                select_simulator(self.runtimes, self.devices, device, version)


class SimulatorSessionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.addCleanup(self.temporary.cleanup)
        self.session = SimulatorSession(self.root / "evidence")
        self.udid = "CA1C775E-9033-4666-9B09-1E195CA035B5"
        self.other = "FA1C775E-9033-4666-9B09-1E195CA035B5"
        self.state = "Shutdown"
        self.policy = None
        self.commands = []
        self.run = mock.patch("simulator.subprocess.run", side_effect=self.command).start()
        self.addCleanup(mock.patch.stopall)

    def command(self, command, **kwargs):
        self.commands.append(command)
        self.assertGreater(kwargs["timeout"], 0)
        self.assertLessEqual(kwargs["timeout"], 300)
        value, code = b"", 0
        if command[0] == "/usr/sbin/sysctl":
            value = b"hw.memsize: 15000000000\nvm.swapusage: total = 2M\n"
        elif command[0] == "/usr/bin/vm_stat":
            value = b"Pages free: 123\n"
        elif command[0] == "/bin/ps":
            self.assertEqual(command[-1], "pid=,ppid=,rss=,comm=")
            value = (b"123 1 123 /runtime/launchd_sim\n456 1 456 java\n"
                     b"457 1 456 bazel(checkout)\n458 1 456 bazel-9.2.0-dar\n"
                     b"459 1 456 /build/swift_worker\n460 1 456 /Xcode/com.apple.CoreSimulator.CoreSimulatorService\n"
                     b"789 1 789 /private/unrelated-app\n")
        elif command[:4] == ["xcrun", "simctl", "list", "runtimes"]:
            value = json.dumps({"runtimes": [{"name": "iOS 27.0", "version": "27.0", "isAvailable": True,
                                             "identifier": "com.apple.CoreSimulator.SimRuntime.iOS-27-0"}]}).encode()
        elif command[:4] == ["xcrun", "simctl", "list", "devicetypes"]:
            value = b'{"devicetypes":[{"name":"iPhone 17","identifier":"com.apple.CoreSimulator.SimDeviceType.iPhone-17"}]}'
        elif command[:4] == ["xcrun", "simctl", "list", "devices"]:
            devices = [{"udid": self.other, "state": "Booted", "name": "private unrelated device"}]
            if self.state is not None:
                devices.append({"udid": self.udid, "state": self.state, "name": "owned"})
            value = json.dumps({"devices": {"runtime": devices}}).encode()
        elif command[:3] == ["xcrun", "simctl", "create"]:
            value = (self.udid + "\n").encode()
        elif command[:3] == ["xcrun", "simctl", "boot"]:
            self.assertEqual(command[3], self.udid)
            self.state = "Booted"
        elif command[:3] == ["xcrun", "simctl", "shutdown"]:
            self.assertEqual(command[3], self.udid)
            self.state = "Shutdown"
        elif command[:3] == ["xcrun", "simctl", "delete"]:
            self.assertEqual(command[3], self.udid)
            self.state = None
        elif command[:3] == ["xcrun", "simctl", "io"]:
            Path(command[-1]).write_bytes(b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR"
                                        + (1206).to_bytes(4, "big") + (2622).to_bytes(4, "big"))
        elif command[0] == "ffmpeg":
            value = bytes(range(256))
        elif command[:2] == ["defaults", "read"]:
            value, code = ((b"none\n", 0) if self.policy == "none" else (b"does not exist\n", 1))
        elif command[:2] == ["defaults", "delete"]:
            self.policy = None
        elif command[:2] == ["defaults", "write"]:
            self.policy = "none"
        return subprocess.CompletedProcess(command, code, stdout=value)

    def test_lifecycle_mutates_only_created_uuid_and_health_omits_unrelated_names(self):
        self.session.create()
        self.session.boot()
        self.session.cleanup()
        self.assertIsNone(self.state)
        report = (self.session.artifacts / "simulator-lifecycle.json").read_text()
        self.assertIn('"Booted": 2', report)
        self.assertIn("launchd_sim", report)
        self.assertIn("bazel(checkout)", report)
        self.assertIn("bazel-9.2.0-dar", report)
        self.assertIn("swift_worker", report)
        self.assertIn("CoreSimulatorService", report)
        self.assertNotIn(self.other, report)
        self.assertNotIn("private unrelated", report)
        self.assertNotIn("unrelated-app", report)
        mutations = [command for command in self.commands if len(command) > 2 and command[2] in ("boot", "shutdown", "delete")]
        self.assertTrue(mutations)
        self.assertTrue(all(command[3] == self.udid for command in mutations))

    def test_unavailable_exact_runtime_never_creates_a_substitute(self):
        self.session.os_version = "27.2"
        with self.assertRaisesRegex(package.PackageError, "exact Simulator"):
            self.session.create()
        self.assertFalse(any(command[:3] == ["xcrun", "simctl", "create"] for command in self.commands))

    def test_create_reuses_compatibility_selector_before_any_device_mutation(self):
        def command(args, **kwargs):
            result = self.command(args, **kwargs)
            if args[:4] == ["xcrun", "simctl", "list", "runtimes"]:
                payload = json.loads(result.stdout)
                payload["runtimes"][0]["supportedDeviceTypes"] = []
                result.stdout = json.dumps(payload).encode()
            return result
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "unsupported or ambiguous"):
            self.session.create()
        self.assertFalse(any(command[:3] == ["xcrun", "simctl", "create"] for command in self.commands))

    def test_invalid_identity_data_is_a_package_error(self):
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "create"]:
                return subprocess.CompletedProcess(args, 0, stdout=b"not-a-uuid")
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "invalid identity"):
            self.session.create()
        self.assertIsNone(self.session.udid)
        self.assertFalse(self.session.ownership_released)
        with self.assertRaisesRegex(package.PackageError, "repeat a device creation attempt"):
            self.session.create()

    def test_ownership_release_requires_confirmed_delete_even_after_timeout(self):
        self.assertTrue(self.session.ownership_released)
        self.session.create()
        self.assertFalse(self.session.ownership_released)
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "delete"]:
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "delete exceeded"):
            self.session.cleanup()
        self.assertFalse(self.session.ownership_released)
        self.assertFalse(json.loads((self.session.artifacts / "simulator-lifecycle.json").read_text())["ownership_released"])
        self.run.side_effect = self.command
        self.session.cleanup()
        self.assertTrue(self.session.ownership_released)
        self.assertTrue(json.loads((self.session.artifacts / "simulator-lifecycle.json").read_text())["ownership_released"])

    def test_boot_attempt_blocks_later_server_release_even_if_startup_never_completes(self):
        self.session.create()
        with mock.patch.object(self.session, "health", side_effect=OSError("health unavailable")), \
                self.assertRaises(OSError):
            self.session.boot()
        self.run.reset_mock()
        with self.assertRaisesRegex(package.PackageError, "before any owned Simulator boot attempt"):
            self.session.release_build_server(self.root)
        self.run.assert_not_called()

    def test_boot_timeout_keeps_partial_log_and_can_still_cleanup(self):
        self.session.create()
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "bootstatus"]:
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], output=b"Waiting for SpringBoard\n")
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(_SimulatorCommandFailure, "bootstatus exceeded 300s") as failure:
            self.session.boot()
        self.assertEqual(failure.exception.phase, "bootstatus")
        phase = next(item for item in self.session.evidence["phases"] if item["name"] == "bootstatus")
        self.assertEqual(phase["status"], "timed_out")
        self.assertEqual((self.session.artifacts / phase["log"]).read_bytes(), b"Waiting for SpringBoard\n")
        self.session.cleanup()
        self.assertIsNone(self.state)

    def graphics_timeout(self, *, state="Booted", runtime=None, inventory=None, fail_query=False):
        """Exercise real phase dispatch/exception handling, without a Simulator."""
        self.session.label = "capture"
        self.session.create()
        self.commands.clear()
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "bootstatus"]:
                self.state = state
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], output=b"")
            if args[:4] == ["xcrun", "simctl", "list", "devices"] and kwargs["timeout"] == 30:
                self.commands.append(args)
                if fail_query:
                    raise subprocess.TimeoutExpired(args, kwargs["timeout"])
                value = ({"devices": {runtime or self.session.runtime: [
                    {"udid": self.udid, "state": state, "isAvailable": True},
                    {"udid": self.other, "state": "Booted", "isAvailable": True, "name": "private unrelated device"}]}}
                    if inventory is None else inventory)
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps(value).encode())
            return self.command(args, **kwargs)
        self.run.side_effect = command

    def test_graphics_bootstatus_timeout_requires_owned_booted_confirmation_and_real_pixels(self):
        self.graphics_timeout()
        self.session.boot_for_graphics()
        attempt = self.session.evidence["graphics_boot_attempts"][-1]
        self.assertEqual(attempt["status"], "awaiting_framebuffer")
        self.assertEqual(attempt["timeout_phase"], "bootstatus")
        self.assertEqual(attempt["owned_booted_confirmation"]["runtime"], self.session.runtime)
        self.assertNotIn("framebuffer", self.session.evidence)
        phase = next(p for p in self.session.evidence["phases"] if p["name"] == "bootstatus")
        self.assertEqual(phase["status"], "timed_out")
        self.assertEqual((self.session.artifacts / phase["log"]).read_bytes(), b"")
        self.session.probe_framebuffer()
        self.assertEqual(attempt["status"], "framebuffer_verified")
        self.assertEqual(self.session.evidence["framebuffer"]["decoded_gray_range"], 255)
        evidence = (self.session.artifacts / "simulator-lifecycle.json").read_text()
        self.assertNotIn(self.other, evidence)
        self.assertNotIn("private unrelated", evidence)
        self.session.cleanup()

    def test_display_preflight_normal_boot_still_requires_framebuffer_without_fallback(self):
        self.session = SimulatorSession(self.root / "normal-display", label="display-preflight")
        self.session.create()
        self.session.boot_for_graphics()
        attempt = self.session.evidence["graphics_boot_attempts"][-1]
        self.assertEqual((attempt["bootstatus"], attempt["status"]), ("passed", "awaiting_framebuffer"))
        self.assertFalse(any(p["name"] == "graphics-owned-state" for p in self.session.evidence["phases"]))
        self.session.probe_framebuffer()
        self.assertEqual(attempt["status"], "framebuffer_verified")
        self.session.cleanup()

    def test_graphics_timeout_rejects_booting_shutdown_foreign_or_unavailable_device(self):
        rt = "com.apple.CoreSimulator.SimRuntime.iOS-27-0"
        own = {"udid": self.udid, "state": "Booted", "isAvailable": True}
        payloads = [
            {"devices": {rt: [{**own, "state": "Booting"}]}},
            {"devices": {rt: [{**own, "state": "Shutdown"}]}},
            {"devices": {"wrong-runtime": [own]}},
            {"devices": {rt: [{**own, "udid": self.other}]}},
            {"devices": {rt: [{**own, "isAvailable": False}]}},
            {"devices": {rt: [own, own]}},
            {"devices": {rt: [own], "other-runtime": [own]}},
        ]
        for index, payload in enumerate(payloads):
            with self.subTest(payload=payload):
                self.session = SimulatorSession(self.root / f"reject-{index}", label="capture")
                self.run.side_effect = self.command
                self.graphics_timeout(inventory=payload)
                with self.assertRaisesRegex(package.PackageError, "unique exact owned"):
                    self.session.boot_for_graphics()
                self.assertEqual(self.session.evidence["graphics_boot_attempts"][-1]["status"], "failed")
                self.assertFalse(any(args[:3] == ["xcrun", "simctl", "io"] for args in self.commands))
                self.session.cleanup()

    def test_graphics_timeout_rejects_invalid_or_unconfirmed_inventory(self):
        for index, payload in enumerate(({}, [], {"devices": []}, {"devices": {"runtime": {}}},
                                          {"devices": {"runtime": [{"udid": "invalid"}]}},
                                          {"devices": {"runtime": [None]}})):
            with self.subTest(payload=payload):
                self.session = SimulatorSession(self.root / f"invalid-{index}", label="capture")
                self.run.side_effect = self.command
                self.graphics_timeout(inventory=payload)
                with self.assertRaisesRegex(package.PackageError, "invalid owned-device state"):
                    self.session.boot_for_graphics()
                self.session.cleanup()
        self.session = SimulatorSession(self.root / "unconfirmed", label="display-preflight")
        self.run.side_effect = self.command
        self.graphics_timeout(fail_query=True)
        with self.assertRaisesRegex(_SimulatorCommandFailure, "graphics-owned-state exceeded") as failure:
            self.session.boot_for_graphics()
        self.assertEqual(failure.exception.phase, "graphics-owned-state")
        self.assertNotIn("owned_booted_confirmation", self.session.evidence["graphics_boot_attempts"][-1])
        self.session.cleanup()

    def test_graphics_fallback_never_accepts_other_phase_nonzero_or_io_failure(self):
        self.session.label = "capture"
        self.session.create()
        cases = (("boot", _SimulatorCommandFailure("boot timed out", "timed_out", phase="boot")),
                 ("bootstatus", _SimulatorCommandFailure("nonzero", "command_failed", 2, phase="bootstatus")),
                 ("bootstatus", _SimulatorCommandFailure("missing identity", "timed_out")),
                 ("bootstatus", _SimulatorCommandFailure("wrong identity", "timed_out", phase="other")),
                 ("bootstatus", OSError("evidence disk unavailable")))
        for phase, error in cases:
            with self.subTest(phase=phase, error=error):
                observed = []
                def run(name, *args, **kwargs):
                    observed.append(name)
                    if name == phase:
                        raise error
                    return b""
                with mock.patch.object(self.session, "_run", side_effect=run), mock.patch.object(self.session, "health"), \
                        self.assertRaises(type(error)):
                    self.session.boot_for_graphics()
                self.assertNotIn("graphics-owned-state", observed)
        self.session.cleanup()

    def test_native_and_editor_boot_keep_strict_timeout_behavior(self):
        for label in ("native", "editor"):
            with self.subTest(label=label):
                self.session = SimulatorSession(self.root / label, label=label)
                self.run.side_effect = self.command
                self.session.create()
                self.commands.clear()
                with self.assertRaisesRegex(package.PackageError, "reserved for capture"):
                    self.session.boot_for_graphics()
                self.assertEqual(self.commands, [])
                def command(args, **kwargs):
                    if args[:3] == ["xcrun", "simctl", "bootstatus"]:
                        raise subprocess.TimeoutExpired(args, kwargs["timeout"])
                    return self.command(args, **kwargs)
                self.run.side_effect = command
                with self.assertRaisesRegex(_SimulatorCommandFailure, "bootstatus exceeded"):
                    self.session.boot()
                self.assertNotIn("graphics_boot_attempts", self.session.evidence)
                self.assertFalse(any(p["name"] == "graphics-owned-state" for p in self.session.evidence["phases"]))
                self.session.cleanup()

    def test_graphics_reboot_reuses_exact_readiness_but_still_refuses_blank_pixels(self):
        self.graphics_timeout()
        prior = self.run.side_effect
        def command(args, **kwargs):
            if args[-1].endswith("simulator-framebuffer.png"):
                Path(args[-1]).write_bytes(b"partial")
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            if args[0] == "ffmpeg":
                return subprocess.CompletedProcess(args, 0, stdout=bytes(256))
            return prior(args, **kwargs)
        self.run.side_effect = command
        self.session.boot_for_graphics()
        with self.assertRaisesRegex(package.PackageError, "undecodable or blank"):
            self.session.probe_framebuffer()
        attempts = self.session.evidence["graphics_boot_attempts"]
        self.assertEqual(len(attempts), 2)
        self.assertTrue(all(a["bootstatus"] == "timed_out" and a["status"] == "awaiting_framebuffer" for a in attempts))
        self.assertEqual(sum(args[:4] == ["xcrun", "simctl", "shutdown", self.udid] for args in self.commands), 1)
        self.assertNotIn("framebuffer", self.session.evidence)
        self.session.cleanup()

    def test_capture_setup_timeout_retains_failure_and_cleans_owned_device(self):
        self.session.create()
        self.session.boot()
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "status_bar"]:
                self.assertEqual(kwargs["timeout"], 60)
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], output=b"Waiting for SpringBoard service\n")
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "status-bar exceeded 60s"):
            self.session.set_capture_status_bar()
        phase = next(item for item in self.session.evidence["phases"] if item["name"] == "status-bar")
        self.assertEqual(phase["status"], "timed_out")
        self.assertIn(b"Waiting for SpringBoard", (self.session.artifacts / phase["log"]).read_bytes())
        self.session.cleanup()
        self.assertIsNone(self.state)

    def test_cosmetic_status_bar_attempt_records_success_without_claiming_framebuffer(self):
        self.session.create()
        result = self.session.attempt_capture_status_bar()
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["udid"], self.udid)
        self.assertEqual(result["command_phase"], "status-bar")
        self.assertEqual(self.session.evidence["capture_status_bar"], result)
        self.assertNotIn("framebuffer", self.session.evidence)

    def test_cosmetic_status_bar_command_failure_or_timeout_remains_explicit(self):
        self.session.create()
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                def command(args, **kwargs):
                    if args[:3] == ["xcrun", "simctl", "status_bar"]:
                        if timeout:
                            raise subprocess.TimeoutExpired(args, kwargs["timeout"], output=b"service busy")
                        return subprocess.CompletedProcess(args, 7, stdout=b"service unavailable")
                    return self.command(args, **kwargs)
                self.run.side_effect = command
                result = self.session.attempt_capture_status_bar()
                self.assertEqual(result["status"], "unavailable")
                self.assertEqual(result["reason"], "timed_out" if timeout else "command_failed")
                self.assertEqual(result.get("returncode"), None if timeout else 7)
                self.assertEqual(self.session.evidence["phases"][-1]["status"], "timed_out" if timeout else "failed")
                self.session.probe_framebuffer()
                self.assertEqual(self.session.evidence["framebuffer"]["decoded_gray_range"], 255)
                (self.session.artifacts / "simulator-framebuffer.png").unlink()

    def test_cosmetic_status_bar_never_swallows_ownership_or_evidence_errors(self):
        with self.assertRaisesRegex(package.PackageError, "No Simulator"):
            self.session.attempt_capture_status_bar()
        self.run.assert_not_called()
        self.session.create()
        with mock.patch.object(self.session, "_save", side_effect=OSError("evidence unavailable")), \
                self.assertRaisesRegex(OSError, "evidence unavailable"):
            self.session.attempt_capture_status_bar()
        with mock.patch.object(self.session, "set_capture_status_bar", side_effect=package.PackageError("invalid ownership")), \
                self.assertRaisesRegex(package.PackageError, "invalid ownership"):
            self.session.attempt_capture_status_bar()

    def test_cosmetic_status_bar_failed_command_with_log_write_failure_still_raises(self):
        self.session.create()
        self.run.side_effect = lambda args, **kwargs: subprocess.CompletedProcess(args, 7, stdout=b"busy")
        with mock.patch.object(Path, "write_bytes", side_effect=OSError("log unavailable")), \
                self.assertRaisesRegex(OSError, "log unavailable"):
            self.session.attempt_capture_status_bar()
        self.assertNotIn("capture_status_bar", self.session.evidence)

    def test_capture_appearance_uses_owned_uuid_and_preserves_exact_before_after_readbacks(self):
        self.session.create()
        self.session.boot()
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "ui"]:
                self.assertEqual(args[3], self.udid)
                self.assertEqual(kwargs["timeout"], 60)
                return subprocess.CompletedProcess(args, 0, stdout=b"dark\n" if len(args) == 5 else b"")
            return self.command(args, **kwargs)
        self.run.side_effect = command
        before = self.session.set_capture_appearance("dark")
        after = self.session.verify_capture_appearance("dark", "after-test")
        report = json.loads((self.session.artifacts / "simulator-lifecycle.json").read_text())
        self.assertEqual(report["capture_appearance_request"]["udid"], self.udid)
        self.assertEqual(report["capture_appearance_checks"], [before, after])
        self.assertEqual([check["phase"] for check in (before, after)], ["before-test", "after-test"])
        self.assertTrue(all(check["matched"] and check["observed"] == "dark" and check["udid"] == self.udid
                            for check in (before, after)))
        commands = [call.args[0] for call in self.run.call_args_list if call.args[0][:3] in
                    (["xcrun", "simctl", "help"], ["xcrun", "simctl", "ui"])]
        self.assertEqual(commands, [["xcrun", "simctl", "help", "ui"],
            ["xcrun", "simctl", "ui", self.udid, "appearance", "dark"],
            ["xcrun", "simctl", "ui", self.udid, "appearance"],
            ["xcrun", "simctl", "ui", self.udid, "appearance"]])

    def test_capture_appearance_mismatch_is_recorded_and_never_accepted(self):
        self.session.create()
        for output in (b"light\n", b"Dark\n", b"dark\nwarning\n", b"", b"unknown\n"):
            with self.subTest(output=output):
                self.run.return_value = subprocess.CompletedProcess([], 0, stdout=output)
                self.run.side_effect = None
                with self.assertRaisesRegex(package.PackageError, "does not exactly match dark"):
                    self.session.verify_capture_appearance("dark", "before-test")
                check = self.session.evidence["capture_appearance_checks"][-1]
                self.assertFalse(check["matched"])
                self.assertEqual(check["observed"], output.decode().strip())

    def test_capture_appearance_command_failure_or_timeout_keeps_evidence(self):
        self.session.create()
        for phase in ("appearance-set", "appearance-before-test", "appearance-after-test"):
            for timeout in (False, True):
                with self.subTest(phase=phase, timeout=timeout):
                    self.session.evidence["capture_appearance_checks"] = []
                    def command(args, **kwargs):
                        is_target = args[:3] == ["xcrun", "simctl", "ui"] and ((len(args) == 6) == (phase == "appearance-set"))
                        if is_target:
                            if timeout:
                                raise subprocess.TimeoutExpired(args, kwargs["timeout"], output=b"service busy")
                            return subprocess.CompletedProcess(args, 7, stdout=b"appearance unavailable")
                        return subprocess.CompletedProcess(args, 0, stdout=b"dark\n")
                    self.run.side_effect = command
                    with self.assertRaisesRegex(package.PackageError, "exceeded 60s" if timeout else "exited 7"):
                        if phase == "appearance-after-test":
                            self.session.verify_capture_appearance("dark", "after-test")
                        else:
                            self.session.set_capture_appearance("dark")
                    failed = self.session.evidence["phases"][-1]
                    self.assertEqual(failed["name"], phase)
                    self.assertEqual(failed["status"], "timed_out" if timeout else "failed")
                    self.assertTrue((self.session.artifacts / failed["log"]).is_file())
                    self.assertEqual(self.session.evidence["capture_appearance_checks"], [])

    def test_capture_appearance_cannot_address_unowned_device_or_invalid_setting(self):
        with self.assertRaises(package.PackageError):
            self.session.set_capture_appearance("dark")
        self.run.assert_not_called()
        self.session.create()
        self.run.reset_mock()
        for operation in (lambda: self.session.set_capture_appearance("automatic"),
                          lambda: self.session.verify_capture_appearance("dark", "../phase")):
            with self.assertRaises(package.PackageError):
                operation()
        self.run.assert_not_called()

    def test_cleanup_state_timeout_still_deletes_only_owned_device_and_reports_failure(self):
        self.session.create()
        self.state = "Booted"
        def command(args, **kwargs):
            if args[:4] == ["xcrun", "simctl", "list", "devices"] and kwargs["timeout"] == 60:
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "shutdown-state exceeded 60s"):
            self.session.cleanup()
        self.assertIsNone(self.state)
        self.assertTrue(self.session.ownership_released)
        deletes = [args for args in self.commands if args[:3] == ["xcrun", "simctl", "delete"]]
        self.assertEqual(deletes, [["xcrun", "simctl", "delete", self.udid]])

    def test_reset_of_already_shutdown_owned_device_still_boots(self):
        self.session.create()
        self.session.reset_after_failure()
        self.assertEqual(self.state, "Booted")
        self.assertFalse(any(command[:3] == ["xcrun", "simctl", "shutdown"] for command in self.commands))
        self.session.cleanup()

    def test_cleanup_delete_is_attempted_even_if_shutdown_fails(self):
        self.session.create()
        self.state = "Booted"
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "shutdown"]:
                return subprocess.CompletedProcess(args, 1, stdout=b"shutdown failure")
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "cleanup failed"):
            self.session.cleanup()
        self.assertIsNone(self.state)

    def test_cleanup_and_renderer_restore_survive_health_and_evidence_io_failure(self):
        self.session.create()
        self.state = "Booted"
        self.session._restore_renderer = True
        with mock.patch.object(self.session, "health", side_effect=OSError("health disk full")), \
                mock.patch.object(self.session, "_save", side_effect=OSError("lifecycle disk full")), \
                mock.patch.object(Path, "write_bytes", side_effect=OSError("log disk full")), \
                self.assertRaisesRegex(package.PackageError, "cleanup failed") as failure:
            self.session.cleanup()
        self.assertIsNone(self.state)
        self.assertEqual(self.policy, "none")
        self.assertFalse(self.session._restore_renderer)
        self.assertIn("health disk full", str(failure.exception))
        self.assertIn("lifecycle disk full", str(failure.exception))
        self.assertIn("log disk full", str(failure.exception))
        self.assertTrue(any(command[:3] == ["xcrun", "simctl", "shutdown"] for command in self.commands))
        self.assertTrue(any(command[:3] == ["xcrun", "simctl", "delete"] for command in self.commands))

    def test_disabled_renderer_on_local_host_is_not_changed(self):
        self.session.create()
        self.policy = "none"
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}), self.assertRaisesRegex(package.PackageError, "no local host preference"):
            self.session.prepare_framebuffer()
        self.assertEqual(self.policy, "none")
        self.assertFalse(any(command[:2] == ["defaults", "delete"] for command in self.commands))
        self.session.cleanup()

    def test_hosted_renderer_override_is_scoped_and_restored_during_cleanup(self):
        self.session.create()
        self.policy = "none"
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_TEMP": str(self.root)}):
            self.session.prepare_framebuffer()
        self.assertIsNone(self.policy)
        self.session.cleanup()
        self.assertEqual(self.policy, "none")

    def test_framebuffer_timeout_reboots_only_owned_device_and_requires_fresh_pixels(self):
        self.session.create()
        self.session.boot()
        def command(args, **kwargs):
            if args[-1].endswith("simulator-framebuffer.png"):
                Path(args[-1]).write_bytes(b"partial")
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            return self.command(args, **kwargs)
        self.run.side_effect = command
        image = self.session.probe_framebuffer()
        self.assertEqual(image.name, "simulator-framebuffer-after-reboot.png")
        self.assertEqual((image.parent / "simulator-framebuffer.png").read_bytes(), b"partial")
        self.assertEqual(sum(c[:4] == ["xcrun", "simctl", "shutdown", self.udid] for c in self.commands), 1)
        self.assertEqual(self.session.evidence["framebuffer"]["file"], image.name)
        self.session.cleanup()

    def test_second_screenshot_timeout_fails_without_third_attempt(self):
        self.session.create()
        self.session.boot()
        shots = []
        def command(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "io"]:
                shots.append(args[3])
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "framebuffer-after-reboot exceeded"):
            self.session.probe_framebuffer()
        self.assertEqual(shots, [self.udid, self.udid])
        self.assertNotIn("framebuffer", self.session.evidence)
        self.session.cleanup()

    def test_framebuffer_requires_decoded_nonblank_pixels(self):
        self.session.create()
        self.session.probe_framebuffer()
        self.assertEqual(self.session.evidence["framebuffer"]["decoded_gray_range"], 255)
        (self.session.artifacts / "simulator-framebuffer.png").unlink()
        def command(args, **kwargs):
            if args[0] == "ffmpeg":
                return subprocess.CompletedProcess(args, 0, stdout=bytes(256))
            return self.command(args, **kwargs)
        self.run.side_effect = command
        with self.assertRaisesRegex(package.PackageError, "undecodable or blank"):
            self.session.probe_framebuffer()
        self.session.cleanup()


class HostedBuildServerTests(unittest.TestCase):
    def create_alias(self, alias, physical):
        if os.name == "nt":
            self.unmocked_run([self.powershell, "-NoProfile", "-NonInteractive", "-Command",
                "New-Item -ItemType Junction -Path $env:DRAFT_TEST_ALIAS -Target $env:DRAFT_TEST_PHYSICAL | Out-Null"],
                env={**self.unmocked_environment, "DRAFT_TEST_ALIAS": str(alias), "DRAFT_TEST_PHYSICAL": str(physical)},
                check=True, capture_output=True)
        else:
            alias.symlink_to(physical, target_is_directory=True)

    def setUp(self):
        self.unmocked_run = subprocess.run
        self.unmocked_environment = dict(os.environ)
        self.powershell = shutil.which("powershell") if os.name == "nt" else None
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.checkout = self.root / "checkout"
        self.checkout.mkdir()
        self.base = self.root / "bazel-output-base"
        self.outputs = self.base / "execroot/_main/bazel-out"
        self.outputs.mkdir(parents=True)
        self.alias = self.checkout / "bazel-out"
        self.create_alias(self.alias, self.outputs)
        self.binary = self.checkout / "build-input/bazel-9.2.0-darwin-arm64"
        self.binary.parent.mkdir()
        self.binary.write_bytes(b"synthetic pinned Bazel executable; never run")
        self.pin = "9.2.0:" + hashlib.sha256(self.binary.read_bytes()).hexdigest()
        (self.checkout / "versions.json").write_text(json.dumps({"bazel": self.pin}))
        self.package_root = self.root / "package"
        (self.package_root / "Integration").mkdir(parents=True)
        (self.package_root / "Integration/BASE.json").write_text(json.dumps({"versions": {"bazel": self.pin}}))
        self.output_file = self.outputs / "preserved-output"
        self.output_file.write_bytes(b"compiled artifact")
        self.session = SimulatorSession(self.root / "evidence")
        self.calls = []
        self.workspace = self.checkout
        self.reported_base = self.base
        self.info_code = self.shutdown_code = 0
        self.shutdown_timeout = False
        self.device_inventory = None
        self.environment = mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true",
            "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_TEMP": str(self.root)}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.root_patch = mock.patch.object(package, "ROOT", self.package_root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.run = mock.patch("simulator.subprocess.run", side_effect=self.command)
        self.run.start()
        self.addCleanup(self.run.stop)
        self.health = mock.patch.object(self.session, "health", side_effect=lambda name: self.calls.append(name))
        self.health.start()
        self.addCleanup(self.health.stop)

    def command(self, command, **kwargs):
        self.calls.append(command)
        if command[:4] == ["xcrun", "simctl", "list", "devices"]:
            self.assertEqual(kwargs["timeout"], 30)
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps(self.device_inventory).encode())
        self.assertEqual(Path(command[0]), self.binary)
        self.assertEqual(kwargs["cwd"], self.checkout)
        self.assertIn("--noblock_for_lock", command)
        self.assertLessEqual(kwargs["timeout"], 60)
        if "info" in command:
            self.assertEqual(command[-2:], ["workspace", "output_base"])
            output = f"workspace: {self.workspace}\noutput_base: {self.reported_base}\n".encode()
            return subprocess.CompletedProcess(command, self.info_code, stdout=output)
        self.assertEqual(command[-1], "shutdown")
        self.assertIn("--output_base=" + str(self.base), command)
        if self.shutdown_timeout:
            raise subprocess.TimeoutExpired(command, kwargs["timeout"], output=b"partial shutdown\n")
        return subprocess.CompletedProcess(command, self.shutdown_code, stdout=b"shutdown result\n")

    def test_verified_server_shutdown_retains_artifacts_and_measures_before_after(self):
        self.session.release_build_server(self.checkout)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.calls[0][-3:], ["info", "workspace", "output_base"])
        self.assertEqual(self.calls[1], "before-build-server-release")
        self.assertEqual(self.calls[2][-1], "shutdown")
        self.assertEqual(self.calls[3], "after-build-server-release")
        self.assertEqual(self.output_file.read_bytes(), b"compiled artifact")
        self.assertEqual(self.session.evidence["build_server_release"]["status"], "passed")
        self.assertIsNone(self.session.udid)

    def own_unbooted_device(self):
        self.session.udid = "CA1C775E-9033-4666-9B09-1E195CA035B5"
        self.session.runtime = "com.apple.CoreSimulator.SimRuntime.iOS-27-0"
        self.session._creation_attempted = self.session._owned = True
        self.device_inventory = {"devices": {self.session.runtime: [
            {"udid": self.session.udid, "state": "Shutdown"}]}}

    def test_verified_owned_shutdown_device_allows_server_release_before_boot(self):
        self.own_unbooted_device()
        self.session.release_build_server(self.checkout)
        record = self.session.evidence["build_server_release"]
        self.assertEqual(record["status"], "passed")
        self.assertEqual(record["owned_state"], "Shutdown")
        self.assertEqual(record["owned_udid"], self.session.udid)
        self.assertEqual(self.calls[0][:4], ["xcrun", "simctl", "list", "devices"])
        self.assertEqual(self.calls[1][-3:], ["info", "workspace", "output_base"])
        self.assertFalse(self.session.ownership_released)
        self.assertFalse(self.session._boot_attempted)

    def test_nonshutdown_foreign_missing_duplicate_or_invalid_device_prevents_bazel(self):
        self.own_unbooted_device()
        item = {"udid": self.session.udid, "state": "Shutdown"}
        inventories = [{"devices": {self.session.runtime: [{**item, "state": state}]}}
                       for state in ("Booted", "Creating", None)]
        inventories += [{"devices": {"wrong-runtime": [item]}},
                        {"devices": {self.session.runtime: [{**item, "udid": "FA1C775E-9033-4666-9B09-1E195CA035B5"}]}},
                        {"devices": {self.session.runtime: [item, item]}},
                        {"devices": []}]
        for inventory in inventories:
            with self.subTest(inventory=inventory):
                self.calls.clear()
                self.device_inventory = inventory
                with self.assertRaises(package.PackageError):
                    self.session.release_build_server(self.checkout)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.calls[0][:4], ["xcrun", "simctl", "list", "devices"])

    def test_unowned_or_previously_booted_device_is_rejected_before_queries(self):
        self.own_unbooted_device()
        self.session._owned = False
        with self.assertRaisesRegex(package.PackageError, "No Simulator"):
            self.session.release_build_server(self.checkout)
        self.session._owned = True
        self.session._boot_attempted = True
        with self.assertRaisesRegex(package.PackageError, "before any owned Simulator boot attempt"):
            self.session.release_build_server(self.checkout)
        self.assertEqual(self.calls, [])

    def test_local_or_self_hosted_server_is_never_touched(self):
        for environment in ({"GITHUB_ACTIONS": "false"}, {"RUNNER_ENVIRONMENT": "self-hosted"}):
            with self.subTest(environment=environment), mock.patch.dict(os.environ, environment):
                self.session.release_build_server(self.checkout)
                self.assertEqual(self.session.evidence["build_server_release"]["status"], "skipped")
        self.assertEqual(self.calls, [])

    def test_system_temp_prefix_alias_resolves_to_the_same_workspace_and_output_base(self):
        # Models Darwin /var -> /private/var: only the physical identities are
        # compared, while the caller, RUNNER_TEMP and Bazel may use either prefix.
        with tempfile.TemporaryDirectory() as temporary:
            alias = Path(temporary).resolve() / "var"
            self.create_alias(alias, self.root)
            self.workspace = alias / "checkout"
            self.reported_base = alias / self.base.name
            with mock.patch.dict(os.environ, {"RUNNER_TEMP": str(alias)}):
                self.session.release_build_server(alias / "checkout")
        self.assertEqual(self.session.evidence["build_server_release"]["status"], "passed")
        self.assertEqual(self.calls[2][-2], "--output_base=" + str(self.base))

    def test_wrong_workspace_output_base_and_missing_identity_prevent_shutdown(self):
        other = self.root / "other"
        other.mkdir()
        for workspace, base in ((other, self.base), (self.checkout, other), (self.checkout, self.root / "missing")):
            self.workspace, self.reported_base = workspace, base
            with self.subTest(workspace=workspace, base=base), self.assertRaises(package.PackageError):
                self.session.release_build_server(self.checkout)
        self.assertFalse(any(isinstance(call, list) and call[-1] == "shutdown" for call in self.calls))

    def test_checkout_and_artifacts_must_both_stay_inside_runner_temp(self):
        for path in (self.checkout, self.session.artifacts):
            with self.subTest(temporary=path), mock.patch.dict(os.environ, {"RUNNER_TEMP": str(path)}), \
                    self.assertRaisesRegex(package.PackageError, "inside RUNNER_TEMP"):
                self.session.release_build_server(self.checkout)
        self.assertEqual(self.calls, [])

    def test_changed_binary_is_not_executed(self):
        self.binary.write_bytes(b"untrusted replacement")
        with self.assertRaisesRegex(package.PackageError, "pinned SHA-256"):
            self.session.release_build_server(self.checkout)
        self.assertEqual(self.calls, [])

    def test_busy_server_is_refused_without_shutdown_or_retry(self):
        self.info_code = 9
        with self.assertRaisesRegex(package.PackageError, "bazel-identity exited 9"):
            self.session.release_build_server(self.checkout)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.session.evidence["build_server_release"]["status"], "failed")

    def test_failed_or_timed_out_shutdown_keeps_failure_and_after_health(self):
        for timeout in (False, True):
            self.shutdown_code, self.shutdown_timeout = 9, timeout
            with self.subTest(timeout=timeout), self.assertRaises(package.PackageError):
                self.session.release_build_server(self.checkout)
            self.assertEqual(self.calls[-1], "after-build-server-release")
            self.assertEqual(self.session.evidence["build_server_release"]["status"], "failed")
            self.assertEqual(self.output_file.read_bytes(), b"compiled artifact")


if __name__ == "__main__":
    unittest.main()
