#!/usr/bin/env python3
"""Exercise actual Simulator graphics on this runner before building Telegram."""

import argparse
import json
from pathlib import Path
import signal
import subprocess
import sys
import time

import package
from simulator import SimulatorSession, wait_for_recorder


def verify_movie(path):
    if not path.is_file() or path.stat().st_size == 0:
        raise package.PackageError("Display preflight produced no video")
    meta = json.loads(package.run(["ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,width,height", "-of", "json", path], timeout=30))
    streams = meta.get("streams", [])
    if len(streams) != 1 or streams[0].get("codec_type") != "video" or streams[0].get("codec_name") != "h264":
        raise package.PackageError("Display preflight did not produce one H.264 video stream")
    pixels = package.run(["ffmpeg", "-v", "error", "-i", path, "-an", "-vf", "scale=32:32",
        "-fps_mode", "passthrough", "-frames:v", "180", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"], timeout=30)
    frames = [pixels[i:i+1024] for i in range(0, len(pixels), 1024)]
    if (len(frames) < 2 or len(frames[-1]) != 1024 or
            not any(max(f) - min(f) >= 8 for f in frames) or
            not any(sum(abs(x-y) for x, y in zip(a,b)) >= 1024 for a,b in zip(frames, frames[1:]))):
        raise package.PackageError("Display preflight movie lacks decoded, visibly changing frames")
    return {**streams[0], "decoded_sample_frames": len(frames), "bytes": path.stat().st_size}


def record_probe(session, directory):
    movie = directory / "system-display-probe.mov"
    log = directory / "recorder.log"
    with log.open("xb") as stream:
        recorder = subprocess.Popen(["xcrun", "simctl", "io", session.udid, "recordVideo", "--codec=h264", str(movie)],
            stdout=stream, stderr=subprocess.STDOUT)
        try:
            wait_for_recorder(recorder, log)
            # Draw actual system UI on this disposable device. No account, app build,
            # network, test data or permission prompts enter the preflight.
            time.sleep(1)
            package.run(["xcrun", "simctl", "launch", session.udid, "com.apple.Preferences"], timeout=45)
            time.sleep(2)
            if recorder.poll() is not None:
                raise package.PackageError("Display preflight recorder exited before the intentional stop")
            recorder.send_signal(signal.SIGINT)
            if recorder.wait(timeout=30) != 0:
                raise package.PackageError("Display preflight recorder could not finalize the movie")
        finally:
            if recorder.poll() is None:
                recorder.kill()
                recorder.wait(timeout=10)
    return verify_movie(movie)


def check(directory, device_type, os_version):
    directory.mkdir(parents=True, exist_ok=False)
    session = SimulatorSession(directory, device_type=device_type, os_version=os_version, label="display-preflight")
    result = {"purpose": "System graphics probe only. No Telegram app or feature scenario was recorded.",
              "status": "running", "device_type": device_type, "os_version": os_version}
    try:
        result["udid"] = session.create()
        session.prepare_framebuffer()
        session.boot_for_graphics()
        session.probe_framebuffer()
        result["movie"] = record_probe(session, directory)
        screen = session.evidence["framebuffer"]
        if (result["movie"]["width"], result["movie"]["height"]) != (screen["width"], screen["height"]):
            raise package.PackageError("Preflight movie dimensions differ from the owned framebuffer")
    except (package.PackageError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        result["error"] = str(error)
    finally:
        try:
            session.cleanup()
        except (package.PackageError, OSError) as error:
            result["cleanup_error"] = str(error)
        result["ownership_released"] = session.ownership_released
        result["status"] = ("passed" if session.ownership_released and "movie" in result and
                            "error" not in result and "cleanup_error" not in result else "failed")
        (directory / "display-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        # Fixed lifecycle phase names and durations survive expiry of the original ZIP.
        print("Simulator display phases:", [(p["name"], p["status"], p.get("elapsed_seconds"))
              for p in session.evidence["phases"] if not p["name"].startswith("health-")], flush=True)
        print(json.dumps(result), flush=True)
    if result["status"] != "passed":
        raise package.PackageError("Actual Simulator display preflight failed before app build")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--device-type", required=True)
    parser.add_argument("--os-version", required=True)
    args = parser.parse_args()
    try:
        check(args.artifacts, args.device_type, args.os_version)
    except (package.PackageError, OSError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
