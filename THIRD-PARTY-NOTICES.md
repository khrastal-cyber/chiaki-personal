# Third-party notices (review before binary publication)

This unofficial Xbox UWP port builds on Chiaki and Chiaki-ng (Street Pea and upstream contributors), not an official Sony or Microsoft application.

- Chiaki-ng: https://github.com/chiaki-ng/chiaki-ng — AGPL-3.0-only. Upstream revision: 43728af2e639fecb8a7af1cd68c29820a40de973. Existing source notices are retained; the exact upstream COPYING and AGPL-3.0-only-OpenSSL permission text are preserved under licenses/upstream/. Corresponding source obligations apply to covered combinations with OpenSSL.
- AMD FidelityFX: https://github.com/GPUOpen-Effects — original notices are copied by the build to the application.
- FFmpeg: https://ffmpeg.org — actual vcpkg build copyright and configuration must be reviewed; existing build copies the FFmpeg copyright file where available.
- Other libraries built by vcpkg or upstream submodules (including OpenSSL, Opus, libevent, curl, json-c, nanopb and protobuf): retain and collect exact-version license notices and corresponding source as applicable before public binary distribution.
- Microsoft VCLibs/.NET framework packages: retain unmodified official redistributables; verify exact SDK files against the applicable Visual Studio 2022 redistributable list and applicable Visual Studio license.
- Branding assets: kept byte-for-byte for compatibility. No trademark ownership or artwork distribution rights are asserted. The repository owner confirmed permission to publicly distribute the existing PS5 Pro promotional image; this is not a claim of trademark ownership or a sublicense of third-party artwork. Other branding is not licensed under AGPL merely by inclusion. Sony, PlayStation and Xbox marks belong to their respective owners.

This file is an inventory for review, not a completed license clearance.

0078 incorporates code from [P5M-mac](https://github.com/beecrepaldi-afk/P5M-mac), archive 14df83d79ef7a30ecc51c0397bc0d689986589b4, derived from Chiaki and Chiaki-ng. The source/v20 directory includes verbatim lib/src/ecdh.c and gkcrypt.c and their corresponding lib/include/chiaki headers. The transport patch adapts parts of Takion and StreamConnection for Xbox. The protobuf definitions and stream connection logic informed the two-stage bandwidth request. The AGPL and additional OpenSSL permission texts are included under licenses/upstream/. Retain upstream notices and provide the applicable corresponding source with covered distributions.

Chiaki Personal 1.0 retains the supplied wordmark and tile assets. personal-scene.png combines a generated lighting layer and vector elements with a color-adjusted PS5 Pro and DualSense product image from Sony Interactive Entertainment, https://www.playstation.com/en-gb/ps5/playstation-5-pro-console/ . Product artwork and trademarks belong to their respective owners. Verify permissions before redistribution.
