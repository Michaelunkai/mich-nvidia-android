# NVIDIA Autonomy Capability Catalog

The isolated app prepends `bin/` to `PATH` and stores command state under `runtime/.codex`. The command runtime is an independent project-owned copy; Shizuku bridge files are also copied beneath the isolated HOME.

## Android and apps

- `codex-android capabilities`: verifies the direct Shizuku/UI Automator backend and lists the complete semantic/raw/device-API surface
- `codex-android index-apps|resolve|open|focus|wait-package`: local APK launcher-label indexing, fuzzy label/package resolution, launcher-component discovery, bounded launch fallbacks, and foreground readback; targets accept positional values or `--package`, `--label`, `--app`, and `--target`
- `codex-android elements|find|wait-element|wait-stable`: temporary-file-clean hierarchy capture and semantic targeting by text, description, resource-id, class, package, state, regex, and match index
- `codex-android tap-element|longtap-element|type-into|scroll|sequence`: selector-based action, Unicode clipboard fallback, display-relative gestures, postcondition checks, and bounded JSON workflows
- `codex-android screenshot`: stores a hash-verified PNG beneath isolated runtime evidence by default and removes shared staging
- `codex-android tap|swipe|text|key|back|home|recents|notifications|quick-settings|url|settings|shell`: raw fallback controls with protected-package guards
- `codex-gallery capabilities|count|list|search|newest|largest|screenshots|camera|duplicates|inspect`: read-only MediaStore image/video/audio inventory, path/date/MIME/dimension/size filters, pagination, full manifest export, exact permission diagnostics, and SHA-256 duplicate verification
- `codex-app`, `codex-action`, `codex-ui`, `codex-browser`: app adapters, normalized actions, UI goals, and browser automation; verified adapters include current-UI semantic workflows for Facebook, Tinder, Google Photos, Chrome, YouTube, YouTube Music, and Todoist
- `codex-pm`, `codex-package`, `codex-install`, `codex-uninstall`: package inspection, silent installation, guarded removal, and read-back verification
- `codex-privilege`, `codex-shizuku`: Shizuku/rish privilege status and shell routing
- `codex-media`, `codex-notification`: media sessions/actions and notification inspection/actions
- 57 project-local `termux-*` commands: battery/audio, clipboard, contacts/call log, camera, location, sensors, notifications, media/microphone, NFC, SAF storage, SMS/telephony, speech/TTS, torch, vibration, volume, wallpaper, Wi-Fi, and related Android APIs

### Semantic Android examples

- `codex-android resolve "YouTube Music"`
- `codex-android index-apps --refresh`
- `codex-android open "YouTube Music" --timeout 20`
- `codex-android find --desc-contains "Search" --clickable true`
- `codex-android tap-element --text "Continue" --after-text "Done"`
- `codex-android type-into --class android.widget.EditText --value "query" --clear --submit`
- `codex-android wait-stable --stable-for 1 --timeout 15`
- `termux-battery-status`
- `termux-location -p gps -r once`
- `codex-gallery capabilities`
- `codex-gallery newest images --limit 50`
- `codex-gallery search images vacation --after 2026-01-01 --export ./vacation-media.json`

## Internet and acquisition

- `codex-research --sources N <query>`: one-call headless research with redirect-normalized search, per-origin RFC 9309 decisions, bounded full-page extraction, retries, source hashes, provenance, and Markdown citation hints
- `codex-web search|fetch|scrape|research`: unified web routing for precise search, readable page/API fetch, robots-aware extraction, or multi-source research
- `codex-search`, `codex-source`, `codex-fetch`: lower-level headless search, source selection, and full-page bounded page/API reading with DuckDuckGo/Jina/Google fallbacks
- `codex-download`, `codex-acquire`, `codex-update`: resumable acquisition, provenance, hashes, and updates
- `codex-open-url`: visible URL opening only when requested
- `codex-network`, `codex-net`, `codex-protocol`: connectivity, protocol diagnostics, direct URI opening, and typed JSON Android intents with actions, packages/components, data/MIME, categories, flags, and scalar extras
- `codex-pentest discover|inventory|services|tls|http|report`: explicitly authorized, bounded, non-destructive security assessment with structured isolated evidence

## Files, verification, and recovery

- `codex-fs`, `codex-delete`, `codex-restore`: guarded filesystem operations
- `codex-artifact`, `codex-capability`, `codex-verify`: provenance, registration, and independent verification
- `codex-recover`, `codex-audit`, `codex-undo`, `codex-health`: bounded recovery and evidence

## Agent continuity and information

- `codex-identity`: verifies the isolated NVIDIA config and local provider proxy, then reports the exact NVIDIA provider/model identity
- `codex-job`, `codex-goal`, `codex-schedule`: durable multi-step work
- `codex-memory`, `codex-learn`, `codex-lessons`: isolated persistent lessons and memory with locking and exact deduplication
- `nvidia_session_supervisor.py`: per-thread failure classification, malformed-output detection, atomic offsets, and privacy-safe learning hashes
- `codex-account`, `codex-entitlement`: official account and entitlement inspection
- `codex-ocr`, `codex-speech`: visual text and speech workflows
- `codex-win`: paired Windows automation gateway
- `codex-recall '<task>'`: rank prior isolated lessons for a repeated task
- Paired-PC GitHub: authenticated `git` and `gh` operations through `codex-win` without copying credentials to Android
- Headless package autonomy: `codex-source`, `codex-acquire`, `codex-download`, `codex-install`, plus Windows `winget` through the gateway

Capabilities are exercised only for user-authorized tasks. Package-manager and deletion operations retain protected-package/path guards.
