# 0065 — Download Apple's speech model from the menu, after a click

**Status:** accepted (human direction 2026-12-22, product mode, docs/launch.md § P). Merged without deep review.
Onboarding will later own this offer; the menu keeps it as the fallback.

## Context

On a Mac where SpeechTranscriber supports the locale but its model isn't installed (`hc-stt-check probe`:
`en_IN assets=supported`, `unavailable assets_not_installed`), push-to-talk only said "On-device speech isn't
ready on this Mac." `RealSpeechProbe` reads `AssetInventory.status` and never downloads (F093, F117: download only
after consent). There was no way to get the model from inside handcuffs, and after an outside install the client
still refused until restarted (the hello never advertised `on_device_stt`, and a failed probe was cached).

## Decision

- **Where.** The menu-bar app downloads, in exactly one file: `HCMenuBar/SpeechAssets.swift` (imports Speech;
  names AssetInventory, the two modules, `assetInstallationRequest`, `downloadAndInstall`). No analyzer, audio or
  microphone (G-V3 and the F093 scan allow that one path for those tokens only; downloads stay banned in HCAudio and
  everywhere else). Apple's assets are system-wide and shared between apps, so the client sees them installed. This
  avoids a three-hop app → brain → client protocol change.
- **Consent.** `SpeechSetupModel` (HCAppCore, tested with a fake) reads status at launch, on menu open and on a
  speech refusal; reading never downloads. The menu row "Download speech for English (India) from Apple" (the
  locale's display name, the source) is the only thing that calls `download()`. The API exposes no size, so none is
  shown (F117 "size where possible").
- **Progress and errors.** "Downloading speech… 40%" from `AssetInstallationRequest.progress.fractionCompleted`
  (KVO), then "Speech ready". A failure reads "Couldn't download speech. Check your internet and try again." and the
  download row stays so a second click retries.
- **Which model.** The transcriber with the client's exact configuration when supported, else DictationTranscriber.
  If either is already installed, no offer.
- **No restart.** The client advertises `on_device_stt` when a model is usable *or* downloadable
  (`assets_not_installed` / `assets_downloading`), so the brain forwards presses; the controller caches only a usable
  probe, so each refused press re-probes. After the download the next ⌃⌥V listens.
- **PTT line.** A speech refusal (`stt_assets_not_installed`, `stt_assets_downloading`, `no_client_voice`) shows the
  menu's offer or progress instead of "isn't ready" when the app has one.

## Docs checked (2026-12-22, Command Line Tools macOS SDK 27.3, Swift 6.4.4)

- https://developer.apple.com/documentation/speech/assetinventory
- https://developer.apple.com/documentation/speech/assetinventory/assetinstallationrequest(supporting:) — returns
  nil when installed; auto-reserves the locale; throws if unsupported or no reservation is left (max 5 here).
- https://developer.apple.com/documentation/speech/assetinstallationrequest — `progress` (ProgressReporting),
  `downloadAndInstall()` returns after the first attempt; the system retries later on connectivity errors.
- https://developer.apple.com/documentation/speech/speechtranscriber,
  https://developer.apple.com/documentation/speech/dictationtranscriber — `supportedLocale(equivalentTo:)`.

## Consequences

- The app now links Speech (asset inventory only). The reservation is the app's; the client uses the shared assets.
- Residual: an unused reservation may be dropped by the system later; the menu offers the download again then.
