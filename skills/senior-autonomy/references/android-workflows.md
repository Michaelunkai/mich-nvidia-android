# Android workflows

## Apps and UI

1. Probe `codex-android capabilities`, resolve the app label, and launch the resolved component.
2. Confirm the foreground package, capture fresh elements, and target text, content description, resource ID, class, and state before using coordinates.
3. After every action, require a fresh package or UI postcondition. Re-query after navigation because third-party layouts change.
4. For apps such as Facebook, Tinder, Photos, Chrome, or Settings, build the workflow from the current UI rather than hard-coding yesterday's positions. Handle account, permission, CAPTCHA, biometric, purchase, and confirmation screens as explicit external states.
5. Perform posting, messaging, matching, liking, deleting, purchasing, or other consequential actions only when the current user request includes that outcome; do not infer it merely from opening the app.

Use bounded `codex-android sequence` workflows only when each step has a selector or postcondition. Preserve screenshots and exact failure evidence when a third-party update changes the UI.

For a supported deep link or explicit component, use `codex-protocol intent --json '<object>'` so the action, package/component, URI, MIME type, categories, flags, and scalar extras remain typed instead of shell-quoted. Still verify the resulting foreground package and screen; third-party deep-link contracts can change.

## Gallery and visual discovery

Start with `codex-gallery capabilities`, then narrow MediaStore candidates by collection, date, folder, name, MIME type, dimensions, or size. Use pagination or a complete exported manifest for large sets.

MediaStore metadata cannot identify what an image depicts. For visual requests, inspect a bounded candidate set with the available image/OCR capability or navigate an installed gallery's on-device People/search feature semantically. Face detection locates faces but does not identify a person; report which method supplied a match and never present metadata alone as facial recognition.

## Headless downloads and Chrome files

- Resolve an official or otherwise appropriate direct source with `codex-search` and `codex-fetch`.
- Download with `codex-download` or `codex-acquire` to the requested destination, retaining provenance and a checksum. This avoids opening Chrome.
- To find files Chrome already downloaded, inspect the Android Downloads collection or shared `Download` directory with `codex-fs`/MediaStore before opening Chrome.
- Open a visible browser only for a site flow that cannot be completed headlessly or when the user asks to see it.

## APK installation

1. Establish source provenance and compute the downloaded APK checksum.
2. Inspect package, version, and signer before installation.
3. Use `codex-install` so the Shizuku/package-manager route can stage the exact APK without a visible installer when Android authorizes it.
4. Read back `pm path`, version, signer, and installed APK checksum; remove only the exact staging files.
5. If Android returns a pending-user-action or permission boundary, report that exact state. Do not claim a silent install succeeded until package readback proves it.
