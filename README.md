# Draft Pocket

Put an unfinished Telegram iOS message aside, answer a quick question, and return to the draft.

**Implementation draft.** Latest [Mac run 48691351826](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/48691351826), at `1ee331f3`, stopped at the early Simulator display check: bootstatus exceeded its 300-second bound before reconstruction, app build, native tests or capture. The owned device was cleaned up successfully. Its original archive and log are preserved; no new movie was produced. The last actual story, at `7321a967`, still did not finish its first Put Aside. The source remains in [Draft PR #1](https://github.com/WizardLoop/telegram-draft-pocket/pull/1) on [`feature/draft-pocket`](https://github.com/WizardLoop/telegram-draft-pocket/tree/feature/draft-pocket), pending review into `main`.

## Demo

No completed story video or poster is available. The original failed-run movie and its frame measurements are preserved as diagnostic evidence; they do not demonstrate the requested interaction. [Capture status](Media/README.md) and [handoff](docs/DOT_HANDOFF.md) identify the remaining work. This repository does not include a mock chat or fabricated capture.

The [focused editor run](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/48688976856) on `c46de92c` passed all four real iOS Simulator cases, including engine caret affinity at an unchanged offset. The latest [Linux run](https://github.com/WizardLoop/telegram-draft-pocket/actions/runs/48690767735), on `1ee331f3`, passed its 323-case suite in 10.930 s with one skipped FFmpeg-render class, both actual Bazel probes and every clean/repeated reconstruction. The exact local Windows run passed 324 cases in 256.357 s with 15 platform skips; its real synthetic FFmpeg render ran successfully. These checks do not establish a successful Telegram story or complete current Postbox/full-client suite.

## The interaction

You are writing a long formatted message when a quick question arrives. Open Draft Pocket, use **Put Aside**, send the short answer, then restore your original draft. If the composer already contains another draft, restoring swaps it into the pocket. Delete offers Undo. The optional demo uses a fictional `@wizardloop` conversation, with local enqueue only and no network delivery.

## Implemented source and current limits

- Account/peer/topic-local Postbox storage, versioned records, stable card IDs and a 20-card product limit without eviction.
- Atomic pocket/active-draft transfers with revision checks, safe swap, Delete/Undo and restart recovery of pending deletes.
- Canonical rich content, structural selection, custom-emoji file metadata, reply/quote and local composer-state persistence.
- Native composer entry and list, local English/Hebrew strings, accessibility labels, theme and Reduce Motion handling.
- Durable media archives, transactional owners for cards/Undo/active drafts/pending messages, and explicit recovery of interrupted composer sends; byte-retention and lifecycle cases passed at `a940306`.

Media transfers require complete, verified resource bytes before the composer can be cleared. Missing or unsupported resources are refused. Earlier revision `a940306` passed 64/65 native cases, including all media tests; one hosted affinity case failed. The later affinity correction failed at `b114fc4d` because UIKit does not implement the forwarded setter; the replacement passed the separate iOS editor check. The five full-client groups still need verification on this revision. Three legacy UIKit cases passed separately. The full-client story and visual QA remain outstanding. See [test evidence](docs/TESTING.md) and [limitations](docs/LIMITATIONS.md).

Pocket cards remain on this device; the active draft uses Telegram's existing synchronization. No server API or Pocket cloud sync is added. Secret Chats, sent-message editing, unfinished recordings and independent forms are excluded.

## Repository contents

`submodules/` contains only new native source/tests in their upstream target paths. `Integration/telegram-ios.patch` contains edits to existing upstream files. `Integration/BASE.json` and `files.json` pin the base and hashes. Scripts reconstruct and verify an independent local client checkout. The full Telegram client and its history are not included.

`Demo/Overlay` and `Integration/demo.patch` supply the separate debug Simulator fixture. The demo drives the same chat controller, Pocket transactions and UI as normal use. It never seeds Pocket cards or acknowledges fictitious network delivery.

## Quick start

Requires Git, Python 3.10+ and Bash (or invoke `python scripts/package.py` directly on Windows).

```sh
git clone --branch feature/draft-pocket https://github.com/WizardLoop/telegram-draft-pocket.git
cd telegram-draft-pocket
bash scripts/test.sh
bash scripts/bootstrap-telegram.sh "/path/to/new/telegram-ios"
bash scripts/check-integration.sh "/path/to/new/telegram-ios"
```

The base is **`279f89e4d4f63f17227bf877dc3d8990f22ecd58`**, Telegram iOS 13.1.2, Xcode 27.1, macOS 27, Bazel 9.2.0. Bootstrap refuses an existing destination; reconstruction preflights the entire package before editing. The check command applies the feature to that clean checkout and verifies every resulting hash.

## Build and test

For a Simulator build, bootstrap a separate checkout with `--submodules`, reconstruct it, and supply your own local app configuration:

```sh
bash scripts/build-simulator.sh "/path/to/new/telegram-ios" \
  --configuration "/private/path/local-configuration.json" \
  --cache "/path/to/bazel-cache" --build-number 1001
bash scripts/test.sh --native --checkout "/path/to/new/telegram-ios" \
  --configuration "/private/path/local-configuration.json" --cache "/path/to/bazel-cache"
```

This is not a credential-free one-command app build. Packaging checks can run on Windows/Linux; iOS validation requires the pinned Apple toolchain. [Manual GitHub Actions instructions](docs/CI.md) cover the compatible standard `xcode-27` runner, owner configuration, real failure artifacts and capture blockers. No paid Mac service is used.

The separate manual `editor` lane runs three legacy UIKit selection cases and a same-offset engine caret-affinity check without Telegram credentials or a full-client build. Its native results are reported independently from the five Bazel targets and the full-client demo.

## Documentation

- [Integration and export](Integration/README.md)
- [Actual test results and remaining QA](docs/TESTING.md)
- [Limitations](docs/LIMITATIONS.md)
- [CI experiment](docs/CI.md)
- [Demo preparation](Demo/README.md) and [Dot handoff](docs/DOT_HANDOFF.md)

## Credits and license

Draft Pocket by WizardLoop, integrated with Telegram iOS. Independent work; not an official Telegram feature. GPL-2.0-or-later, preserving upstream rights. See [LICENSE](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md). Presentation references inspired packaging/transparency; their code and media were not copied.
