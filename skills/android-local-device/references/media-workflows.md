# Android media workflows

## Inventory

```bash
codex-gallery capabilities
codex-gallery count all
codex-gallery count images --after 2026-07-01
```

`verified: true` plus nonzero MediaStore counts proves headless device-media access. An empty collection is valid and is not a permission failure.

## Filter and paginate

```bash
codex-gallery newest images --limit 50
codex-gallery search images vacation --after 2026-01-01 --limit 100
codex-gallery screenshots images --limit 100
codex-gallery camera images --offset 0 --limit 250
codex-gallery largest videos --min-size 104857600 --limit 20
```

Continue with `nextOffset` while `hasMore` is true. For every matching row without flooding the conversation:

```bash
codex-gallery search images vacation --export ./gallery-vacation.json
```

The export contains all matching metadata and a SHA-256 readback.

## Inspect and exact duplicates

```bash
codex-gallery inspect /storage/emulated/0/DCIM/Camera/example.jpg --sha256
codex-gallery duplicates images --hash-limit 1000
```

Duplicate groups are SHA-256 verified. The command never deletes media.

## Visual search

1. Narrow by time, path, dimensions, or source folder.
2. Page candidate paths with `codex-gallery`.
3. Use the session image-view tool on each candidate or bounded batches.
4. Record confirmed matches in a manifest and continue from `nextOffset`.
5. Return or attach the confirmed files as the current client allows.

Do not claim metadata alone proves image content. If no image-view tool exists in the session, report that exact missing tool after gallery access has been proven; do not falsely say the device gallery is inaccessible.

## Permission diagnosis

`android_media_permission_denied` means Android rejected the specific MediaStore query. `android_media_query_failed` means the shell query syntax/provider failed. In either case, include the collection, backend, and diagnostic returned by `codex-gallery`; then check:

```bash
codex-shizuku status
codex-android capabilities
codex-android shell appops get com.termux MANAGE_EXTERNAL_STORAGE
```

Do not open Gallery, Photos, Settings, or a permission dialog unless the user requested visible UI or all headless routes produced an exact permission failure.
