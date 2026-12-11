"""Production gate tests use invented evidence; FFmpeg tests render synthetic colors only."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("export_demo", ROOT / "scripts/export_demo.py")
export = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(export)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def fixture(root):
    """Invented metadata for parser tests, not a native test result or demo."""
    status = {"stages": {key: "passed" for key in ("package_integrity", "portable_tests", "toolchain",
              "configuration", "reconstruction", "build", "capture", "native_tests")},
              "capture_cleanup_confirmed": True, "feature_commit": "1" * 40, "tested_merge_commit": "2" * 40,
              "upstream_commit": "3" * 40, "patch_sha256": "4" * 64, "demo_patch_sha256": "5" * 64}
    values = {name: {} for name in export.BASE_FILES if name.endswith(".json")}
    values["status.json"] = status
    native = {"complete_native_case_evidence": True, "all_targets_passed": True,
              "expected_count": 6, "passed_count": 6, "passed": [f"fixture-test-only-{i}" for i in range(6)],
              "base_commit": status["upstream_commit"], "source_identity": [
                  {"sha256": "a" * 64, "cases": [f"fixture-test-only-{i}"]} for i in range(6)]}
    targets = {"targets": [{"target": f"synthetic-target-{i}", "build": "passed", "test": "passed"}
                           for i in range(5)], "lifecycle_errors": []}
    write(root / "native-tests/native-target-results.json", targets)
    (root / "native-tests.log").write_text("Synthetic parser log, not real XCTest proof.")
    native.update(targets=targets["targets"], native_log_sha256=export.sha256(root / "native-tests.log"),
                  target_results_sha256=export.sha256(root / "native-tests/native-target-results.json"))
    values["native-tests/native-target-results.json"] = targets
    for key in ("input_errors", "evidence_errors", "lifecycle_errors", "missing", "failed_or_skipped",
                "repeated_outcomes", "unexpected_cases"):
        native[key] = []
    values["native-tests/native-case-review.json"] = native
    for lane, selection in (("story", export.STORY), ("qa", export.QA)):
        identity = {"test_filter": selection, "udid": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",
                    "feature_commit": status["feature_commit"], "tested_merge_commit": status["tested_merge_commit"],
                    "feature_patch_sha256": status["patch_sha256"], "demo_patch_sha256": status["demo_patch_sha256"],
                    "xctest_exit_code": 0, "xctest_timed_out": False, "xctest_supervision_errors": [],
                    "recorder_exit_code": 0, "recorder_alive_before_stop": True, "ownership_released": True,
                    "private_runner_cleanup": "released", "secondary_errors": [],
                    "recorder_started_utc": "2026-01-01T00:00:00Z", "recording_ready_utc": "2026-01-01T00:00:00Z",
                    "recorder_stop_requested_utc": "2026-01-01T00:01:00Z", "finished_utc": "2026-01-01T00:01:01Z",
                    "cleanup_finished_utc": "2026-01-01T00:01:02Z"}
        values[lane + "/capture-identity.json"] = identity
        values[lane + "/native-xctest-cases.json"] = [{"identifier": selection + "()", "status": "Success"}]
        values[lane + "/simulator-lifecycle.json"] = {"ownership_released": True, "udid": identity["udid"]}
        values[lane + "/emitted-demo-xctest.json"] = {"source": "bazel-9.2-run-script", "udid": identity["udid"],
            "test_filter": selection, "returncode": 0, "timed_out": False, "supervision_errors": []}
    names = ["Info.plist", "Telegram", "Frameworks/TelegramUIFramework.framework/Info.plist",
             "Frameworks/TelegramUIFramework.framework/TelegramUIFramework",
             "Frameworks/TelegramCoreFramework.framework/Info.plist",
             "Frameworks/TelegramCoreFramework.framework/TelegramCoreFramework"]
    built = {"bundle_id": "org.example.synthetic", "files": [{"path": p, "bytes": 12, "sha256": "6" * 64} for p in names]}
    values["story/built-binary-provenance.json"] = built
    values["story/installed-binary-provenance.json"] = {**copy.deepcopy(built), "status": "matched",
        "udid": values["story/capture-identity.json"]["udid"]}
    screenshots = []
    pins = set(export.BASE_FILES)
    for name, count in export.SCREENSHOTS.items():
        for index in range(count):
            relative = f"{name}-{index + 1:02}.png"
            path = root / "story/screenshots" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"parser-test-fixture-not-a-real-screenshot")
            screenshots.append({"name": name, "path": relative, "sha256": export.sha256(path), "bytes": path.stat().st_size})
            pins.add("story/screenshots/" + relative)
    values["story/screenshots/manifest.json"] = {"native_case": export.STORY, "native_status": "Success",
        "diagnostic": False, "screenshots": screenshots}
    raw = root / export.RAW
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(b"synthetic-parser-input-not-a-movie")
    values["story/capture-analysis.json"] = {"sha256": export.sha256(raw), "decoded_frames": 1201,
        "visually_changed_adjacent_frames": 1200, "motion_frames": [{"frame": n} for n in range(1, 1201)]}
    ready = export.utc(values["story/capture-identity.json"]["recording_ready_utc"])
    instants = [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 36]
    values["story/action-timeline.json"] = [{"event": name, "utc": ready + instant}
        for name, instant in zip(export.EVENTS, instants)]
    frames = [{"best_effort_timestamp_time": f"{n / 30:.6f}"} for n in range(1201)]
    stream = {"codec_type": "video", "codec_name": "h264", "pix_fmt": "yuv420p", "width": 720,
        "height": 1920, "sample_aspect_ratio": "1:1", "color_primaries": "smpte432",
        "color_transfer": "iec61966-2-1", "color_space": "bt709", "color_range": "tv"}
    values["story/capture-ffprobe.json"] = {"frames": frames, "streams": [stream]}
    for name, value in values.items():
        write(root / name, value)
    review = {"schema_version": 1, "reviewed_by": "Synthetic parser test", "reviewed_utc": "2026-01-01T00:02:00Z",
              "visual_review": {key: True for key in export.CHECKS},
              "evidence_sha256": {name: export.sha256(root / name) for name in pins},
              "shots": [{"first_frame": 0, "end_frame": 1080, "shows": sorted(export.BEATS)}],
              "alignment": {"manually_reviewed": True, "pts_minus_ready_seconds": 0, "uncertainty_seconds": 0.1},
              "motion_spans": [{"start_event": a, "end_event": b, "first_frame": start,
                  "last_frame": start + 15, "complete_motion_reviewed": True}
                  for a, b, start in ((1, 2, 70), (4, 5, 250), (8, 9, 490))], "poster_frame": 300}
    return review, values


class EvidenceGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.review, self.values = fixture(self.root)

    def modify(self, name, value):
        write(self.root / name, value)
        self.review["evidence_sha256"][name] = export.sha256(self.root / name)

    def test_complete_review_is_bound_to_raw_and_all_evidence(self):
        _, data = export.validate_evidence(self.root, self.review)
        plan = export.cut_plan(self.review, data, self.values["story/capture-ffprobe.json"])
        self.assertEqual(plan["output_frames"], 2160)
        self.assertEqual(plan["duration_seconds"], 36)
        (self.root / export.RAW).write_bytes(b"changed")
        with self.assertRaisesRegex(export.ExportError, "changed"):
            export.validate_evidence(self.root, self.review)

    def test_failed_or_partial_run_and_native_failure_are_not_promoted(self):
        for stage in ("capture", "native_tests", "build"):
            with self.subTest(stage=stage):
                status = copy.deepcopy(self.values["status.json"])
                status["stages"][stage] = "failed"
                self.modify("status.json", status)
                with self.assertRaisesRegex(export.ExportError, "partial or failed"):
                    export.validate_evidence(self.root, self.review)
        self.modify("status.json", self.values["status.json"])
        self.modify("story/native-xctest-cases.json", [{"identifier": export.STORY, "status": "Failure"}])
        with self.assertRaisesRegex(export.ExportError, "did not pass"):
            export.validate_evidence(self.root, self.review)

    def test_foreign_app_and_incomplete_recorder_are_refused(self):
        installed = copy.deepcopy(self.values["story/installed-binary-provenance.json"])
        installed["files"][0]["sha256"] = "0" * 64
        self.modify("story/installed-binary-provenance.json", installed)
        with self.assertRaisesRegex(export.ExportError, "differs"):
            export.validate_evidence(self.root, self.review)
        self.modify("story/installed-binary-provenance.json", self.values["story/installed-binary-provenance.json"])
        identity = copy.deepcopy(self.values["story/capture-identity.json"])
        identity["recorder_forced_termination"] = True
        self.modify("story/capture-identity.json", identity)
        with self.assertRaisesRegex(export.ExportError, "finalization"):
            export.validate_evidence(self.root, self.review)

    def test_missing_qa_wrong_case_and_duplicate_action_are_refused(self):
        cases = [{"identifier": "OtherClass/testCaptureProductionStory", "status": "Success"}]
        self.modify("qa/native-xctest-cases.json", cases)
        with self.assertRaisesRegex(export.ExportError, "Wrong native scenario"):
            export.validate_evidence(self.root, self.review)
        self.modify("qa/native-xctest-cases.json", self.values["qa/native-xctest-cases.json"])
        events = copy.deepcopy(self.values["story/action-timeline.json"])
        events.insert(2, events[1])
        self.modify("story/action-timeline.json", events)
        with self.assertRaisesRegex(export.ExportError, "ordered story"):
            export.validate_evidence(self.root, self.review)
        (self.root / "qa/capture-identity.json").unlink()
        with self.assertRaisesRegex(export.ExportError, "Missing bounded"):
            export.validate_evidence(self.root, self.review)

    def test_traversal_and_links_cannot_supply_evidence(self):
        with self.assertRaises(export.ExportError):
            export.source_file(self.root, "../outside.json")
        original = self.root / "status.json"
        moved = self.root / "original.json"
        original.rename(moved)
        try:
            original.symlink_to(moved)
        except OSError:
            self.skipTest("Creating a symlink is unavailable on this host")
        with self.assertRaisesRegex(export.ExportError, "links"):
            export.validate_evidence(self.root, self.review)

    def test_cuts_cannot_remove_or_reorder_reviewed_motion(self):
        _, data = export.validate_evidence(self.root, self.review)
        for shots in ([{"first_frame": 100, "end_frame": 1200, "shows": sorted(export.BEATS)}],
                      [{"first_frame": 100, "end_frame": 700, "shows": sorted(export.BEATS)},
                       {"first_frame": 0, "end_frame": 500, "shows": []}]):
            with self.subTest(shots=shots):
                review = copy.deepcopy(self.review)
                review["shots"] = shots
                with self.assertRaises(export.ExportError):
                    export.cut_plan(review, data, self.values["story/capture-ffprobe.json"])
        review = copy.deepcopy(self.review)
        review["motion_spans"][0]["last_frame"] = 300
        with self.assertRaisesRegex(export.ExportError, "real action markers"):
            export.cut_plan(review, data, self.values["story/capture-ffprobe.json"])

    def test_color_conversion_is_explicit_and_unknown_hdr_refused(self):
        stream = self.values["story/capture-ffprobe.json"]["streams"][0]
        transform = export.color_transform(stream)
        self.assertIn("primariesin=smpte432:transferin=iec61966-2-1", transform)
        self.assertIn("primaries=709:transfer=709", transform)
        for field, value in (("color_transfer", "smpte2084"), ("color_primaries", "unknown"),
                             ("color_space", "unknown")):
            with self.subTest(field=field), self.assertRaises(export.ExportError):
                export.color_transform({**stream, field: value})

    def test_duplicate_pts_allowed_but_stale_analysis_or_unreviewed_poster_refused(self):
        _, data = export.validate_evidence(self.root, self.review)
        probe = copy.deepcopy(self.values["story/capture-ffprobe.json"])
        probe["frames"][1] = probe["frames"][0]
        export.stream_and_pts(probe)
        with self.assertRaisesRegex(export.ExportError, "differ"):
            export.cut_plan(self.review, data, probe)
        self.review["poster_frame"] = 1199
        with self.assertRaisesRegex(export.ExportError, "Poster"):
            export.cut_plan(self.review, data, self.values["story/capture-ffprobe.json"])

    def test_real_simctl_metadata_shape_needs_native_geometry_proof(self):
        # Metadata-only transcription of the failed a940 take. Its movie is
        # never an exporter test input or a successful evidence fixture.
        apple_stream = {"codec_type": "video", "codec_name": "h264", "width": 1206, "height": 2622,
            "pix_fmt": "yuv420p", "color_range": "tv", "color_space": "bt709",
            "color_transfer": "iec61966-2-1", "color_primaries": "smpte432"}
        _, data = export.validate_evidence(self.root, self.review)
        probe = {**self.values["story/capture-ffprobe.json"], "streams": [apple_stream]}
        with self.assertRaisesRegex(export.ExportError, "Unspecified SAR"):
            export.cut_plan(self.review, data, probe)
        screenshot = data["story/screenshots/manifest.json"]["screenshots"][0]
        screenshot.update(width=1206, height=2622)
        self.review["geometry"] = {"square_pixels_reviewed": True, "width": 1206, "height": 2622,
                                   "native_screenshot": screenshot["path"]}
        plan = export.cut_plan(self.review, data, probe)
        self.assertEqual(plan["geometry_proof"], self.review["geometry"])
        self.review["geometry"]["width"] = 1170
        with self.assertRaisesRegex(export.ExportError, "Unspecified SAR"):
            export.cut_plan(self.review, data, probe)
        self.review["geometry"]["width"] = 1206
        for ratio in ("2:1", "0:1", "N/A"):
            with self.subTest(ratio=ratio), self.assertRaises(export.ExportError):
                export.cut_plan(self.review, data, {**probe, "streams": [{**apple_stream, "sample_aspect_ratio": ratio}]})

    def test_invalid_review_json_and_no_overwrite(self):
        bad = self.root / "bad.json"
        for value in ('{"a":1,"a":2}', '{"a":NaN}'):
            bad.write_text(value)
            with self.assertRaises(export.ExportError):
                export.load_json(bad)
        with self.assertRaisesRegex(export.ExportError, "fresh directory"):
            export.render(self.root / export.RAW, {}, self.root, bad, "unused", "unused")

    def test_failure_refused_before_probe_render_or_output_creation(self):
        status = copy.deepcopy(self.values["status.json"])
        status["stages"]["capture"] = "failed"
        self.modify("status.json", status)
        review_file = self.root / "review.json"
        write(review_file, self.review)
        output = self.root.parent / (self.root.name + "-not-created")
        with mock.patch.object(export.shutil, "which", return_value=sys.executable), \
             mock.patch.object(export, "probe_video") as probe, mock.patch.object(export, "render") as render:
            self.assertEqual(export.main(["--evidence", str(self.root), "--review", str(review_file),
                "--font", str(review_file), "--output", str(output)]), 1)
        probe.assert_not_called()
        render.assert_not_called()
        self.assertFalse(output.exists())

    def test_boolean_exit_code_cannot_claim_success(self):
        identity = copy.deepcopy(self.values["story/capture-identity.json"])
        identity["xctest_exit_code"] = False
        self.modify("story/capture-identity.json", identity)
        with self.assertRaisesRegex(export.ExportError, "finalization"):
            export.validate_evidence(self.root, self.review)


def tool(name):
    return os.environ.get("DRAFT_POCKET_" + name.upper()) or shutil.which(name) or next(
        (str(p.resolve()) for p in [ROOT / ".local/ffmpeg-9.0.2/bin" / (name + ".exe")] if p.is_file()), None)


class RealFFmpegTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg, cls.ffprobe = tool("ffmpeg"), tool("ffprobe")
        cls.font = next((p for p in [Path("C:/Windows/Fonts/segoeui.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")] if p.is_file()), None)
        if not cls.ffmpeg or not cls.ffprobe or not cls.font:
            raise unittest.SkipTest("Real render requires local FFmpeg, ffprobe and a licensed font")
        filters = subprocess.run([cls.ffmpeg, "-filters"], capture_output=True, check=True).stdout
        if b"zscale" not in filters or b"drawtext" not in filters:
            raise unittest.SkipTest("Local FFmpeg lacks zscale/drawtext")

    def test_actual_p3_srgb_cut_render_and_native_poster(self):
        with tempfile.TemporaryDirectory(prefix="synthetic-export-test-") as temporary:
            root = Path(temporary).resolve()
            source = root / "SYNTHETIC-colors.mov"
            shutil.copyfile(self.font, root / "font.ttf")
            command = [self.ffmpeg, "-nostdin", "-v", "error"]
            for color in ("red", "lime", "blue", "yellow"):
                command += ["-f", "lavfi", "-i", f"color=c={color}:s=720x1920:r=12:d=1"]
            command += ["-filter_complex", "[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0,"
                        "drawtext=fontfile=font.ttf:text='SYNTHETIC TEST':x=40:y=40:fontsize=48:fontcolor=white,"
                        "setparams=color_primaries=smpte432:color_trc=iec61966-2-1:colorspace=bt709:range=limited[out]",
                        "-map", "[out]", "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-color_primaries", "smpte432", "-color_trc", "iec61966-2-1", "-colorspace", "bt709",
                        "-color_range", "tv", source]
            export.invoke(command, cwd=root)
            before = export.sha256(source)
            stream, pts = export.stream_and_pts(export.probe_video(self.ffprobe, source, frames=True))
            plan = {"source_stream": stream, "poster_frame": 24, "duration_seconds": 2, "output_frames": 120,
                    "shots": [{"first_frame": a, "end_frame": b, "output_frames": 60} for a, b in ((0, 12), (24, 36))]}
            result = export.render(source, plan, root / "rendered", self.font, self.ffmpeg, self.ffprobe)
            self.assertEqual(result["streams"][0]["nb_read_frames"], "120")
            self.assertEqual(export.sha256(source), before)
            export.faststart(root / "rendered/demo.partial.mp4")
            self.assertFalse((root / "rendered/demo.mp4").exists())
            # Real decoded output proves the selected red/blue order, excluding green/yellow.
            pixels = export.invoke([self.ffmpeg, "-v", "error", "-i", root / "rendered/demo.partial.mp4", "-vf",
                "select=eq(n\\,15)+eq(n\\,90),crop=2:2:960:960,format=rgb24", "-fps_mode", "passthrough",
                "-f", "rawvideo", "pipe:1"])
            self.assertEqual(len(pixels), 24)
            self.assertGreater(pixels[0], pixels[1] + 100)
            self.assertGreater(pixels[14], pixels[12] + 100)
            picture = export.probe_video(self.ffprobe, root / "rendered/poster-native.partial.png")["streams"][0]
            self.assertEqual((picture["width"], picture["height"]), (720, 1920))


if __name__ == "__main__":
    unittest.main()
