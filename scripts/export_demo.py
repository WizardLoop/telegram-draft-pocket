#!/usr/bin/env python3
"""Export a reviewed, successful native story; never repair or promote a failed take."""

import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import sys
import tempfile


STORY = "DraftPocketDemoUITests/testCaptureProductionStory"
QA = "DraftPocketDemoUITests/testQASwapDeleteUndoRestartAndChatIsolation"
EVENTS = ["story_start", "put_aside_start", "put_aside_end", "incoming_question_visible",
          "put_aside_start", "put_aside_end", "send_local_start", "send_local_end",
          "restore_start", "restore_end", "send_local_start", "send_local_end", "story_end"]
SCREENSHOTS = {"formatted-composer-before-put-aside": 1,
               "formatted-composer-restored-review-frames": 1,
               "local-enqueue-only-no-network-delivery": 2}
BEATS = {"formatted_long_draft", "incoming_question", "two_cards", "put_aside",
         "short_reply_send", "restore", "continued_edit", "long_draft_send"}
CHECKS = {"real_client", "no_private_data", "portrait_uncropped", "motion_at_real_speed",
          "full_put_aside_and_restore_motion", "poster_shows_working_client"}
RAW = "story/draft-pocket-continuous-raw.mov"
BASE_FILES = {"status.json", "native-tests/native-case-review.json", RAW,
              "native-tests.log", "native-tests/native-target-results.json",
              "story/action-timeline.json", "story/capture-analysis.json", "story/capture-ffprobe.json",
              "story/built-binary-provenance.json", "story/installed-binary-provenance.json",
              "story/screenshots/manifest.json", "story/native-xcresult-files.json"}
for _lane in ("story", "qa"):
    BASE_FILES.update(f"{_lane}/{name}.json" for name in (
        "capture-identity", "native-xctest-cases", "simulator-lifecycle", "emitted-demo-xctest"))


class ExportError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ExportError(message)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def is_link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def source_file(root, name):
    require(isinstance(name, str) and not any(c in name for c in "\\:\x00"), "Unsafe evidence path")
    parts = PurePosixPath(name).parts
    require(parts and not name.startswith("/") and all(p not in (".", "..") for p in parts)
            and "/".join(parts) == name, "Unsafe evidence path")
    path = root
    for part in parts:
        path = path / part
        require(not is_link(path), "Evidence must not contain links")
    require(path.is_file() and path.resolve().is_relative_to(root), "Missing bounded evidence file: " + name)
    return path


def load_json(path):
    require(path.stat().st_size <= 64 * 1024 ** 2, "JSON exceeds 64 MiB")
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate JSON key")
            result[key] = value
        return result
    def constant(_):
        raise ExportError("Non-finite JSON value")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=pairs, parse_constant=constant)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def utc(value):
    require(isinstance(value, str), "Missing UTC timestamp")
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(parsed.tzinfo is not None, "Timestamp lacks timezone")
    return parsed.timestamp()


def exact_case(cases, selection):
    require(isinstance(cases, list) and len(cases) == 1, "Require exactly one native scenario case")
    case = cases[0]
    require(isinstance(case, dict) and case.get("status") == "Success", "Native scenario did not pass")
    identity = case.get("identifier", "")
    require(isinstance(identity, str) and all(re.search(r"(?<![A-Za-z0-9_])" + re.escape(part)
            + r"(?![A-Za-z0-9_])", identity) for part in selection.split("/")), "Wrong native scenario")
    return case


def validate_evidence(root, review):
    """Validate existing producer evidence, then bind every consumed file to manual review."""
    require(root.is_dir() and not is_link(root), "Evidence root must be a real directory")
    root = root.resolve()
    require(review.get("schema_version") == 1, "Unsupported review schema")
    require(isinstance(review.get("reviewed_by"), str) and 1 <= len(review["reviewed_by"]) <= 120,
            "A named manual reviewer is required")
    utc(review.get("reviewed_utc"))
    require(isinstance(review.get("visual_review"), dict) and all(
        review["visual_review"].get(key) is True for key in CHECKS), "Manual visual review is incomplete")
    data = {name: load_json(source_file(root, name)) for name in BASE_FILES if name.endswith(".json")}
    status = data["status.json"]
    required_stages = {"package_integrity", "portable_tests", "toolchain", "configuration",
                       "reconstruction", "build", "capture", "native_tests"}
    stages = status.get("stages", {})
    require(required_stages <= stages.keys() and all(v == "passed" for v in stages.values())
            and not status.get("failure") and not status.get("failures")
            and status.get("capture_cleanup_confirmed") is True, "Run is partial or failed")
    for key, length in (("feature_commit", 40), ("tested_merge_commit", 40), ("upstream_commit", 40),
                        ("patch_sha256", 64), ("demo_patch_sha256", 64)):
        require(isinstance(status.get(key), str) and re.fullmatch(f"[0-9a-f]{{{length}}}", status[key]),
                "Run identity is incomplete")
    native = data["native-tests/native-case-review.json"]
    require(native.get("complete_native_case_evidence") is True and native.get("all_targets_passed") is True
            and type(native.get("expected_count")) is int and native["expected_count"] > 0
            and native.get("passed_count") == native["expected_count"]
            and len(set(native.get("passed", []))) == native["expected_count"], "Native validation is incomplete")
    for key in ("input_errors", "evidence_errors", "lifecycle_errors", "missing", "failed_or_skipped",
                "repeated_outcomes", "unexpected_cases"):
        require(native.get(key) == [], "Native validation contains errors: " + key)
    targets = data["native-tests/native-target-results.json"]
    require(native.get("native_log_sha256") == sha256(source_file(root, "native-tests.log"))
            and native.get("target_results_sha256") == sha256(source_file(root, "native-tests/native-target-results.json"))
            and native.get("base_commit") == status["upstream_commit"]
            and native.get("targets") == targets.get("targets") and targets.get("lifecycle_errors") == [],
            "Native review does not match its original log, target results or upstream identity")
    require(isinstance(targets.get("targets"), list) and len(targets["targets"]) == 5
            and all(t.get("build") == t.get("test") == "passed" for t in targets["targets"]),
            "Require all five native target results")
    sources = native.get("source_identity", [])
    authored = [case for source in sources for case in source.get("cases", [])]
    require(len(sources) == 6 and len(authored) == len(set(authored))
            and set(authored) == set(native["passed"])
            and all(re.fullmatch(r"[0-9a-f]{64}", s.get("sha256", "")) for s in sources),
            "Native passed cases differ from the hashed authored inventory")
    for lane, selection in (("story", STORY), ("qa", QA)):
        identity = data[f"{lane}/capture-identity.json"]
        exact_case(data[f"{lane}/native-xctest-cases.json"], selection)
        runner = data[f"{lane}/emitted-demo-xctest.json"]
        lifecycle = data[f"{lane}/simulator-lifecycle.json"]
        require(identity.get("test_filter") == selection and type(identity.get("xctest_exit_code")) is int
                and identity["xctest_exit_code"] == 0 and type(identity.get("recorder_exit_code")) is int
                and identity.get("xctest_timed_out") is False and identity.get("xctest_supervision_errors") == []
                and identity.get("recorder_exit_code") == 0 and identity.get("recorder_alive_before_stop") is True
                and identity.get("ownership_released") is True and identity.get("private_runner_cleanup") == "released"
                and identity.get("secondary_errors") == [] and not identity.get("recorder_forced_termination")
                and not any(identity.get(k) for k in ("error", "cleanup_error", "recorder_stop_error")),
                "Scenario/recorder finalization is incomplete: " + lane)
        require(lifecycle.get("ownership_released") is True and lifecycle.get("udid") == identity.get("udid")
                and runner.get("udid") == identity.get("udid") and runner.get("test_filter") == selection
                and runner.get("source") == "bazel-9.2-run-script" and type(runner.get("returncode")) is int
                and runner["returncode"] == 0
                and runner.get("timed_out") is False and runner.get("supervision_errors") == [],
                "Scenario ownership or execution proof is incomplete")
        for key, status_key in (("feature_commit", "feature_commit"), ("tested_merge_commit", "tested_merge_commit"),
                                ("feature_patch_sha256", "patch_sha256"), ("demo_patch_sha256", "demo_patch_sha256")):
            require(identity.get(key) == status[status_key], "Evidence comes from different builds")
        times = [utc(identity.get(k)) for k in ("recorder_started_utc", "recording_ready_utc",
                 "recorder_stop_requested_utc", "finished_utc", "cleanup_finished_utc")]
        require(times == sorted(times), "Recorder timestamps are inconsistent")
        require(utc(review["reviewed_utc"]) >= times[-1], "Manual review predates the finished recording")
    identity = data["story/capture-identity.json"]
    built, installed = (data[f"story/{name}-binary-provenance.json"] for name in ("built", "installed"))
    require(installed.get("status") == "matched" and installed.get("udid") == identity["udid"]
            and installed.get("bundle_id") == built.get("bundle_id")
            and installed.get("files") == built.get("files"), "Installed app differs from the built test host")
    files = built.get("files")
    expected_files = {"Info.plist", "Telegram", "Frameworks/TelegramUIFramework.framework/Info.plist",
                      "Frameworks/TelegramUIFramework.framework/TelegramUIFramework",
                      "Frameworks/TelegramCoreFramework.framework/Info.plist",
                      "Frameworks/TelegramCoreFramework.framework/TelegramCoreFramework"}
    require(isinstance(files, list) and len(files) == 6 and {x["path"] for x in files} == expected_files,
            "Require all six executable/Info.plist hashes")
    for entry in files:
        require(re.fullmatch(r"[0-9a-f]{64}", entry.get("sha256", "")) and type(entry.get("bytes")) is int
                and entry["bytes"] > 0, "Invalid compiled app hash")
    screenshots = data["story/screenshots/manifest.json"]
    require(screenshots.get("native_case") == STORY and screenshots.get("native_status") == "Success"
            and screenshots.get("diagnostic") is False, "Screenshots are not successful scenario evidence")
    items = screenshots.get("screenshots", [])
    require(Counter(x.get("name") for x in items) == SCREENSHOTS, "Missing exact named story screenshots")
    require(len({item.get("path") for item in items}) == 4, "Named screenshots reuse a payload path")
    required = set(BASE_FILES)
    for item in items:
        require(isinstance(item.get("path"), str) and re.fullmatch(re.escape(item["name"]) + r"-\d{2}\.(png|jpg)", item["path"]),
                "Named screenshot path differs from its native attachment name")
        path = "story/screenshots/" + item["path"]
        source = source_file(root, path)
        require(sha256(source) == item.get("sha256") and source.stat().st_size == item.get("bytes"),
                "Named screenshot hash mismatch")
        required.add(path)
    pins = review.get("evidence_sha256")
    require(isinstance(pins, dict) and set(pins) == required, "Review must pin every required evidence file, exactly")
    for name, expected in pins.items():
        require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected)
                and sha256(source_file(root, name)) == expected, "Reviewed evidence changed: " + name)
    analysis = data["story/capture-analysis.json"]
    require(analysis.get("sha256") == pins[RAW] and analysis.get("visually_changed_adjacent_frames", 0) >= 10,
            "Raw recording lacks measured source motion")
    events = data["story/action-timeline.json"]
    require(isinstance(events, list) and [e.get("event") for e in events] == EVENTS,
            "Require the exact ordered story markers, without duplicates")
    start, finish = utc(identity["recording_ready_utc"]), utc(identity["recorder_stop_requested_utc"])
    previous = start - 1
    for event in events:
        instant = event.get("utc")
        require(finite(instant) and previous <= instant <= finish + 1, "Action timestamp is outside the take")
        previous = instant
    return root, data


def stream_and_pts(probe, *, square_pixel_geometry_reviewed=False):
    streams = probe.get("streams", [])
    require(len(streams) == 1 and streams[0].get("codec_type") == "video", "Source must contain video only")
    stream = streams[0]
    sar = stream.get("sample_aspect_ratio")
    require(stream.get("codec_name") == "h264" and stream.get("pix_fmt") == "yuv420p"
            and (sar == "1:1" or (sar is None and square_pixel_geometry_reviewed))
            and not stream.get("side_data_list"),
            "Unsupported source encoding, pixel aspect, rotation or HDR side data")
    require(type(stream.get("width")) is int and type(stream.get("height")) is int
            and 720 <= stream["width"] < stream["height"] and stream["height"] >= 1920,
            "Require a sufficiently large native portrait recording")
    color_transform(stream)  # Reject ambiguous/HDR metadata, never silently retag.
    frames = probe.get("frames", [])
    require(2 <= len(frames) <= 100000, "Missing or excessive native frames")
    pts = [float(frame["best_effort_timestamp_time"]) for frame in frames]
    require(all(math.isfinite(p) for p in pts) and all(b >= a for a, b in zip(pts, pts[1:])),
            "Source presentation timestamps are invalid")
    return stream, pts


def color_transform(stream, *, poster=False):
    primaries, transfer = stream.get("color_primaries"), stream.get("color_transfer")
    require(primaries in ("bt709", "smpte432") and transfer in ("bt709", "iec61966-2-1")
            and stream.get("color_space") == "bt709" and stream.get("color_range") in ("tv", "pc"),
            "Unknown/HDR source color metadata; manual color diagnosis is required")
    source_range = "limited" if stream["color_range"] == "tv" else "full"
    target = "primaries=709:transfer=iec61966-2-1:matrix=gbr:range=full,format=gbrp,format=rgb24" if poster else (
        "primaries=709:transfer=709:matrix=709:range=limited,format=yuv420p")
    return f"zscale=primariesin={primaries}:transferin={transfer}:matrixin=709:rangein={source_range}:{target}"


def cut_plan(review, data, probe):
    streams = probe.get("streams", [])
    geometry = review.get("geometry", {})
    square_pixels = False
    if len(streams) == 1 and streams[0].get("sample_aspect_ratio") is None:
        native = data["story/screenshots/manifest.json"].get("screenshots", [])
        matches = [s for s in native if s.get("path") == geometry.get("native_screenshot")]
        square_pixels = (geometry.get("square_pixels_reviewed") is True and len(matches) == 1
                         and matches[0].get("width") == geometry.get("width") == streams[0].get("width")
                         and matches[0].get("height") == geometry.get("height") == streams[0].get("height"))
        require(square_pixels, "Unspecified SAR needs reviewed square-pixel geometry matching a pinned native screenshot")
    stream, pts = stream_and_pts(probe, square_pixel_geometry_reviewed=square_pixels)
    stored = data["story/capture-ffprobe.json"]
    stored_pts = [float(frame["best_effort_timestamp_time"]) for frame in stored.get("frames", [])]
    require(pts == stored_pts and data["story/capture-analysis.json"].get("decoded_frames") == len(pts),
            "Fresh raw frame timestamps differ from captured analysis")
    shots = review.get("shots")
    require(isinstance(shots, list) and 1 <= len(shots) <= 16, "Require 1-16 reviewed cuts")
    previous, plan, beats = 0, [], set()
    for shot in shots:
        a, b = shot.get("first_frame"), shot.get("end_frame")
        require(type(a) is int and type(b) is int and previous <= a < b < len(pts) and pts[b] > pts[a],
                "Cuts must be ordered, non-overlapping original frame intervals")
        require(isinstance(shot.get("shows"), list) and set(shot["shows"]) <= BEATS, "Unknown story beat")
        beats.update(shot["shows"])
        count = math.floor((pts[b] - pts[a]) * 60 + 0.5)
        require(count >= 2, "Cut is shorter than two output frames")
        plan.append({"first_frame": a, "end_frame": b, "start_pts": pts[a], "end_pts": pts[b],
                     "output_frames": count, "shows": shot["shows"]})
        previous = b
    require(beats == BEATS, "Reviewed edit omits required story beats")
    duration = sum(s["output_frames"] for s in plan) / 60
    require(30 <= duration <= 45, "Reviewed edit must be approximately 36 seconds (30-45 seconds)")
    alignment = review.get("alignment", {})
    offset, uncertainty = alignment.get("pts_minus_ready_seconds"), alignment.get("uncertainty_seconds")
    identity = data["story/capture-identity.json"]
    ready = utc(identity["recording_ready_utc"])
    startup = ready - utc(identity["recorder_started_utc"])
    require(alignment.get("manually_reviewed") is True and finite(offset) and abs(offset) <= startup + 2
            and finite(uncertainty) and 0 <= uncertainty <= 1, "Review native PTS/wall-clock alignment first")
    actions = review.get("motion_spans")
    require(isinstance(actions, list) and [(a.get("start_event"), a.get("end_event")) for a in actions]
            == [(1, 2), (4, 5), (8, 9)], "Require both Put Aside motions and Restore in order")
    events, motion = data["story/action-timeline.json"], data["story/capture-analysis.json"].get("motion_frames", [])
    for action in actions:
        a, b = action.get("first_frame"), action.get("last_frame")
        require(type(a) is int and type(b) is int and 0 <= a < b < len(pts)
                and action.get("complete_motion_reviewed") is True, "Motion needs a reviewed original frame span")
        lo = events[action["start_event"]]["utc"] - ready + offset - uncertainty
        hi = events[action["end_event"]]["utc"] - ready + offset + uncertainty
        require(lo <= pts[a] <= pts[b] <= hi and any(s["first_frame"] <= a <= b < s["end_frame"] for s in plan),
                "Cut removes action motion or disagrees with its real action markers")
        require(sum(a <= m.get("frame", -1) <= b for m in motion) >= 3,
                "Action span lacks three measured changed source frames")
    poster = review.get("poster_frame")
    require(type(poster) is int and any(s["first_frame"] <= poster < s["end_frame"] for s in plan),
            "Poster must be an included, manually reviewed working-client frame")
    return {"shots": plan, "duration_seconds": duration, "output_frames": sum(s["output_frames"] for s in plan),
            "poster_frame": poster, "source_stream": stream, "motion_spans": actions,
            "geometry_proof": geometry if square_pixels else {"explicit_source_sar": "1:1"}}


def invoke(command, *, cwd=None, log=None, timeout=900):
    result = subprocess.run([str(x) for x in command], cwd=cwd, capture_output=True, timeout=timeout)
    if log:
        log.write_bytes(result.stderr)
    require(result.returncode == 0, "Media command failed; inspect the local rendering log")
    return result.stdout


def probe_video(ffprobe, path, *, frames=False):
    command = [ffprobe, "-v", "error", "-show_streams", "-show_format", "-count_frames"]
    if frames:
        command += ["-show_frames", "-show_entries", "frame=best_effort_timestamp_time"]
    return json.loads(invoke(command + ["-of", "json", path]))


def composition():
    # Both labels are outside the fitted native portrait. No UI pixel is covered.
    return ("setsar=1,scale=w=1100:h=1664:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,"
            "pad=1920:1920:(ow-iw)/2:(oh-ih)/2:color=0x151922,"
            "drawtext=fontfile=font.ttf:text='Draft Pocket':fontcolor=white:fontsize=48:x=(w-tw)/2:y=44,"
            "drawtext=fontfile=font.ttf:text='WizardLoop | Fictional offline demo | local enqueue only':"
            "fontcolor=0xd4d8e0:fontsize=24:x=(w-tw)/2:y=1842")


def video_filter(plan):
    shots = plan["shots"]
    graph = ["[0:v]split=" + str(len(shots)) + "".join(f"[s{i}]" for i in range(len(shots)))]
    for i, shot in enumerate(shots):
        # Include the exclusive boundary frame as a PTS sentinel for fps; trim
        # it out after cadence conversion. PTS is translated, never accelerated.
        graph.append(f"[s{i}]trim=start_frame={shot['first_frame']}:end_frame={shot['end_frame'] + 1},"
                     f"setpts=PTS-STARTPTS,fps=60:start_time=0:round=near,trim=end_frame={shot['output_frames']}[c{i}]")
    graph.append("".join(f"[c{i}]" for i in range(len(shots))) + f"concat=n={len(shots)}:v=1:a=0,"
                 + color_transform(plan["source_stream"]) + "," + composition() + "[out]")
    return ";".join(graph)


def faststart(path):
    positions = {}
    length = path.stat().st_size
    with path.open("rb") as source:
        while source.tell() < length:
            position = source.tell()
            header = source.read(8)
            require(len(header) == 8, "Truncated MP4 atom")
            size, kind = struct.unpack(">I4s", header)
            header_size = 8
            if size == 1:
                large = source.read(8)
                require(len(large) == 8, "Truncated MP4 extended atom")
                size, header_size = struct.unpack(">Q", large)[0], 16
            if size == 0:
                size = length - position
            require(size >= header_size and position + size <= length, "Invalid MP4 atom bounds")
            if kind in (b"moov", b"mdat"):
                require(kind not in positions, "Unexpected repeated MP4 media/index atom")
                positions[kind] = position
            source.seek(position + size)
    require(b"moov" in positions and b"mdat" in positions and positions[b"moov"] < positions[b"mdat"],
            "MP4 is not faststart")


def render(raw, plan, output, font, ffmpeg, ffprobe):
    """Low-level renderer; the CLI always runs the successful-evidence gate first."""
    require(not output.exists() and output.parent.is_dir(), "Output must be a fresh directory under an existing parent")
    output.mkdir()
    try:
        with tempfile.TemporaryDirectory(prefix="draft-pocket-export-") as temporary:
            working = Path(temporary)
            shutil.copyfile(font, working / "font.ttf")
            movie = output / "demo.partial.mp4"
            invoke([ffmpeg, "-nostdin", "-v", "error", "-i", raw, "-filter_complex_threads", "1",
                    "-filter_complex", video_filter(plan), "-map", "[out]", "-an", "-map_metadata", "-1",
                    "-c:v", "libx264", "-threads", "2", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
                    "-movflags", "+faststart", movie], cwd=working, log=output / "render.log")
            probe = probe_video(ffprobe, movie)
            streams = probe.get("streams", [])
            require(len(streams) == 1, "Export unexpectedly contains extra/audio streams")
            stream = streams[0]
            expected = {"codec_name": "h264", "width": 1920, "height": 1920, "pix_fmt": "yuv420p",
                        "color_primaries": "bt709", "color_transfer": "bt709", "color_space": "bt709",
                        "color_range": "tv", "avg_frame_rate": "60/1", "sample_aspect_ratio": "1:1",
                        "nb_read_frames": str(plan["output_frames"])}
            require(all(stream.get(k) == v for k, v in expected.items()), "Encoded movie failed exact format/frame verification")
            require(abs(float(stream["duration"]) - plan["duration_seconds"]) < 1 / 60,
                    "Encoded duration changed the reviewed real-time edit")
            faststart(movie)
            for name, square in (("poster-native.partial.png", False), ("poster.partial.png", True)):
                filters = (f"select=eq(n\\,{plan['poster_frame']})," + color_transform(plan["source_stream"], poster=True)
                           + ("," + composition() if square else ""))
                invoke([ffmpeg, "-nostdin", "-v", "error", "-i", raw, "-vf", filters,
                        "-frames:v", "1", "-fps_mode", "passthrough", "-an", "-map_metadata", "-1",
                        output / name], cwd=working, log=output / (name + ".log"))
                picture = probe_video(ffprobe, output / name)["streams"][0]
                dimensions = (1920, 1920) if square else (plan["source_stream"]["width"], plan["source_stream"]["height"])
                require(picture.get("codec_name") == "png" and picture.get("nb_read_frames") == "1"
                        and (picture.get("width"), picture.get("height")) == dimensions, "Poster validation failed")
            return probe
    except BaseException:
        (output / "export-failed.txt").write_text("Export failed. Nothing in this directory is approved for publication.\n", encoding="utf-8")
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--font", type=Path, required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        binaries = [shutil.which(str(binary)) for binary in (args.ffmpeg, args.ffprobe)]
        require(all(binaries), "FFmpeg and ffprobe must be installed local executables")
        args.ffmpeg, args.ffprobe = (str(Path(binary).resolve()) for binary in binaries)
        require(args.font.is_file() and not is_link(args.font), "Supply a regular, licensed local font file")
        require(not is_link(args.review), "Review must not be a link")
        review_hash = sha256(args.review)
        review = load_json(args.review)
        root, data = validate_evidence(args.evidence, review)
        raw = source_file(root, RAW)
        probe = probe_video(args.ffprobe, raw, frames=True)
        plan = cut_plan(review, data, probe)
        if args.check_only:
            print(json.dumps({"status": "eligible_for_render", "duration_seconds": plan["duration_seconds"],
                              "raw_sha256": review["evidence_sha256"][RAW]}))
            return 0
        require(args.output is not None, "--output is required unless --check-only")
        output = args.output.absolute()
        require(not output.resolve().is_relative_to(root) and not root.is_relative_to(output.resolve())
                and not is_link(output.parent), "Output must be outside the evidence tree")
        result = render(raw, plan, output, args.font.resolve(), args.ffmpeg, args.ffprobe)
        validate_evidence(root, review)  # Detect changed source/sidecars before producing the final receipt.
        require(sha256(args.review) == review_hash, "Review changed during export")
        promotions = {"demo.mp4": "demo.partial.mp4", "poster.png": "poster.partial.png",
                      "poster-native.png": "poster-native.partial.png"}
        manifest = {"schema_version": 1, "status": "rendered_requires_final_visual_review", "review_sha256": review_hash,
                    "review": review, "plan": plan, "output_probe": result,
                    "source_motion_analysis": data["story/capture-analysis.json"],
                    "font_sha256": sha256(args.font),
                    "tools": {name: invoke([binary, "-version"]).decode("utf-8", "replace").splitlines()[0]
                              for name, binary in (("ffmpeg", args.ffmpeg), ("ffprobe", args.ffprobe))},
                    "outputs": {name: sha256(output / partial) for name, partial in promotions.items()},
                    "cadence": "60 fps encoding uses source frame duplication/drop only; it is not proof of native 60 fps. No interpolation or speed change.",
                    "poster": "Real selected native frame, converted to sRGB/BT.709 primaries; native dimensions also retained.",
                    "publication": "Review final movie, source motion and poster visually before publishing. No automatic publication."}
        receipt = output / "export-manifest.partial.json"
        receipt.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        for name, partial in promotions.items():
            (output / partial).rename(output / name)
        receipt.rename(output / "export-manifest.json")
        print(json.dumps({"status": manifest["status"], "output": str(output)}))
        return 0
    except (ExportError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print("Export refused: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
