# Security and privacy

## Never committed

- NVIDIA API keys or broker tokens
- GitHub, Git, Windows, or other account credentials
- Android signing keystores or passwords
- Session transcripts, memories, logs, databases, screenshots, or device inventories
- Personal project files or original-app state

The NVIDIA proxy accepts a user-owned `NVIDIA_API_KEY` from the process environment or reads it through the device-local credential broker. Request audits contain routing metadata only; they exclude credentials, prompts, tool arguments, and model responses.

## Isolation contract

The NVIDIA app uses package `com.michaelovsky.codexnvidia.isolated`, GUI port 5901, proxy port 18769, and project-owned HOME/CODEX_HOME/workspace paths. It does not share writable runtime state with `com.michaelovsky.codexapplauncher` or port 5900.

Skills can be exchanged only as explicit copies. Sessions, provider settings, databases, vault data, launchers, source, APKs, and signing material are never synchronized across apps.

## Android boundaries

Automation remains subject to Android permissions, account authentication, biometric confirmation, CAPTCHA, payment confirmation, application security controls, and provider/platform policies. Keep Shizuku, Termux external-app access, and API credentials enabled only on devices you control.
