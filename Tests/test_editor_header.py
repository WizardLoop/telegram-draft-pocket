"""Portable guard/orchestration tests; actual SDK compilation runs after reconstruction on macOS."""

from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("editor_header", ROOT / "scripts/check-editor-header.py")
header_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(header_check)


class EditorHeaderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.checkout = self.root / "source with spaces"
        self.header = self.checkout / header_check.HEADER
        self.header.parent.mkdir(parents=True)
        # Identity fixture only. The mocked subprocess never represents native compilation.
        self.header.write_text("// portable source identity fixture\n")
        self.sha = header_check.package.digest(self.header.read_bytes())
        self.base = {"commit": "a" * 40, "versions": {"xcode": "27.1"}}
        self.manifest = {"feature": {"files": [], "patch": {"files": [{"target": header_check.HEADER, "action": "modify", "after_sha256": self.sha}]}}}
        self.calls = []
        self.developer = self.root / "Xcode/Contents/Developer"
        self.sdk = self.developer / "Platforms/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator27.1.sdk"
        self.sdk.mkdir(parents=True)
        self.clang = self.developer / "Toolchains/XcodeDefault.xctoolchain/usr/bin/clang"
        self.clang.parent.mkdir(parents=True)
        self.clang.write_bytes(b"not a real compiler; subprocess is mocked")
        self.artifacts = self.root / "evidence"

    def command(self, args, **kwargs):
        self.calls.append(args)
        self.assertEqual(kwargs["cwd"], self.checkout)
        self.assertNotIn("DRAFT_POCKET_BUILD_CONFIGURATION_JSON", kwargs["env"])
        if args[0] == "xcodebuild":
            output = b"Xcode 27.1\nBuild version test-fixture\n"
        elif args[-1] == "--show-sdk-path":
            output = str(self.sdk).encode()
        elif args[-1] == "--show-sdk-version":
            output = b"27.1"
        elif args[-2:] == ["--find", "clang"]:
            output = str(self.clang).encode()
        elif args[-1] == "--version":
            output = b"synthetic test compiler version"
        else:
            self.assertEqual(args[-1], str(self.header))
            self.assertIn("-fsyntax-only", args)
            self.assertEqual(args[args.index("-x") + 1], "objective-c")
            self.assertEqual(args[args.index("-target") + 1], "arm64-apple-ios15.0-simulator")
            self.assertEqual(args[args.index("-isysroot") + 1], str(self.sdk))
            self.assertIn("-Werror=property-attribute-mismatch", args)
            self.assertIn("-Werror=unknown-warning-option", args)
            self.assertNotIn("-Wno-error", args)
            self.assertNotIn("-Werror", args)
            cache = Path(next(a.split("=", 1)[1] for a in args if a.startswith("-fmodules-cache-path=")))
            self.assertFalse(cache.is_relative_to(self.checkout))
            self.assertFalse(cache.is_relative_to(self.artifacts))
            self.assertEqual(kwargs["timeout"], 180)
            output = b"diagnostics preserved\n"
        kwargs["stdout"].write(output)
        return subprocess.CompletedProcess(args, 0)

    def patched(self, *, command=None, system="Darwin"):
        stack = ExitStack()
        stack.enter_context(mock.patch.object(header_check.package, "validate_package", return_value=(self.base, self.manifest)))
        stack.enter_context(mock.patch.object(header_check.package, "git", return_value=(self.base["commit"] + "\n").encode()))
        stack.enter_context(mock.patch.object(header_check.platform, "system", return_value=system))
        stack.enter_context(mock.patch.object(header_check.platform, "machine", return_value="arm64"))
        stack.enter_context(mock.patch.object(header_check.subprocess, "run", side_effect=command or self.command))
        original_is_dir, original_resolve = Path.is_dir, Path.resolve
        advertised = Path("/Applications/Xcode_27.1.app/Contents/Developer")
        stack.enter_context(mock.patch.object(Path, "is_dir", lambda p: True if p == advertised else original_is_dir(p)))
        stack.enter_context(mock.patch.object(Path, "resolve", lambda p, *a, **kw:
            self.developer if p == advertised else original_resolve(p, *a, **kw)))
        return stack

    def test_actual_input_path_hash_and_narrow_flags_are_passed_to_compiler(self):
        before = self.header.read_bytes()
        with self.patched():
            report = header_check.check(self.checkout, self.artifacts)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["header_sha256"], self.sha)
        self.assertEqual(self.header.read_bytes(), before)
        self.assertEqual((self.artifacts / "compile-header.log").read_bytes(), b"diagnostics preserved\n")
        self.assertEqual(report["commands"][-1]["status"], "passed")
        self.assertFalse(any(p.suffix == ".pcm" for p in self.artifacts.rglob("*")))

    def test_real_package_finds_its_modified_header_before_checking_file_bytes(self):
        base, manifest = header_check.package.validate_package(ROOT)
        self.assertNotIn(header_check.HEADER, {entry["target"] for entry in manifest["feature"]["files"]})
        with mock.patch.object(header_check.package, "git", return_value=base["commit"].encode()):
            with self.assertRaisesRegex(header_check.package.PackageError, "does not match its package hash"):
                header_check.reconstructed_header(self.checkout, ROOT)

    def test_header_hash_mismatch_and_duplicate_manifest_fail_before_any_compiler(self):
        for index, duplicate in enumerate((False, True)):
            with self.subTest(duplicate=duplicate):
                self.artifacts = self.root / f"invalid-{index}"
                if duplicate:
                    self.header.write_text("// portable source identity fixture\n")
                    self.manifest["feature"]["patch"]["files"] *= 2
                else:
                    self.header.write_text("changed source")
                with self.patched(), self.assertRaises(header_check.package.PackageError):
                    header_check.check(self.checkout, self.artifacts)
                self.assertEqual(self.calls, [])
                self.assertEqual(json.loads((self.artifacts / "header-result.json").read_text())["status"], "failed")

    def test_compile_error_or_timeout_preserves_raw_failure_and_cannot_pass(self):
        for index, timeout in enumerate((False, True)):
            with self.subTest(timeout=timeout):
                self.artifacts = self.root / f"failure-{index}"
                def command(args, **kwargs):
                    if "-fsyntax-only" in args:
                        kwargs["stdout"].write(b"actual compiler diagnostic fixture: readonly restricts readwrite\n")
                        if timeout:
                            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
                        return subprocess.CompletedProcess(args, 1)
                    return self.command(args, **kwargs)
                with self.patched(command=command), self.assertRaises(header_check.package.PackageError):
                    header_check.check(self.checkout, self.artifacts)
                report = json.loads((self.artifacts / "header-result.json").read_text())
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["commands"][-1]["status"], "timed_out" if timeout else "failed")
                self.assertIn("readonly restricts readwrite", (self.artifacts / "compile-header.log").read_text())

    def test_unavailable_host_or_unpinned_sdk_cannot_claim_native_success(self):
        with self.patched(system="Windows"), self.assertRaisesRegex(header_check.package.PackageError, "requires pinned"):
            header_check.check(self.checkout, self.artifacts)
        self.assertEqual(self.calls, [])
        self.artifacts = self.root / "wrong-sdk"
        def command(args, **kwargs):
            if args[-1] == "--show-sdk-version":
                kwargs["stdout"].write(b"27.2")
                return subprocess.CompletedProcess(args, 0)
            return self.command(args, **kwargs)
        with self.patched(command=command), self.assertRaisesRegex(header_check.package.PackageError, "reviewed pinned"):
            header_check.check(self.checkout, self.artifacts)
        self.assertFalse(any("-fsyntax-only" in args for args in self.calls))

    def test_module_cache_and_uploaded_evidence_cannot_pollute_source(self):
        with self.patched(), self.assertRaisesRegex(header_check.package.PackageError, "fresh directory outside"):
            header_check.check(self.checkout, self.checkout / "evidence")
        self.assertFalse((self.checkout / "evidence").exists())
        with self.patched(), mock.patch.object(header_check.tempfile, "gettempdir", return_value=str(self.checkout)), \
                self.assertRaisesRegex(header_check.package.PackageError, "module cache"):
            header_check.check(self.checkout, self.artifacts)
        self.assertFalse(any("-fsyntax-only" in args for args in self.calls))


if __name__ == "__main__":
    unittest.main()
