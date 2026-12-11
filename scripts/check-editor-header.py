#!/usr/bin/env python3
"""Compile the reconstructed editor header with the pinned iOS Simulator SDK."""

import argparse
import datetime
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time

import package


ROOT = Path(__file__).resolve().parents[1]
HEADER = "submodules/TelegramUI/Components/RichTextEditor/Sources/RichTextInputDecUpstream/include/IDBlockTextView.h"
TARGET = "arm64-apple-ios15.0-simulator"
SDK_VERSION = "27.1"  # The reviewed Xcode 27.1 SDK, observed in the failed Bazel action.


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def reconstructed_header(checkout, package_root):
    base, manifest = package.validate_package(package_root)
    if package.git(checkout, "rev-parse", "HEAD").decode().strip() != base["commit"]:
        raise package.PackageError("Header preflight checkout differs from the pinned upstream commit")
    entries = [entry for entry in manifest["feature"]["patch"]["files"] if entry.get("target") == HEADER]
    if (len(entries) != 1 or entries[0].get("action") != "modify"
            or not re.fullmatch(r"[0-9a-f]{64}", entries[0].get("after_sha256", ""))):
        raise package.PackageError("Header preflight requires the exact modified-header manifest entry")
    header = package.bounded(checkout, HEADER)
    expected = entries[0]["after_sha256"]
    if not header.is_file() or package.digest(header.read_bytes()) != expected:
        raise package.PackageError("Reconstructed editor header does not match its package hash")
    return base, header, expected


def compile_command(clang, sdk, header, cache):
    # Compile the real .h as an Objective-C translation unit. @import UIKit uses
    # the real SDK module; quoted includes resolve in the actual source folder.
    # A targeted warning error catches the actual inherited-property regression
    # without promoting unrelated upstream warnings or changing feature policy.
    return [clang, "-fsyntax-only", "-x", "objective-c", "-target", TARGET,
            "-isysroot", sdk, "-fobjc-arc", "-fblocks", "-fmodules",
            "-fmodules-cache-path=" + str(cache), "-Werror=property-attribute-mismatch",
            "-Werror=unknown-warning-option", "-fdiagnostics-show-option", "-fno-color-diagnostics",
            "-I", header.parent, header]


def check(checkout, artifacts, package_root=ROOT):
    checkout = Path(checkout).resolve(strict=True)
    artifacts = Path(artifacts).absolute()
    if (artifacts.exists() or artifacts.resolve().is_relative_to(checkout)
            or checkout.is_relative_to(artifacts.resolve())
            or artifacts.parent.is_symlink() or getattr(artifacts.parent, "is_junction", lambda: False)()):
        raise package.PackageError("Header evidence needs a fresh directory outside the checkout")
    artifacts.mkdir(parents=True, exist_ok=False)
    report = {"schema_version": 1, "status": "running", "started_utc": now(), "header": HEADER,
              "target": TARGET, "commands": [], "boundary": "SDK-backed Objective-C syntax/warning check only; not a full Swift/Bazel build or runtime test."}
    environment = dict(os.environ)
    # The header check needs no account configuration. Never record environment.
    environment.pop("DRAFT_POCKET_BUILD_CONFIGURATION_JSON", None)

    def save():
        (artifacts / "header-result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    def run(name, command, timeout=30):
        record = {"name": name, "command": [str(arg) for arg in command], "started_utc": now(),
                  "timeout_seconds": timeout, "status": "running", "log": name + ".log"}
        report["commands"].append(record)
        save()
        started = time.monotonic()
        try:
            with (artifacts / record["log"]).open("xb") as log:
                result = subprocess.run([str(arg) for arg in command], cwd=checkout, env=environment,
                    stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=False)
            record["returncode"] = result.returncode
            if result.returncode:
                record["status"] = "failed"
                raise package.PackageError(f"Editor header {name} exited {result.returncode}; see {record['log']}")
            record["status"] = "passed"
            return (artifacts / record["log"]).read_text(encoding="utf-8", errors="replace").strip()
        except subprocess.TimeoutExpired:
            record["status"] = "timed_out"
            raise package.PackageError(f"Editor header {name} exceeded {timeout}s; original log retained") from None
        except OSError:
            record["status"] = "failed"
            raise
        finally:
            record.update(finished_utc=now(), elapsed_seconds=round(time.monotonic() - started, 3))
            save()

    try:
        base, header, expected = reconstructed_header(checkout, package_root)
        report.update(upstream_commit=base["commit"], header_sha256=expected,
                      feature_commit=os.environ.get("DRAFT_POCKET_FEATURE_COMMIT"),
                      tested_merge_commit=os.environ.get("GITHUB_SHA"))
        if platform.system() != "Darwin" or platform.machine() != "arm64":
            raise package.PackageError("Real editor header validation requires pinned Apple Silicon Xcode/SDK")
        developer = Path("/Applications") / f"Xcode_{base['versions']['xcode']}.app/Contents/Developer"
        if not developer.is_dir():
            raise package.PackageError("Pinned Xcode is unavailable for editor header validation")
        developer = developer.resolve(strict=True)
        environment["DEVELOPER_DIR"] = str(developer)
        xcode = run("xcode-version", ["xcodebuild", "-version"])
        if not xcode.splitlines() or xcode.splitlines()[0] != "Xcode " + base["versions"]["xcode"]:
            raise package.PackageError("Header compiler Xcode differs from the pin")
        sdk = Path(run("sdk-path", ["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"]))
        sdk_version = run("sdk-version", ["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"])
        clang = Path(run("clang-path", ["xcrun", "--sdk", "iphonesimulator", "--find", "clang"]))
        if (not sdk.is_absolute() or not sdk.is_dir() or not sdk.resolve().is_relative_to(developer)
                or not clang.is_absolute() or not clang.is_file() or not clang.resolve().is_relative_to(developer)
                or sdk_version != SDK_VERSION):
            raise package.PackageError("Header compiler/SDK is not the reviewed pinned Simulator toolchain")
        report.update(xcode=xcode, sdk_version=sdk_version, sdk_path=str(sdk), clang_path=str(clang),
                      clang_version=run("clang-version", [clang, "--version"]))
        temp_parent = Path(tempfile.gettempdir()).resolve(strict=True)
        if temp_parent.is_relative_to(checkout) or temp_parent.is_relative_to(artifacts.resolve()):
            raise package.PackageError("Compiler module cache must stay outside source and uploaded evidence")
        with tempfile.TemporaryDirectory(prefix="draft-pocket-header-", dir=temp_parent) as temporary:
            cache = Path(temporary) / "modules"
            run("compile-header", compile_command(clang, sdk, header, cache), timeout=180)
        if package.digest(header.read_bytes()) != expected:
            raise package.PackageError("Editor header changed during the compiler preflight")
        report["status"] = "passed"
        return report
    except (package.PackageError, OSError, ValueError, KeyError, TypeError) as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        report["finished_utc"] = now()
        save()
        print(json.dumps({key: report[key] for key in ("status", "header", "target", "header_sha256", "error") if key in report}), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--artifacts", type=Path, help="Output directory for the real Apple SDK check")
    mode.add_argument("--verify-input-only", action="store_true", help="Verify reconstructed source identity without invoking a compiler")
    args = parser.parse_args(argv)
    try:
        if args.verify_input_only:
            _, _, digest = reconstructed_header(args.checkout.resolve(strict=True), ROOT)
            print("Reconstructed editor header SHA-256", digest, "(compiler not run)")
        else:
            check(args.checkout, args.artifacts)
        return 0
    except (package.PackageError, OSError, ValueError, KeyError, TypeError) as error:
        print("Editor header preflight failed: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
