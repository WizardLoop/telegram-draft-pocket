"""Own one fresh Simulator, bound its lifecycle, and preserve startup evidence."""

import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid

import package


class _SimulatorCommandFailure(package.PackageError):
    """A completed nonzero command or bounded timeout, not an ownership/IO error."""

    def __init__(self, message, reason, returncode=None, *, phase=None):
        super().__init__(message)
        self.reason, self.returncode = reason, returncode
        self.phase = phase


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def select_simulator(runtime_info, device_info, device_type, os_version):
    """Select the exact compatible inventory entries without creating a device."""
    if (not isinstance(device_type, str) or not device_type.strip()
            or not isinstance(os_version, str) or not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", os_version)):
        raise package.PackageError("Invalid exact Simulator device/runtime request")
    if (not isinstance(runtime_info, dict) or not isinstance(runtime_info.get("runtimes"), list)
            or not isinstance(device_info, dict) or not isinstance(device_info.get("devicetypes"), list)):
        raise package.PackageError("Simulator inventory has invalid runtime/device containers")
    runtimes, devices = runtime_info["runtimes"], device_info["devicetypes"]
    if any(not isinstance(item, dict) for item in runtimes + devices):
        raise package.PackageError("Simulator inventory contains an invalid runtime/device entry")
    matches = [item for item in runtimes if item.get("isAvailable") is True
               and item.get("version") == os_version and isinstance(item.get("name"), str)
               and item["name"].startswith("iOS ")]
    types = [item for item in devices if item.get("name") == device_type]
    if len(matches) != 1 or len(types) != 1:
        raise package.PackageError("The exact Simulator device/runtime is unavailable or ambiguous")
    runtime, device = matches[0], types[0]
    if any(not isinstance(item.get("identifier"), str) or not item["identifier"].strip()
           for item in (runtime, device)):
        raise package.PackageError("Selected Simulator runtime/device has an invalid identifier")
    if "supportedDeviceTypes" in runtime:
        supported = runtime["supportedDeviceTypes"]
        if (not isinstance(supported, list) or any(not isinstance(item, dict)
                or not isinstance(item.get("identifier"), str) or not item["identifier"].strip()
                for item in supported)):
            raise package.PackageError("Selected Simulator runtime has invalid supported-device metadata")
        if sum(item["identifier"] == device["identifier"] for item in supported) != 1:
            raise package.PackageError("The exact Simulator device is unsupported or ambiguous for the selected runtime")
    return runtime, device


def wait_for_recorder(recorder, log_path, timeout=30):
    """Require the native ready message, including output without a newline."""
    deadline = time.monotonic() + timeout
    while True:
        code = recorder.poll()
        if code is not None:
            raise package.PackageError(f"Simulator recorder exited {code} before readiness; see capture-recorder.log")
        with log_path.open("rb") as log:
            output = log.read(1024 * 1024)
        if b"Recording started" in output:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise package.PackageError("Simulator recording did not report ready; XCTest was not started")
        time.sleep(min(0.1, remaining))


class SimulatorSession:
    def __init__(self, artifacts, device_type="iPhone 17", os_version="27.0", label="native", boot_timeout=300):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", label):
            raise package.PackageError("Invalid owned Simulator label")
        if type(boot_timeout) is not int or not 30 <= boot_timeout <= 300:
            raise package.PackageError("Simulator boot timeout must be an integer from 30 to 300 seconds")
        self.boot_timeout = boot_timeout
        self.artifacts = Path(artifacts).resolve()
        self.artifacts.mkdir(parents=True, exist_ok=True)
        self.device_type, self.os_version, self.label = device_type, os_version, label
        self.udid, self.runtime = None, None
        self._owned = False
        self._creation_attempted = False
        self._delete_confirmed = False
        self._boot_attempted = False
        self._graphics_boot = False
        self._restore_renderer = False
        self._cleanup_evidence_errors = []
        self.evidence = {"schema_version": 1, "label": label, "device_type": device_type,
                         "os_version": os_version, "created_utc": utc_now(), "phases": [], "health": []}

    @property
    def ownership_released(self):
        """No device creation was attempted, or our exact device was deleted.

        A failed create without a returned UUID is deliberately unconfirmed.
        This concerns device ownership; other cleanup errors still propagate.
        """
        return not self._owned and (self._delete_confirmed
            or (not self._creation_attempted and self.udid is None))

    def _save(self):
        self.evidence["ownership_released"] = self.ownership_released
        self.evidence["boot_attempted"] = self._boot_attempted
        (self.artifacts / "simulator-lifecycle.json").write_text(
            json.dumps(self.evidence, indent=2) + "\n", encoding="utf-8")

    def _persist_command_evidence(self, action, name, cleanup):
        try:
            action()
        except OSError as error:
            if not cleanup:
                raise
            self._cleanup_evidence_errors.append(f"{name} evidence: {error}")

    def _run(self, name, command, timeout=30, *, public_output=True, allowed_codes=(0,), cleanup=False, cwd=None):
        phase = {"name": name, "started_utc": utc_now(), "timeout_seconds": timeout, "status": "running"}
        self.evidence["phases"].append(phase)
        self._persist_command_evidence(self._save, name, cleanup)
        started = time.monotonic()
        output = b""
        try:
            result = subprocess.run([str(arg) for arg in command], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=timeout, check=False, cwd=cwd)
            output = result.stdout or b""
            phase["returncode"] = result.returncode
            if result.returncode not in allowed_codes:
                raise _SimulatorCommandFailure(
                    f"Simulator {name} exited {result.returncode}; see its phase log", "command_failed", result.returncode,
                    phase=name)
            phase["status"] = "passed"
            return output
        except subprocess.TimeoutExpired as error:
            output = error.output or b""
            phase["status"] = "timed_out"
            raise _SimulatorCommandFailure(
                f"Simulator {name} exceeded {timeout}s; see its phase log", "timed_out", phase=name) from None
        except (package.PackageError, OSError):
            phase["status"] = "failed"
            raise
        finally:
            phase["finished_utc"] = utc_now()
            phase["elapsed_seconds"] = round(time.monotonic() - started, 3)
            phase["output_bytes"] = len(output)
            if public_output:
                filename = f"simulator-{len(self.evidence['phases']):02d}-{name}.log"
                # Commands have no account/configuration arguments. Keep output bounded.
                self._persist_command_evidence(lambda: (self.artifacts / filename).write_bytes(output[:256 * 1024]), name, cleanup)
                phase["log"] = filename
                phase["output_truncated"] = len(output) > 256 * 1024
            self._persist_command_evidence(self._save, name, cleanup)

    def health(self, name):
        snapshot = {"name": name, "utc": utc_now(), "owned_udid": self.udid,
                    "disk_free_bytes": shutil.disk_usage(self.artifacts).free}
        for key, command in (("memory", ["/usr/sbin/sysctl", "hw.memsize", "vm.swapusage"]),
                             ("vm_stat", ["/usr/bin/vm_stat"]),
                             ("processes", ["/bin/ps", "-ww", "-axo", "pid=,ppid=,rss=,comm="])):
            try:
                output = self._run("health-" + key, command, timeout=10, public_output=False).decode("utf-8", errors="replace")
                if key == "processes":
                    # Never record argv/environment or unrelated process names.
                    output = "\n".join(line for line in output.splitlines()
                        if len(line.split(None, 3)) == 4 and re.search(
                            r"(?:CoreSimulator|Simulator\.app)(?:[./]|$)|"
                            r"(?:^|/)(?:launchd_sim|simctl|java|swift_worker|swiftc|swift-frontend|"
                            r"bazel(?:-[0-9][\w.-]*|\([^\r\n]*\))?)(?:$)",
                            line.split(None, 3)[3]))
                snapshot[key] = output[:32 * 1024]
            except (package.PackageError, OSError) as error:
                snapshot[key + "_error"] = str(error)
        try:
            devices = json.loads(self._run("health-devices", ["xcrun", "simctl", "list", "devices", "--json"],
                                           timeout=15, public_output=False))["devices"]
            states = {}
            for device_list in devices.values():
                for device in device_list:
                    state = device.get("state", "Unknown")
                    states[state] = states.get(state, 0) + 1
                    if device.get("udid", "").upper() == self.udid:
                        snapshot["owned_state"] = state
            snapshot["device_state_counts"] = states
        except (package.PackageError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            snapshot["device_state_error"] = str(error)
        self.evidence["health"].append(snapshot)
        self._save()

    def release_build_server(self, checkout):
        """Release only this hosted task's verified Bazel server before OS boot.

        Shutdown preserves on-disk build outputs/cache. Local and self-hosted
        workflows keep their server; no process discovery or global kill is used.
        """
        if self._boot_attempted:
            raise package.PackageError("Release the build server before any owned Simulator boot attempt")
        owned_state = None
        if self._creation_attempted or self._owned or self.udid is not None:
            self._require_owned()
            try:
                devices = json.loads(self._run("build-release-device-state",
                    ["xcrun", "simctl", "list", "devices", "--json"], timeout=30, public_output=False))["devices"]
                owned = [(runtime, item) for runtime, items in devices.items() for item in items
                         if item.get("udid", "").upper() == self.udid]
                if (len(owned) != 1 or owned[0][0] != self.runtime
                        or owned[0][1].get("state") != "Shutdown"):
                    raise package.PackageError("Build-server release requires the exact owned Simulator in Shutdown state")
                owned_state = "Shutdown"
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                raise package.PackageError("Build-server release received invalid owned-device state") from error
        record = {"status": "checking", "started_utc": utc_now()}
        if owned_state is not None:
            record.update(owned_udid=self.udid, owned_state=owned_state)
        self.evidence["build_server_release"] = record
        if (os.environ.get("GITHUB_ACTIONS") != "true"
                or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
            record.update(status="skipped", reason="not_github_hosted")
            self._save()
            return
        try:
            runner_temp = os.environ.get("RUNNER_TEMP")
            if not runner_temp or not Path(runner_temp).is_absolute():
                raise package.PackageError("Hosted build-server release requires absolute RUNNER_TEMP")
            temporary = Path(runner_temp).resolve(strict=True)
            checkout = Path(checkout).resolve(strict=True)
            if any(path == temporary or not path.is_relative_to(temporary)
                   for path in (checkout, self.artifacts)):
                raise package.PackageError("Build-server checkout and artifacts must be inside RUNNER_TEMP")
            # Make.BazelLocation derives this exact filename from versions.json;
            # require the independently pinned package version and file bytes.
            pin = package.load_json(package.ROOT / "Integration/BASE.json")["versions"]["bazel"]
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+:[0-9a-f]{64}", pin):
                raise package.PackageError("Invalid pinned Bazel version/hash")
            if package.load_json(checkout / "versions.json").get("bazel") != pin:
                raise package.PackageError("Checkout Bazel version differs from the package pin")
            version, expected_hash = pin.split(":")
            binary = package.bounded(checkout, f"build-input/bazel-{version}-darwin-arm64")
            hasher = hashlib.sha256()
            with binary.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    hasher.update(block)
            if hasher.hexdigest() != expected_hash:
                raise package.PackageError("Build-server Bazel binary differs from the pinned SHA-256")
            # Query the same workspace/startup configuration as make_command.
            # A busy server returns 9 instead of waiting or interrupting work.
            info = self._run("bazel-identity", [binary, "--noblock_for_lock", "info",
                "workspace", "output_base"], timeout=30, public_output=False, cwd=checkout).decode("utf-8")
            fields = {}
            for line in info.splitlines():
                key, separator, value = line.partition(": ")
                if separator and key in ("workspace", "output_base"):
                    if key in fields or not Path(value).is_absolute():
                        raise package.PackageError("Ambiguous Bazel server identity")
                    fields[key] = Path(value).resolve(strict=True)
            if set(fields) != {"workspace", "output_base"} or fields["workspace"] != checkout:
                raise package.PackageError("Bazel server belongs to a different or unknown workspace")
            # Cross-check the real outputs from the completed build, without a
            # glob, stale archive fallback, or selecting another workspace.
            expected_outputs = fields["output_base"] / "execroot/_main/bazel-out"
            outputs = (checkout / "bazel-out").resolve(strict=True)
            if outputs != expected_outputs or expected_outputs.resolve(strict=True) != expected_outputs:
                raise package.PackageError("Bazel output base does not own this checkout's built outputs")
            record.update(binary=binary.name, binary_sha256=expected_hash,
                          workspace=str(checkout), output_base=str(fields["output_base"]))
            self.health("before-build-server-release")
            try:
                self._run("bazel-shutdown", [binary, "--noblock_for_lock",
                    "--output_base=" + str(fields["output_base"]), "shutdown"], timeout=60, cwd=checkout)
            finally:
                self.health("after-build-server-release")
            record["status"] = "passed"
        except (package.PackageError, OSError, ValueError, KeyError, TypeError) as error:
            record.update(status="failed", error=str(error))
            if isinstance(error, package.PackageError):
                raise
            raise package.PackageError("Hosted build-server release failed: " + str(error)) from error
        finally:
            record["finished_utc"] = utc_now()
            self._save()

    def create(self):
        try:
            return self._create()
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise package.PackageError("Simulator discovery/create returned invalid identity data") from error

    def _create(self):
        if self._creation_attempted or self._owned or self.udid is not None:
            raise package.PackageError("SimulatorSession cannot repeat a device creation attempt")
        runtime_info = json.loads(self._run("runtimes", ["xcrun", "simctl", "list", "runtimes", "--json"]))
        device_info = json.loads(self._run("device-types", ["xcrun", "simctl", "list", "devicetypes", "--json"]))
        runtime, device = select_simulator(runtime_info, device_info, self.device_type, self.os_version)
        self.runtime = runtime["identifier"]
        self._creation_attempted = True
        result = self._run("create", ["xcrun", "simctl", "create", "Draft Pocket " + self.label + " " + str(uuid.uuid4()),
                                      device["identifier"], self.runtime]).decode().strip()
        self.udid = str(uuid.UUID(result)).upper()
        self._owned = True
        self.evidence.update({"udid": self.udid, "runtime": self.runtime})
        self._save()
        return self.udid

    def _require_owned(self):
        if not self._owned or not self.udid:
            raise package.PackageError("No Simulator created by this session is owned")

    def prepare_framebuffer(self):
        self._require_owned()
        policy = self._run("renderer-policy", ["defaults", "read", "com.apple.CoreSimulator",
            "FramebufferServerRendererPolicy"], timeout=10, allowed_codes=(0, 1)).decode("utf-8", errors="replace").strip()
        self.evidence["framebuffer_policy"] = policy if policy == "none" else "not_disabled_or_unset"
        if policy == "none":
            runner_temp = os.environ.get("RUNNER_TEMP")
            hosted = (os.environ.get("GITHUB_ACTIONS") == "true"
                      and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
                      and runner_temp and self.artifacts.is_relative_to(Path(runner_temp).resolve()))
            if not hosted:
                raise package.PackageError("Framebuffer rendering is disabled; no local host preference was changed")
            # Apple documents 'none' as disabling screenshots/recording. Restore
            # this exact prior value after using the ephemeral hosted runner.
            self._restore_renderer = True
            self._run("enable-renderer", ["defaults", "delete", "com.apple.CoreSimulator", "FramebufferServerRendererPolicy"], timeout=10)
        self._save()

    def boot(self):
        self._graphics_boot = False
        self._boot()

    def boot_for_graphics(self):
        """Allow a timed-out bootstatus only to advance to real pixel checks.

        This path is reserved for the two graphics lanes. It does not establish
        XCTest/OS readiness for native or editor tests, nor prove a display works.
        """
        if self.label not in ("capture", "display-preflight"):
            raise package.PackageError("Graphics boot is reserved for capture and display-preflight sessions")
        self._graphics_boot = True
        self._boot(graphics=True)

    def _confirm_graphics_booted(self):
        self._require_owned()
        payload = self._run("graphics-owned-state", ["xcrun", "simctl", "list", "devices", "--json"],
                            timeout=30, public_output=False)
        try:
            if len(payload) > 4 * 1024 ** 2:
                raise ValueError("Inventory exceeds its parsing bound")
            devices = json.loads(payload)["devices"]
            if not isinstance(devices, dict) or not devices:
                raise ValueError("Invalid devices container")
            matches = []
            for runtime, items in devices.items():
                if not isinstance(runtime, str) or not isinstance(items, list):
                    raise ValueError("Invalid runtime device list")
                for item in items:
                    if not isinstance(item, dict) or not isinstance(item.get("udid"), str):
                        raise ValueError("Invalid device identity")
                    if str(uuid.UUID(item["udid"])).upper() == self.udid:
                        matches.append((runtime, item))
            if (len(matches) != 1 or matches[0][0] != self.runtime
                    or matches[0][1].get("state") != "Booted" or matches[0][1].get("isAvailable") is not True):
                raise package.PackageError("Graphics readiness requires the unique exact owned runtime/UUID in available Booted state")
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise package.PackageError("Graphics readiness received invalid owned-device state") from error
        return {"udid": self.udid, "runtime": self.runtime, "state": "Booted", "isAvailable": True,
                "command_phase": "graphics-owned-state", "verified_utc": utc_now()}

    def _boot(self, *, graphics=False):
        self._require_owned()
        self._boot_attempted = True
        attempt = None
        if graphics:
            attempt = {"udid": self.udid, "runtime": self.runtime, "started_utc": utc_now(), "status": "starting"}
            self.evidence.setdefault("graphics_boot_attempts", []).append(attempt)
        self.health("before-boot")
        try:
            self._run("boot", ["xcrun", "simctl", "boot", self.udid], timeout=30)
            # Separate OS startup from XCTest's execution budget; this replaces
            # the old unbounded bootstatus call, not the recorder's ready guard.
            try:
                self._run("bootstatus", ["xcrun", "simctl", "bootstatus", self.udid, "-b"], timeout=self.boot_timeout)
            except _SimulatorCommandFailure as error:
                if not graphics or error.phase != "bootstatus" or error.reason != "timed_out":
                    raise
                attempt.update(bootstatus="timed_out", timeout_phase=error.phase)
                self._save()
                attempt["owned_booted_confirmation"] = self._confirm_graphics_booted()
                print("Simulator bootstatus timed out, but the exact owned device is Booted. Requiring decoded framebuffer and recorder proof.", flush=True)
            if attempt is not None:
                attempt.setdefault("bootstatus", "passed")
                attempt["status"] = "awaiting_framebuffer"
        except (package.PackageError, OSError) as error:
            if attempt is not None:
                attempt.update(status="failed", error=str(error))
            raise
        finally:
            if attempt is not None:
                attempt["finished_utc"] = utc_now()
            self.health("after-boot")

    def probe_framebuffer(self):
        self._require_owned()
        destination = self.artifacts / "simulator-framebuffer.png"
        if destination.exists():
            raise package.PackageError("Framebuffer probe needs a fresh output")
        def screenshot(name, path):
            self._run(name, ["xcrun", "simctl", "io", self.udid, "screenshot", "--type=png", path], timeout=30)
        try:
            screenshot("framebuffer", destination)
        except _SimulatorCommandFailure as error:
            if error.phase != "framebuffer" or error.reason != "timed_out":
                raise
            # bootstatus can succeed while simctl io is unresponsive. One reboot
            # of this same fresh device is safe before recording or UI actions.
            # Never accept a partial file from the timed-out simctl process.
            destination = self.artifacts / "simulator-framebuffer-after-reboot.png"
            if destination.exists():
                raise package.PackageError("Recovery framebuffer needs a fresh output")
            print("Simulator screenshot timed out. Rebooting the owned device once before capture.", flush=True)
            self.health("framebuffer-timeout-before-reboot")
            if self._graphics_boot:
                self._shutdown("reset-shutdown")
                self.boot_for_graphics()
            else:
                self.reset_after_failure()
            screenshot("framebuffer-after-reboot", destination)
        if not destination.is_file() or not 24 <= destination.stat().st_size <= 32 * 1024 ** 2:
            raise package.PackageError("Simulator did not produce a bounded framebuffer PNG")
        with destination.open("rb") as stream:
            header = stream.read(24)
        if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            raise package.PackageError("Simulator framebuffer has no valid PNG header")
        width, height = int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")
        if not 100 <= width <= 10000 or not 100 <= height <= 10000:
            raise package.PackageError("Simulator framebuffer dimensions are invalid")
        pixels = self._run("framebuffer-decode", ["ffmpeg", "-v", "error", "-i", destination,
            "-frames:v", "1", "-vf", "scale=16:16", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"],
            timeout=30, public_output=False)
        if len(pixels) != 256 or max(pixels) - min(pixels) < 8:
            raise package.PackageError("Simulator framebuffer is undecodable or blank after boot")
        self.evidence["framebuffer"] = {"file": destination.name, "width": width, "height": height,
            "decoded_gray_range": max(pixels) - min(pixels),
            "sha256": package.digest(destination.read_bytes()), "observed_utc": utc_now()}
        if self._graphics_boot:
            attempt = self.evidence["graphics_boot_attempts"][-1]
            if attempt.get("status") != "awaiting_framebuffer":
                raise package.PackageError("Graphics framebuffer has no completed owned boot attempt")
            attempt.update(status="framebuffer_verified", framebuffer_file=destination.name,
                           framebuffer_sha256=self.evidence["framebuffer"]["sha256"], framebuffer_utc=utc_now())
        self._save()
        return destination

    def set_capture_status_bar(self):
        self._require_owned()
        self._run("status-bar", ["xcrun", "simctl", "status_bar", self.udid, "override",
            "--time", "9:41", "--batteryState", "charged", "--batteryLevel", "100"], timeout=60)

    def attempt_capture_status_bar(self):
        """Try cosmetic overrides; a real framebuffer probe is still required."""
        self._require_owned()
        result = {"status": "applied", "udid": self.udid,
                  "requested": {"time": "9:41", "battery_state": "charged", "battery_level": 100}}
        try:
            self.set_capture_status_bar()
        except _SimulatorCommandFailure as error:
            result.update(status="unavailable", reason=error.reason)
            if error.returncode is not None:
                result["returncode"] = error.returncode
        result.update(utc=utc_now(), command_phase="status-bar")
        self.evidence["capture_status_bar"] = result
        self._save()
        return result

    def set_capture_appearance(self, appearance):
        self._require_owned()
        if appearance not in ("light", "dark"):
            raise package.PackageError("Unsupported capture appearance")
        self.evidence["capture_appearance_request"] = {"requested": appearance, "udid": self.udid, "utc": utc_now()}
        self._save()
        self._run("appearance-help", ["xcrun", "simctl", "help", "ui"], timeout=30)
        self._run("appearance-set", ["xcrun", "simctl", "ui", self.udid, "appearance", appearance], timeout=60)
        return self.verify_capture_appearance(appearance, "before-test")

    def verify_capture_appearance(self, expected, phase):
        self._require_owned()
        if expected not in ("light", "dark") or phase not in ("before-test", "after-test"):
            raise package.PackageError("Unsupported capture appearance verification")
        observed = self._run("appearance-" + phase,
            ["xcrun", "simctl", "ui", self.udid, "appearance"], timeout=60).decode("utf-8").strip()
        check = {"phase": phase, "requested": expected, "observed": observed[:256],
                 "utc": utc_now(), "udid": self.udid, "matched": observed == expected}
        self.evidence.setdefault("capture_appearance_checks", []).append(check)
        self._save()
        if not check["matched"]:
            raise package.PackageError("Simulator appearance readback does not exactly match " + expected)
        return check

    def _shutdown(self, name, *, cleanup=False):
        self._require_owned()
        try:
            devices = json.loads(self._run(name + "-state", ["xcrun", "simctl", "list", "devices", "--json"],
                                           timeout=60, public_output=False, cleanup=cleanup))["devices"]
            owned = [item for items in devices.values() for item in items if item.get("udid", "").upper() == self.udid]
            if len(owned) != 1:
                raise package.PackageError("Owned Simulator is missing or ambiguous during shutdown")
            if owned[0].get("state") != "Shutdown":
                self._run(name, ["xcrun", "simctl", "shutdown", self.udid], timeout=30, cleanup=cleanup)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise package.PackageError("Simulator shutdown received invalid device-state data") from error

    def reset_after_failure(self):
        self._require_owned()
        self._shutdown("reset-shutdown")
        self.boot()

    def cleanup(self):
        errors = []
        self._cleanup_evidence_errors = []
        if self._owned:
            try:
                self.health("before-cleanup")
            except (package.PackageError, OSError) as error:
                errors.append("cleanup health evidence: " + str(error))
            # Query only our state, then avoid shutdown's error for an already
            # shut-down device. The raw inventory is never retained in artifacts.
            try:
                self._shutdown("shutdown", cleanup=True)
            except (package.PackageError, OSError, ValueError, KeyError, TypeError) as error:
                errors.append(str(error))
            try:
                self._run("delete", ["xcrun", "simctl", "delete", self.udid], timeout=30, cleanup=True)
                self._owned = False
                self._delete_confirmed = True
            except (package.PackageError, OSError) as error:
                errors.append(str(error))
        if self._restore_renderer:
            try:
                self._run("restore-renderer", ["defaults", "write", "com.apple.CoreSimulator",
                    "FramebufferServerRendererPolicy", "-string", "none"], timeout=10, cleanup=True)
                self._restore_renderer = False
            except (package.PackageError, OSError) as error:
                errors.append(str(error))
        errors.extend(self._cleanup_evidence_errors)
        self.evidence["cleanup_errors"] = errors
        try:
            self._save()
        except OSError as error:
            errors.append("final cleanup evidence: " + str(error))
        if errors:
            raise package.PackageError("Owned Simulator cleanup failed: " + "; ".join(errors))
