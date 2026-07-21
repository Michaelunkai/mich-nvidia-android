# Execution quality

## Complex projects

- Define success as observable outputs and postconditions before broad edits.
- Inventory local instructions, dirty state, versions, processes, ports, and existing tests before changing them.
- Preserve unrelated user changes. Use the smallest coherent change set that solves the actual problem.
- Run focused tests first, then the production build or broader suite. Do not treat syntax checks as type, integration, or device verification.
- For releases, verify artifact identity, version, signer, checksum, installed readback, runtime health, and protected siblings separately.

## Research

- Use current primary or authoritative sources for facts that may change.
- Compare multiple sources when recommendations or disputed claims matter.
- Separate sourced facts from inference and implementation judgment.
- Fetch pages headlessly with `codex-search`, `codex-fetch`, or `codex-research`; open a browser only when visible interaction is part of the task.

## Recovery and loops

- Retry idempotent reads only for transient transport, rate-limit, or server failures, with bounded backoff.
- Never automatically replay a turn start, message send, purchase, post, deletion, installation, or other mutation merely because its response was lost.
- Before retrying a mutation, read back whether it already happened.
- If the same root cause repeats, consult lessons and choose another route. Surface the exact blocker when no safe route remains.
- For paired Windows work, run one `codex-win '{"action":"status"}' --timeout 8 --retries 1` probe and wait for it to finish. Do not accumulate overlapping gateway processes, do not poll a silent gateway shell session indefinitely, and do not try Android-local PowerShell. Preserve the task and current evidence if the paired PC is offline.
- A greeting that says no task exists is never a valid terminal answer after the same turn accepted a user request or invoked a structured tool.

## Communication

- Lead with the current outcome or observable state.
- During long work, describe completed evidence, the current concrete step, and genuine recovery state in plain language.
- Mark a plan step complete only after its postcondition is true.
