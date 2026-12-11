# Draft Pocket handoff

Latest [Mac run 48693942272](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/48693942272), at `156ae815`, passed the system graphics check and reconstruction, then failed the full Telegram build after 1,241.975 s in Bazel: the readonly `selectionAffinity` declaration conflicts with UITextInput's inherited readwrite property. No native suite or Telegram story ran. The preserved system-UI clip is not a feature demo. The candidate getter rename preserves the real scalar readback and has passed source review; it still requires Bazel/native verification.

The [focused editor run](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/48688976856) on `c46de92c` passed all four real iOS Simulator cases, including engine caret affinity at an unchanged offset; this separate SwiftPM pass did not establish Bazel module compatibility. The latest [Linux run](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/48693475344), on `156ae815`, passed its 331-case suite in 12.769 s with one skipped FFmpeg-render class, both actual Bazel probes and every clean/repeated reconstruction. The earlier exact Windows run on `1ee331f3` passed 324 cases in 256.357 s with 15 platform skips and a successful real synthetic FFmpeg render. The full-client suite and story remain incomplete.

Status: implementation draft; no approved production capture.

The user selected a fictional `@wizardloop` conversation for the main demo. Keep the fixture visibly labelled offline and synthetic. It must run the production chat controller, composer and Pocket storage in a dedicated local account; it must not resolve the real username or connect to a real account.

- Repository: https://github.com/WizardLoop/telegram-draft-pocket
- Source branch: https://github.com/WizardLoop/telegram-draft-pocket/tree/feature/draft-pocket
- Draft PR: https://github.com/WizardLoop/telegram-draft-pocket/pull/1
- Target branch: `main`; do not merge until the reconstructed client builds and runs.
- Telegram base: `279f89e4d4f63f17227bf877dc3d8990f22ecd58`.
- Feature commit: use the immutable PR head SHA, not the mutable branch name.
- Patch hash: read `feature.patch.sha256` in `Integration/files.json`; record it again beside a future capture.
- Completed demo, continuous scenario proof, poster and masters: **not produced**. The original failed-launch recording from run `43329950073` is retained as diagnostic evidence; see [Media](../Media/README.md). It must not be presented as a working demo.
- Approved media: none supplied; `Demo/Assets/manifest.json` records the actual inventory.

Follow [integration](../Integration/README.md), [testing](TESTING.md), [CI](CI.md), and [demo](../Demo/README.md) instructions. Do not present a failed CI run's evidence archive as a working demo.

## Validation handoff, December 11

Earlier [Mac run 44639922191](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/44639922191), at `b114fc4d0011a248ac62cd41f0315eccc1a30683`, failed. App/UI builds passed in 4,855.618/80.617 s. Capture stopped at the 30-second framebuffer check before recorder or story XCTest. Native results were 58/65 passed, five hosted affinity failures, one Postbox case interrupted by a SQLite assertion and one case not started. The same source passed all 298 portable cases in 11.341 s, both real Bazel emission probes and reconstruction on [Linux run 44639545971](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/44639545971).

The original job log is preserved under `.local/evidence/macos-44639922191/`, 1,405,487 bytes, SHA-256 `c9ea1b24957b243776cf520e561176feaa410f907b4c5a50b5c44c1b302976ed`. Artifact `14592346376` uploaded 63 files/1,892,941 bytes, SHA-256 `16b51aca8ac17152100afd879e5a75293b1c8524868a3f3595df196192b5f765`, but no original ZIP was preserved and recovery returned 404. The bounded watcher reached its deadline; its earlier successful small-archive preservation did not guarantee this run's recovery. No new movie exists.

The last actual story remains `7321a967` / `43986695173`: the reminder was typed and the first Put Aside tapped, then its disappearance wait failed. The operation's cause is unproven and no later story or QA completed. The old `a940306` 64/65 result and failed-launch movie remain separate historical evidence.

The native affinity correction passed the four-case editor lane, but the full Bazel import rejected its readonly property redeclaration. A differently named getter is the current narrow candidate. The fixture cleanup and complete five-target suite still need current full-client execution. Before acceptance, require all 66 current Bazel cases, successful story and QA takes, installed-binary identity, original movie/frame timing and confirmed cleanup. Preserve each original artifact promptly; one-day retention remains unchanged. System-only graphics proof is not a Telegram demo.

## Shot list for the future real capture

| Approximate edit time | Action |
|---|---|
| 0–6 s | Fictional `@wizardloop` chat and long formatted draft |
| 6–10 s | Incoming quick question, Put Aside through the actual control |
| 10–16 s | Short answer typed and sent through the real composer |
| 16–23 s | Pocket opens showing two separately saved cards |
| 23–31 s | Restore long draft, show preserved formatting, continue editing |
| 31–36 s | Send and settle; subtle WizardLoop credit in the edit |

Keep a separate uninterrupted take containing the whole interaction and QA takes of swap and restart. Main transitions should settle in approximately 220–320 ms without excessive overshoot; this remains a target, not a measurement. Reduce Motion should use a short fade. Inspect interruption cleanup, keyboard continuity, theme changes and no lingering snapshots.

Target delivery: approximately 36 s, 1920×1920 H.264 MP4, SDR Rec.709, yuv420p, no audio, faststart. Preserve native UI aspect ratio and original capture. Do not claim 60 fps until source frame timestamps and motion frames prove it. No frame interpolation can supply that evidence.

Do not contact Telegram Designers, publish a release, alter account entitlements, upload sticker packs or send to real people as part of this handoff. Large source captures belong in bounded artifact storage, not Git history or an unplanned LFS migration.
