"""Exercise the pinned runner's actual failed-test export and exit-code path."""

import ast
import hashlib
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


ROOT = Path(__file__).parents[1]
FIXTURES = ROOT / "Tests/fixtures/xctestrunner"
TARGET = "xctestrunner/test_runner/xcresult_util.py"
SOURCE_SHA256 = "996b0662137116cb05809afd46c2422f46bb33da15345c3b118119f1bd2f8891"


def array(values=None):
    result = {"_type": {"_name": "Array"}}
    if values is not None:
        result["_values"] = values
    return result


class RunnerAttachmentExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = (FIXTURES / "xcresult_util.py").read_text(encoding="utf-8")
        if hashlib.sha256(cls.original.encode()).hexdigest() != SOURCE_SHA256:
            raise AssertionError("The fixture must remain the exact pinned upstream source")
        patch = (ROOT / "Demo/Overlay/build-system/draft-pocket-xctestrunner.patch").read_text(encoding="utf-8")
        marker = f"diff --git a/{TARGET} b/{TARGET}\n"
        if patch.count(marker) != 1:
            raise AssertionError("Expected one optional runner export patch")
        section = marker + patch.split(marker, 1)[1].split("\ndiff --git ", 1)[0]
        with tempfile.TemporaryDirectory() as temporary:
            checkout = Path(temporary)
            source = checkout / TARGET
            source.parent.mkdir(parents=True)
            source.write_bytes(cls.original.encode())
            # On Windows, an environment mock's restoration can drop empty values from the
            # native environment while os.environ still contains them. Git's numbered config
            # entries distinguish empty from missing, so pass the complete mapping explicitly.
            environment = os.environ.copy()
            subprocess.run(["git", "init", "--quiet"], cwd=checkout, check=True, env=environment,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--check", "-"],
                           input=section.encode(), cwd=checkout, check=True, env=environment,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "-"],
                           input=section.encode(), cwd=checkout, check=True, env=environment,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            cls.patched = source.read_text(encoding="utf-8")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.output = str(Path(self.temporary.name) / "export")
        self.activities = [{"attachments": array()}]
        leaf = {"testStatus": {"_value": "Failure"}, "summaryRef": {"id": {"_value": "failure"}}}
        self.subtests = [leaf]
        self.objects = {
            None: {"actions": array([{"_type": {"_name": "ActionRecord"},
                                      "actionResult": {"testsRef": {"id": {"_value": "tests"}}}}])},
            "tests": {"summaries": array([{"testableSummaries": array([{
                "tests": array([{"subtests": array(self.subtests)}])}])}])},
            "failure": {"identifier": {"_value": "DemoTests/testStory"},
                        "activitySummaries": array(self.activities)},
        }
        self.export = mock.Mock()

    def runner(self, source=None):
        tree = ast.parse(self.patched if source is None else source)
        names = {"ExposeXcresult", "_ExposeDiagnostics", "_ExposeAttachments", "_GetFailureTestRefs"}
        if source is None:
            names.add("_ArrayValues")
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        self.assertEqual({node.name for node in functions}, names)
        scope = {"os": os, "subprocess": SimpleNamespace(check_call=self.export),
                 "ios_errors": SimpleNamespace(XcresultError=RuntimeError),
                 "_GetResultBundleObject": lambda path, bundle_id=None: self.objects[bundle_id],
                 "_MakeXcresulttoolCommand": lambda args: ["xcrun", "xcresulttool", *args]}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "pinned xcresult_util.py", "exec"), scope)
        return SimpleNamespace(**scope)

    def test_patch_fixture_preserves_empty_git_config_after_environment_mock(self):
        # Start a real fresh process with an empty numbered Git config value. Windows loses
        # that value from implicit subprocess inheritance after patch.dict restores it, though
        # Python's os.environ retains it. Exercise all three real fixture commands, including
        # applying the packaged patch; no mocked Git result can make this regression pass.
        code = """import importlib.util, os, sys
from unittest import mock
spec = importlib.util.spec_from_file_location("runner_attachment_fixture", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
with mock.patch.dict(os.environ, {"DRAFT_POCKET_EMPTY_CONFIG_PROBE": "1"}):
    pass
module.RunnerAttachmentExportTests.setUpClass()
"""
        environment = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.editor",
                           GIT_CONFIG_VALUE_0="")
        result = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(Path(__file__).resolve())],
                                env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))

    def test_observed_empty_array_no_longer_masks_failed_test(self):
        with self.assertRaisesRegex(KeyError, "_values"):
            self.runner(self.original).ExposeXcresult("test.xcresult", self.output)
        self.runner().ExposeXcresult("test.xcresult", self.output)
        self.export.assert_not_called()

    def test_nonempty_attachment_is_still_exported_with_its_payload(self):
        self.activities.append({"attachments": array([{
            "filename": {"_value": "failure.png"}, "payloadRef": {"id": {"_value": "payload"}}
        }])})
        self.runner().ExposeXcresult("test.xcresult", self.output)
        self.export.assert_called_once_with([
            "xcrun", "xcresulttool", "export", "--path", "test.xcresult", "--output-path",
            os.path.join(self.output, "Attachments", "DemoTests/testStory", "failure.png"),
            "--type", "file", "--id", "payload"])

    def test_malformed_nonempty_data_still_fails(self):
        for attachments, error in (({**array(), "_values": None}, RuntimeError),
                                   (array([{"filename": {"_value": "broken.png"}}]), KeyError)):
            self.activities[:] = [{"attachments": attachments}]
            with self.subTest(attachments=attachments), self.assertRaises(error):
                self.runner().ExposeXcresult("test.xcresult", self.output)

    def test_actual_harness_empty_activity_summaries_no_longer_mask_failure(self):
        self.objects["failure"]["activitySummaries"] = array()
        with self.assertRaisesRegex(KeyError, "_values"):
            self.runner(self.original).ExposeXcresult("test.xcresult", self.output)
        self.runner().ExposeXcresult("test.xcresult", self.output)
        self.export.assert_not_called()

    def test_empty_subtest_sibling_does_not_hide_the_real_failure_attachment(self):
        self.subtests.insert(0, {"subtests": array()})
        with self.assertRaisesRegex(KeyError, "_values"):
            self.runner(self.original).ExposeXcresult("test.xcresult", self.output)
        self.test_nonempty_attachment_is_still_exported_with_its_payload()

    def test_malformed_optional_arrays_still_fail_instead_of_becoming_empty(self):
        for container, key in ((self.objects["failure"], "activitySummaries"),
                               (self.activities[0], "attachments"),
                               (self.subtests[0], "subtests")):
            original = container.get(key)
            for invalid in (None, {}, {"_type": {"_name": "String"}},
                            {**array(), "_values": None}, {**array(), "_values": {}},
                            {**array(), "_values": "not an array"}):
                with self.subTest(key=key, invalid=invalid):
                    container[key] = invalid
                    with self.assertRaises(RuntimeError):
                        self.runner().ExposeXcresult("test.xcresult", self.output)
            if original is None:
                del container[key]
            else:
                container[key] = original

    def test_required_empty_roots_still_cannot_report_export_success(self):
        plan = self.objects["tests"]["summaries"]["_values"][0]
        testable = plan["testableSummaries"]["_values"][0]
        for container, key in ((self.objects[None], "actions"),
                               (self.objects["tests"], "summaries"),
                               (plan, "testableSummaries"), (testable, "tests")):
            original = container[key]
            with self.subTest(key=key):
                container[key] = array()
                with self.assertRaises((RuntimeError, IndexError)):
                    self.runner().ExposeXcresult("test.xcresult", self.output)
            container[key] = original

    def run_test(self, exit_code):
        scope = {"os": os, "subprocess": subprocess, "logging": logging, "shutil": shutil,
                 "xcresult_util": self.runner(),
                 "xcode_info_util": SimpleNamespace(GetXcodeVersionNumber=lambda: 2701)}
        exec(compile((FIXTURES / "session_run_test.py").read_text(encoding="utf-8"),
                     "pinned XctestSession.RunTest", "exec"), scope)
        owner = SimpleNamespace(_prepared=True, _xctestrun_obj=SimpleNamespace(Run=mock.Mock(return_value=exit_code)),
                                _output_dir=self.output, _sdk="iphonesimulator", _startup_timeout_sec=150,
                                _destination_timeout_sec=30, _keep_xcresult_data=True)
        result = scope["RunTest"](owner, "OWNED-SIMULATOR")
        owner._xctestrun_obj.Run.assert_called_once()
        return result

    def test_original_failed_xctest_exit_code_is_returned_after_empty_export(self):
        self.assertEqual(self.run_test(1), 1)
        self.export.assert_not_called()

    def test_original_failure_exit_codes_survive_actual_empty_activity_shape(self):
        self.objects["failure"]["activitySummaries"] = array()
        for exit_code in (1, 11, 65):
            with self.subTest(exit_code=exit_code):
                self.assertEqual(self.run_test(exit_code), exit_code)
        self.export.assert_not_called()

    def test_passing_test_with_empty_sibling_keeps_its_success_exit_code(self):
        self.subtests[:] = [{"subtests": array()}, {"testStatus": {"_value": "Success"}}]
        self.assertEqual(self.run_test(0), 0)
        self.export.assert_not_called()

    def test_malformed_export_cannot_turn_successful_test_into_false_success(self):
        self.objects["failure"]["activitySummaries"] = {**array(), "_values": None}
        with self.assertRaises(RuntimeError):
            self.run_test(0)


if __name__ == "__main__":
    unittest.main()
