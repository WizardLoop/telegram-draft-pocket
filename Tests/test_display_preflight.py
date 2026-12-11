"""Graphics preflight must decode real changing frames and clean up before a build."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import sys

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("display_preflight", SCRIPTS / "check-simulator-display.py")
display = importlib.util.module_from_spec(spec)
spec.loader.exec_module(display)


class DisplayPreflightTests(unittest.TestCase):
    def test_decoding_rejects_empty_truncated_static_and_noise_only_output(self):
        dark = bytes(1024)
        gradient = bytes(range(256))*4
        stream = {"codec_type":"video","codec_name":"h264","width":1206,"height":2622}
        with tempfile.TemporaryDirectory() as d:
            movie = Path(d) / "sample.mov"
            movie.write_bytes(b"x")
            for sample, ok in ((b"",False), (gradient,False), (gradient*2,False),
                               (gradient+gradient[:-1],False), (dark+bytes([1])*1024,False),
                               (dark+gradient,True)):
                with self.subTest(length=len(sample), ok=ok), mock.patch.object(display.package, "run",
                    side_effect=[json.dumps({"streams":[stream]}).encode(), sample]):
                    if ok:
                        self.assertEqual(display.verify_movie(movie)["decoded_sample_frames"], 2)
                    else:
                        with self.assertRaises(display.package.PackageError):
                            display.verify_movie(movie)

    def test_failure_retains_both_primary_and_cleanup_errors_and_refuses_build(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(display, "SimulatorSession") as factory:
            out = Path(d) / "probe"
            session = factory.return_value
            session.create.return_value = "synthetic-device"
            session.ownership_released = False
            session.evidence = {"phases":[]}
            session.probe_framebuffer.side_effect = display.package.PackageError("no screenshot")
            session.cleanup.side_effect = display.package.PackageError("shutdown timed out")
            with mock.patch.object(display, "record_probe") as record, self.assertRaises(display.package.PackageError):
                display.check(out, "iPhone 17", "27.0")
            record.assert_not_called()
            session.boot_for_graphics.assert_called_once()
            session.boot.assert_not_called()
            report = json.loads((out / "display-result.json").read_text())
            self.assertEqual((report["status"],report["error"],report["cleanup_error"]),
                             ("failed","no screenshot","shutdown timed out"))
            self.assertFalse(report["ownership_released"])

    def test_graphics_boot_still_requires_pixels_and_verified_recording_before_success(self):
        for movie_error in (None, display.package.PackageError("movie lacks changing frames")):
            with self.subTest(movie_error=movie_error), tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(display, "SimulatorSession") as factory:
                out = Path(d) / "probe"
                session = factory.return_value
                session.create.return_value = "synthetic-device"
                session.ownership_released = True
                session.evidence = {"phases": [], "framebuffer": {"width": 1206, "height": 2622}}
                session.attach_mock(mock.Mock(), "boot_for_graphics")
                session.attach_mock(mock.Mock(), "probe_framebuffer")
                def recording(actual_session, directory):
                    self.assertIs(actual_session, session)
                    self.assertLess(session.method_calls.index(mock.call.boot_for_graphics()),
                                    session.method_calls.index(mock.call.probe_framebuffer()))
                    if movie_error:
                        raise movie_error
                    return {"width": 1206, "height": 2622, "decoded_sample_frames": 2}
                with mock.patch.object(display, "record_probe", side_effect=recording) as record:
                    if movie_error:
                        with self.assertRaises(display.package.PackageError):
                            display.check(out, "iPhone 17", "27.0")
                    else:
                        display.check(out, "iPhone 17", "27.0")
                session.boot.assert_not_called()
                record.assert_called_once()
                session.cleanup.assert_called_once()
                report = json.loads((out / "display-result.json").read_text())
                self.assertEqual(report["status"], "failed" if movie_error else "passed")
