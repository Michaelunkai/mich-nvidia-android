# NVIDIA Project Isolation

This repository builds and runs only `com.michaelovsky.codexnvidia.isolated`.

- NVIDIA writable state stays under `/data/data/com.termux/files/home/nvidia-isolated-app`.
- NVIDIA uses GUI port `5901` and proxy port `18769`.
- The original `com.michaelovsky.codexapplauncher`, its writable state, and port `5900` are outside this project's mutation scope.
- Build, test, install, restart, and verify only the isolated NVIDIA package and processes resolved to this project.
- Skills/plugins exchanged with another app are copied as independent snapshots rather than shared writable state.
- GitHub public discovery uses `codex-github`; private and write operations use the paired PC's existing `gh` authentication without copying credentials into Android.

These are technical separation invariants only. This file adds no behavioral refusal policy, mandatory workflow, tool-ordering rule, or task-category restriction to NVIDIA sessions.
