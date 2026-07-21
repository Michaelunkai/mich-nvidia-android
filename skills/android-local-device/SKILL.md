---
name: android-local-device
description: Inspect and operate the user's local Android device through the isolated NVIDIA runtime. Use for gallery/photos/media, shared storage, installed apps, UI automation, clipboard, notifications, camera, microphone, contacts, location, sensors, package operations, or any request that depends on data or apps on this Android device.
---

# Android Local Device

Use the installed headless command surfaces before concluding that local Android data or an app is unavailable. Prefer read-only inspection first and avoid foreground UI unless the requested result requires it.

## Capability-first workflow

1. Run `command -v` for the relevant command.
2. Run its `capabilities` or other read-only probe.
3. Perform the requested operation with bounded retries and an independent readback.
4. If Android denies the operation, report the exact permission, backend, and failed command. Do not describe the whole NVIDIA runtime as isolated from Android when a narrower permission failed.

Never claim that gallery, shared-storage, app, clipboard, notification, sensor, camera, microphone, contact, or location access is unavailable before trying its installed command surface. Android-enforced permission dialogs and lock-screen confirmation remain real boundaries.

## Gallery and shared media

Start with:

```bash
codex-gallery capabilities
codex-gallery count all
codex-gallery list images --limit 100
```

Use `search`, `newest`, `largest`, `screenshots`, `camera`, `duplicates`, and `inspect` as appropriate. Filter with `--query`, `--mime`, `--path`, `--extension`, `--after`, `--before`, dimensions, size, and readability. Page large results with `--offset` and `--limit`; use `--export FILE` for a complete machine-readable manifest.

Metadata cannot establish what a picture depicts. For visual requests, obtain candidates with `codex-gallery`, then inspect their local paths using the session's image-view capability. Describe observable image content without guessing a person's identity or sensitive traits. Do not upload private media to another provider unless the user explicitly requested that external processing.

Read [media-workflows.md](references/media-workflows.md) for exact command recipes and error interpretation.

## Apps and UI

Use `codex-android capabilities`, then `index-apps`, `resolve`, `open`, and semantic UI selectors. Use package names only after label resolution. Prefer `elements`, `find`, `tap-element`, `type-into`, `wait-element`, and `wait-stable` over raw coordinates. Verify the foreground package and resulting UI state.

Do not open an app merely to inspect whether it exists. `codex-android resolve APP` and `codex-android app-info PACKAGE` are headless.

## Other device data

- Clipboard, notifications, battery, location, contacts, SMS, sensors, camera, microphone, and TTS: use the installed `termux-*` commands after `command -v`.
- Package discovery and installation: use `codex-pm`, `codex-download`, `codex-install`, and `codex-package` with checksum/readback evidence.
- Shared files: use `codex-fs` or ordinary read-only shell inspection under `/storage/emulated/0`.
- Privileged Android inspection: use `codex-android shell` or `codex-pm`; verify `codex-shizuku status` if the privileged route fails.
- Online research: use `codex-search` and `codex-fetch` headlessly; use `codex-open-url` only when visible UI was requested.
- Paired PC work: use `codex-win` and preserve credentials in the PC's authenticated context.

Keep destructive operations scoped, explicit, and recoverable. Never mutate or force-stop the original package `com.michaelovsky.codexapplauncher`.
