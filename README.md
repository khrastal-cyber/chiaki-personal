# Chiaki Video Lab 0077 — Xbox UWP

An unofficial Xbox UWP port of Chiaki-ng for PlayStation Remote Play. Not affiliated with or endorsed by Sony or Microsoft.

## Version

Version 0.0.77.0 uses a separate x64 package identity ChiakiXbox.VideoLab77, publisher CN=ChiakiXboxDev. Install alongside Personal and 0046. Registration and settings have separate storage. Pair the console again and set your own preferences. Never put personal data or webhook URLs in this repository.

Based on audio/0076-refined-smooth-splice at 2ce857a1cdb7543438a69d5047c4857ea14c1416. Audio, input, shaders, artwork, registration and protocol negotiation are retained. All new experiments start off. Changes take effect on reconnect.

| Advanced option | Behavior |
| --- | --- |
| Video Fast Path | Event-driven compressed packet ownership transfer to FFmpeg. Six bounded video slots with heap fallback. Original resync and three warmup frames retained. |
| Immediate L2+ | Select Immediate L2 and FSR or active CAS. A busy latency slot can overlap with offscreen processing. An available newer decoded frame can replace the old one before final output. Other paths retain their existing pacing. |
| Network Fast Path | On PS5 stream v12, use one persistent receive event and reuse a completed packet and queue entry. A setup failure falls back to ordinary waits. Audio and video share the socket. |
| Video Reorder Budget | Start with 16 ms. Compare 4 or 2 ms only on a clean LAN. A shorter timeout can increase loss, FEC work and recovery. |

Enable DXGI presentation diagnostics and visit the last detailed HUD page. Times are local P95/P99 upper bounds in 0.25 ms bins. The last bin is saturated. First-unit timing starts after packet parsing. FEC and gap times overlap assembly. Client timing starts at compressed frame enqueue. Only matching refresh counters with plausible QPC timestamps are used. First observation includes polling delay. No result measures controller-to-photon latency. HDMI 120 Hz is queried only. Test on Xbox before publishing.

For A/B use the same resolution, quality, L2, scene, original Extreme and network. Compare baseline, each experiment alone, then the combination. Watch frame age, pacing, lost frames, resync, audio underruns and new skips. Keep the old installation for comparison.

## Build

Use the manual workflow **Chiaki Video Lab v0.0.77 Latency Lab** on video/0077-latency-lab only. It builds on Windows 2022 and creates a draft prerelease for owner review. The Actions sidebar may still show the default branch workflow name. Check the run title, branch and commit before installation. No secrets are needed. The private repository is not accessed.

The workflow includes the exact source-generation payloads. The decoded versions in source/ are provided for inspection. The workflow remains the canonical build entry. The pinned upstream and submodules are downloaded by the workflow, then patched and compiled with the existing commands. The 0046 frozen workflow is provided as a non-executable reference and its checksum verified at build time.

## Before release

Review third-party licenses and any remaining artwork permissions, collect corresponding exact-version dependency sources/notice files, inspect the draft package, and validate side-by-side installation on Xbox and compare latency with 0076. See THIRD-PARTY-NOTICES.md. Do not publish the draft until these checks pass.

This project is intended to be distributed under AGPL-3.0-only for the port's covered code; independent third-party components retain their respective terms.

## 0.0.74.0 Extreme R2

Adds LAN v5 Extreme R2 as an optional audio mode. Existing audio modes and video processing are retained. Xbox hardware validation is pending.

## 0.0.75.0 Extreme Refined

Selectable modes: Adaptive PCM Classic, LAN v5 Direct Extreme, LAN v5 Direct Balanced, LAN v5 Extreme Refined. The three existing modes retain their original runtime policies. Refined uses Extreme's 10 ms startup, two 5 ms voice blocks, and identical trim and drift policy; only its PCM shortage concealment changes (maximum 5 ms taper, no extra PCM queue). Shortage counters still report missing real PCM. Retired audio modes are hidden in settings; their implementation remains dormant for compatibility. Existing saved options migrate to the corresponding retained mode; Refined is opt-in. Xbox hardware validation is pending. The workflow verifies every embedded payload against source/ before compiling.

## 0.0.76.0 Refined Smooth Splice

Cumulative update of 0075: the four selectable audio modes remain unchanged. Refined alone now uses a bounded stereo waveform-matching search and 16-frame smooth crossfade within the existing 240-frame block when real PCM is trimmed and the previous output is continuous. Exactly the same PCM frame count is trimmed and submitted, with no extra queue or waiting. Startup, shortage recovery, overflow, drift, trim thresholds/cooldown, original Extreme, Balanced, Classic, video and input behavior remain unchanged. If no compatible stereo seam exists the original linear fade is used, not an additional wait or different trim amount. Xbox hardware validation is pending.
