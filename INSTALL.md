# Installation

## Requirements

- Android 6.0 or later.
- Termux and Termux:API installed from the same trusted distribution/signing source.
- Node.js, npm, Python, curl, coreutils, util-linux, clang, and a compatible Codex CLI/runtime in Termux.
- An NVIDIA API key with access to `nvidia/nemotron-3-ultra-550b-a55b`.
- The MichNvidiaAndroid 4.14.0 APK from this repository's release.

## Runtime setup

Clone the repository into the exact path compiled into the Android launcher:

```bash
git clone https://github.com/Michaelunkai/mich-nvidia-android.git \
  /data/data/com.termux/files/home/nvidia-isolated-app
cd /data/data/com.termux/files/home/nvidia-isolated-app
export NVIDIA_API_KEY='your-own-key'
./bootstrap-runtime.sh
```

`bootstrap-runtime.sh` installs missing Termux packages, restores npm dependencies from the lockfile, deploys the anti-flicker web asset, builds the project-local Termux:API client, creates only this project's runtime directories, writes the supplied key with mode 0600, enables Termux external command handling, and imports skills as independent copies.

Install `dist/MichNvidiaAndroid-4.14.0.apk`. On first use Android may require the standard Termux RUN_COMMAND permission. That operating-system permission cannot be bypassed; upgrades and reboots preserve it once granted.

## Existing project installation

For the device on which this release was produced, the project already exists at the required path and uses its isolated credential broker. Installing the 4.14.0 APK with `pm install -r` preserves its app data and granted permissions.

## Rebuilding

The included `build-nvidia-autonomy.sh` expects:

- `build-tools/android.jar` from a compatible Android SDK platform;
- `build/nvidia-isolated.keystore`;
- `build/signing.properties` containing `KEYSTORE_ALIAS` and `KEYSTORE_PASSWORD`.

These private/local files are intentionally ignored. Generate your own key for personal builds. A personal build with a different signer cannot update the repository's signed release without uninstalling the signed release first.

## Important compatibility boundary

The APK can be downloaded and installed on any compatible Android device, but the agent cannot operate until its Termux runtime and NVIDIA credential are configured. This is an Android sandbox boundary, not an installer defect.
