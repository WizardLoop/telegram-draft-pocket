# Capture evidence

No completed `demo.mp4`, poster or master exists. Latest [Mac run 48693942272](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/48693942272), at `156ae815`, passed the system graphics check and reconstruction, then failed the full Telegram build after 1,241.975 s in Bazel: the readonly `selectionAffinity` declaration conflicts with UITextInput's inherited readwrite property. No native suite or Telegram story ran. The preserved system-UI clip is not a feature demo. See [TESTING](../docs/TESTING.md) for build diagnostics and original evidence.

The last actual recording attempt, [run 43986695173](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/43986695173), at `7321a967`, reached actual reminder entry and the first Put Aside tap, then failed the 15-second wait for the sheet to disappear. The recording driver reported retaining raw evidence, but artifact `14289758795` expired before download. Its 53 files/24,487,919 bytes had upload SHA-256 `57c95ded7fa25148c921008cc3fea6cf4182827b4f14d43db958f004b15a63c9`; no original ZIP or new movie is preserved, and its media quality/cadence cannot be reviewed. The original decoded job log remains under `.local/evidence/macos-43986695173/`, 1,257,069 bytes, SHA-256 `55c20ffd3c166e4ab0f12310c0bf5a677c904236d8b58f8635cba07a20e36597`.

Earlier [run 43329950073](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/43329950073), at `a940306`, produced an original continuous recording of a failed launch: the app disappeared before its Pocket entrypoint appeared. This is failure evidence, not a working demo.

The original is preserved locally at `.local/evidence/macos-43329950073/unpacked/story/draft-pocket-continuous-raw.mov`, with SHA-256 `193a25a65ec37d34c0ee8ef74531c814dbffb4980aebf96159e742d69074304d`. Measured dimensions are 1206×2622; 279 frames span 432.798333 seconds by presentation timestamps. Only 25 adjacent frames changed, and the maximum timestamp gap is 213.196667 seconds. No 60 fps result is established. The unmodified ZIP and metadata are also retained locally; GitHub artifact `13999591921` used one-day retention. See [TESTING](../docs/TESTING.md) for provenance and failure details.

Current native/fixture/export corrections do not establish a repaired first Put Aside. The latest system-only probe launches Apple Settings: 1206×2622, H.264, 44 frames over 4.406667 s, average `6600/661` fps (about 9.985). It demonstrates recording on that disposable device, not Telegram interaction or native 60 fps. Its untouched 201,077-byte movie remains under `.local/evidence/macos-48693942272/unpacked/display-preflight/`, SHA-256 `ffb1955633cb66d79732ea78a81a96c8f3a1ab9184e0f1540bf83cee35ee576b`. It cannot be used as production story evidence.

Capture still requires framebuffer, recorder, native-case, scenario and installed-binary proof; a failed take is never synthesized or retimed into success. The bounded watcher preserved the latest 4,326,215-byte, 36-file archive and original log. One-day retention requires prompt preservation.

The desired final edit is approximately 36 seconds, 1920×1920, H.264 MP4, SDR Rec.709, yuv420p, no audio stream, faststart. Preserve the original native-resolution `simctl io recordVideo` take separately. Do not stretch the UI to square or call a 30→60 fps conversion a native 60 fps recording.

For every real capture, record the feature commit, upstream commit, patch SHA-256, exact installed executable hash, Xcode/iOS versions, simulator device/runtime, source resolution and frame timestamps. `ffprobe` timestamps and the pinned upstream `tools/animation_sheet.py` must be used to inspect motion frames and intervals. Nominal export fps does not prove smooth interaction.

Artifacts from an attempted CI run may contain only build/failure evidence. A successful artifact upload is not evidence that a simulator build or capture passed. See [TESTING](../docs/TESTING.md).

[Production export guide](EXPORT.md) covers source frame review, cut selection, colour conversion, final output checks and preservation of the continuous original.
