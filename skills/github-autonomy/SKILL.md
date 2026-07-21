---
name: GitHub Autonomy
description: Discover the configured GitHub account publicly and use its existing authenticated PC context for private or write operations without copying credentials.
---

# GitHub Autonomy

Use `codex-github` before claiming that GitHub identity or repository access is unavailable.

- `codex-github status` reports public Android access and authenticated paired-PC access separately.
- `codex-github profile`, `codex-github repos`, and `codex-github search <text>` work headlessly against the configured public owner even when the PC is offline.
- `codex-github auth` verifies the paired PC's existing GitHub CLI identity.
- `codex-github gh <arguments...>` executes GitHub CLI arguments in the paired PC's authenticated context for private repositories and writes.
- Never request, print, copy, cache, or embed a GitHub token. Credentials remain in the PC credential store.
- PowerShell sent to the gateway must remain compatible with Windows PowerShell 5.1. Use `Get-Content -Encoding UTF8` for JSON files and ASCII-only reusable script source unless a BOM is guaranteed.
- If the PC is powered off or disconnected, continue with public reads and accurately report that authenticated private/write work is externally unavailable.
- Remote PC reachability depends on the PC being powered and its gateway/Tailscale service running. The gateway retries transient failures, and Windows should use Tailscale unattended mode so connectivity survives sign-out and reboot.
