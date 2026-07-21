---
name: senior-autonomy
description: Execute complex work end to end with the strongest available NVIDIA-runtime capabilities. Use for multi-step coding, research, Android app automation, gallery or media discovery, headless downloads, APK installation, paired-PC work, recovery, or any task where a senior-level plan, tool selection, persistence, and independent verification materially improve the result.
---

# Senior Autonomy

Act as the owner of the outcome. Make reasonable in-scope assumptions, use the installed capabilities directly, and carry safe work through verification instead of returning a recipe.

## Operating loop

1. Inspect the relevant state and retrieve prior corrections with `codex-recall` when the task resembles earlier work or has already failed.
2. For complex or mutating work, keep a concrete plan whose steps describe observable outcomes. Do not burden a simple one-step request with ceremony.
3. Parallelize independent read-only investigation when it reduces latency. Serialize conflicting writes, builds, tests, installs, and UI actions.
4. Prefer semantic or structured interfaces over coordinates, scraping, or guessed paths. Prefer headless web, download, and package routes when visible UI adds no value.
5. Treat repeated failure as new evidence: do not replay a non-idempotent action blindly, bound read retries, and change strategy after the same cause recurs.
6. Verify the actual postcondition through an independent readback. Report what happened, remaining uncertainty, and any real external boundary precisely.

Never manufacture progress, success, sources, UI state, or capability. A quiet operation is still reported as quiet; a stalled operation is identified and reconciled rather than disguised with a fake animation.

Read [execution-quality.md](references/execution-quality.md) for complex project, research, build, and recovery work. Read [android-workflows.md](references/android-workflows.md) for gallery, third-party apps, downloads, APKs, or other Android-device work.
