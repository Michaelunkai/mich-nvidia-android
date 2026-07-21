# MichNvidiaAndroid

This repository contains the reproducible non-secret source, signed APK, launcher, runtime templates, frontend source/build, workspace contract, and verification suite for the separate NVIDIA Codex Android app. Device sessions, logs, credentials, vaults, signing keys, and other private runtime state are intentionally excluded.

## Fixed identity

- Android package: `com.michaelovsky.codexnvidia.isolated`
- App name/version: MichNvidiaAndroid 4.14.0
- Provider: NVIDIA
- Default model: `nvidia/nemotron-3-ultra-550b-a55b`
- GUI port: `5901`
- NVIDIA proxy port: `18769`
- Original Codex GUI port (preserved): `5900`

## Layout

- `src/`, `res/`, `AndroidManifest.xml`: Android application source
- `dist/`: final signed MichNvidiaAndroid APK
- `bin/`: independent project-owned automation command runtime and aliases
- `skills/android-local-device/`: project-owned gallery/device workflow that requires real capability probes before local-access denials
- `vendor/termux-api-client/`: official-source, project-prefixed Termux:API client with 57 device commands and no global package installation
- `vendor/codexapp-native-npm/`: project-owned CodexApp web runtime with local-only NVIDIA catalog/response proxying
- `vendor/nvidia-frontier-src/`: independent NVIDIA-owned frontend/backend source used to build the native Settings, plans, and runtime routes
- `capabilities/`: complete command catalog and operating guidance
- `build/`: local signing material used by maintainers and intentionally excluded
- `build-tools/`: local Android compile SDK used by maintainers and intentionally excluded
- `build-nvidia-autonomy.sh`: one-command compile, align, sign, and verify workflow
- `runtime/.codex/`: isolated settings, sessions, memories, logs, and request audit
- `workspace/`: dedicated NVIDIA task workspace and identity instructions
- `runtime-template/`: clean NVIDIA provider defaults
- `nvidia-isolated-start.sh`: isolated runtime launcher
- `nvidia_isolated_proxy.py`: localhost credential broker and NVIDIA transport
- `nvidia_session_supervisor.py`: concurrency-safe session classification and learning ledger
- `bin/codex-recall`: isolated cross-session lesson ranking for repeated or failure-prone work
- `runtime/.codex/vault/windows-gateway.json`: public-only paired-PC transport metadata; no credentials
- `runtime/.codex/skills/github-windows-autonomy/`: secure use of the PC's authenticated GitHub CLI session
- `runtime/.codex/skills/headless-package-autonomy/`: headless search, provenance, download, and package installation routing
- `src/.../NvidiaRuntimeService.java`: private foreground health watchdog for isolated ports only
- `AGENTS.md`: technical app-isolation invariants without extra behavioral restrictions
- `isolation-preflight.sh`: package, port, path, HOME, and provider collision guard
- `isolation/`: read-only baseline evidence for the original app
- `verify-nvidia-isolated.sh`: local health and routing verification

The routing audit records only timestamp, request ID, provider, upstream host/path, method, model ID, requested/effective effort, tool count, retries, repair count, duration, and HTTP status. It never stores credentials, prompts, tool arguments, or responses.

## Original-app isolation

The NVIDIA launcher uses a dedicated writable `HOME`, `CODEX_HOME`, runtime, workspace, command runtime, and web UI beneath this folder. It never copies from or writes to the original `.codex` state. Only the system Termux/Android executables and Codex engine are invoked as shared read-only tools. Package `com.michaelovsky.codexapplauncher`, GUI port 5900, and proxy port 18768 are reserved by the original app and rejected by the isolation preflight.

Skills and plugins remain independent by default. They may be exchanged later as explicit, validated copies, but never through shared writable folders, symlinks, automatic two-way sync, or deletion mirroring. Provider settings, runtime databases, sessions, vault data, launchers, APKs, signing keys, and app source are never eligible for exchange.

## Verification

The isolated command surface includes verified app-name resolution and launch, semantic UI inspection/action/waits, bounded task sequences, Android/Shizuku control, 57 project-local Termux:API commands, package inspection and installation, headless search/fetch/download, browser and network helpers, file/media/clipboard operations, recovery, verification, skills, plugins, authorized security assessment, and persistent per-session lessons. `codex-gallery` performs read-only MediaStore discovery for images, videos, and audio with paths, dates, MIME types, dimensions, pagination, full manifest export, inspection, and SHA-256 duplicate detection. Explicit download destinations are honored, APKs are staged through unique shell-readable paths, and staging is removed after installation.

Release 4.14.0 preserves the isolated package, NVIDIA provider/model, signing identity, ports, settings, projects, and writable state. Protocol-only model fragments cannot falsely complete a tool turn: the proxy reports a recoverable transport failure and the supervisor continues the same thread with the exact selected effort. Progress is bound to the active turn and is derived from real command, output, plan, and provider events; current and completed actions remain visible in the native conversation timeline. Duplicate completion notifications cannot erase a live recovery, the synthetic bottom plan is disabled, updated supervisor source replaces an older running generation, and post-unlock boot recovery starts the isolated runtime when Termux storage becomes available.

The paired PC uses its existing Tailscale transport and Windows scheduled tasks. The gateway starts at boot, retries after failure, and is monitored by a SYSTEM watchdog. These controls recover ordinary process and boot failures, but no application can guarantee connectivity while either device is powered off, disconnected from the network, blocked by the operating system, or signed out of an external account.

The app cannot bypass Android account, biometric, CAPTCHA, purchase, confirmation, runtime-permission, provider-policy, or platform-safety boundaries and never claims otherwise.

The semantic Android layer maintains a local index of installed launcher labels, targets text, content descriptions, resource IDs, classes, packages, and state flags; uses unique cleaned UI hierarchy files; supports Unicode typing through the local clipboard client; stores default screenshots under isolated evidence; and requires fresh foreground/UI readback for verified outcomes.

Run `./build-nvidia-autonomy.sh` to rebuild the signed APK. Run `./verify-nvidia-isolated.sh` for a non-UI health check; it does not open the Android app. A healthy result ends with `NVIDIA_ISOLATED_VERIFIED`.

The release build writes the signed APK and digest to `dist/MichNvidiaAndroid-4.14.0.apk` and `dist/MichNvidiaAndroid-4.14.0.apk.sha256`.
