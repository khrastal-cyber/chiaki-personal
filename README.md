# Chiaki Personal — Xbox UWP migration candidate

An unofficial Xbox UWP port of Chiaki-ng for PlayStation Remote Play. Not affiliated with or endorsed by Sony or Microsoft.

## Version

0.0.73.0 is a migration-only build of 0.0.72.0 Extreme Guard. The package identity is ChiakiXbox.AudioLab55, publisher CN=ChiakiXboxDev, x64. Runtime source is unchanged; only the manifest version and matching verification assertion are updated.

## Build

Use the manual workflow **Chiaki Personal v0.0.76 Refined Smooth Splice** on the desired development branch. It builds on Windows 2022 and creates a draft prerelease for review rather than publishing binaries or diagnostics. No secrets are needed. The private repository is not accessed.

The workflow includes the exact source-generation payloads. The decoded versions in source/ are provided for inspection; the workflow remains the canonical build entry. The pinned upstream and submodules are downloaded by the workflow, then patched and compiled with the existing commands. The 0046 frozen workflow is provided as a non-executable reference and its checksum verified at build time.

## Before release

Review third-party licenses and any remaining artwork permissions, collect corresponding exact-version dependency sources/notice files, inspect the draft package, and validate Xbox in-place upgrade and latency against 0074. See THIRD-PARTY-NOTICES.md. Do not publish the draft until these checks pass.

This project is intended to be distributed under AGPL-3.0-only for the port's covered code; independent third-party components retain their respective terms.

## 0.0.74.0 Extreme R2

Adds LAN v5 Extreme R2 as an optional audio mode. Existing audio modes and video processing are retained. Xbox hardware validation is pending.

## 0.0.75.0 Extreme Refined

Selectable modes: Adaptive PCM Classic, LAN v5 Direct Extreme, LAN v5 Direct Balanced, LAN v5 Extreme Refined. The three existing modes retain their original runtime policies. Refined uses Extreme's 10 ms startup, two 5 ms voice blocks, and identical trim and drift policy; only its PCM shortage concealment changes (maximum 5 ms taper, no extra PCM queue). Shortage counters still report missing real PCM. Retired audio modes are hidden in settings; their implementation remains dormant for compatibility. Existing saved options migrate to the corresponding retained mode; Refined is opt-in. Xbox hardware validation is pending. The workflow verifies every embedded payload against source/ before compiling.

## 0.0.76.0 Refined Smooth Splice

Cumulative update of 0075: the four selectable audio modes remain unchanged. Refined alone now uses a bounded stereo waveform-matching search and 16-frame smooth crossfade within the existing 240-frame block when real PCM is trimmed and the previous output is continuous. Exactly the same PCM frame count is trimmed and submitted, with no extra queue or waiting. Startup, shortage recovery, overflow, drift, trim thresholds/cooldown, original Extreme, Balanced, Classic, video and input behavior remain unchanged. If no compatible stereo seam exists the original linear fade is used, not an additional wait or different trim amount. Xbox hardware validation is pending.
