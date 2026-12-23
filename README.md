<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/zen-logo-white.png">
    <img src="docs/images/zen-logo.png" alt="Zen Recomp" width="120">
  </picture>
</p>

<h1 align="center">Need for Speed: Most Wanted U — Zen Recomp (iPadOS)</h1>

<p align="center">
  <strong>Native Apple Silicon static recompilation of <em>Need for Speed: Most Wanted U</em> (2012) for iPadOS.</strong>
</p>

<p align="center">
  <a href="https://github.com/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen-iPad/releases/latest">
    <img src="https://img.shields.io/github/v/release/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen-iPad?include_prereleases&label=release&color=00c2d1" alt="Latest Beta">
  </a>
  <img src="https://img.shields.io/badge/platform-iPadOS%2017%2B%20(M--series)-black?logo=apple" alt="iPadOS M-series">
  <img src="https://img.shields.io/badge/renderer-Metal%20%2B%20MetalFX-blue" alt="Metal + MetalFX">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License">
  <a href="https://buymeacoffee.com/zenrecomp">
    <img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support-FFDD00?logo=buymeacoffee&logoColor=black" alt="Buy Me a Coffee">
  </a>
</p>

**Need.for.Speed.Most.Wanted.U-Zen-iPad** brings the **full 2012 console/PC open-world *Need for Speed: Most Wanted*** (Fairhaven free-roam, Wii U edition — **not** the stripped-down mobile version that was on the iOS App Store) natively to **iPadOS** via ahead-of-time static recompilation to ARM64 — **no emulator, no JIT, no jailbreak, and no paid Apple Developer account required**. It runs on a native **Metal** renderer with **Apple Game Mode**, **async shader compilation**, and **Apple MetalFX Frame Interpolation**, holding a **stable 59–60 fps** on an **iPad Pro 11-inch (M1)**.

> [!IMPORTANT]
> **This repository contains no copyrighted game files, code, assets, or pre-built `.ipa` binaries.** You build the `.ipa` locally on your own Mac from your own legally obtained copy of *Need for Speed: Most Wanted U* (2012, Wii U), then sideload it onto your iPad. Built `.ipa` files and generated code must never be redistributed.

> [!TIP]
> **Controller Recommended (Beta v1):** This port **works really well with physical controllers** (Xbox, PlayStation DualSense / DualShock 4, and MFi controllers with full analog triggers & sticks — the touch HUD hides automatically when a controller connects).
> **On-screen touch & gyro controls are currently experimental** and actively being refined.
>
> **Update (Dec 21, 2026):** touch & gyro controls got a round of improvements: a smoother default tilt curve, a new floating joystick and a control height option. Every layout is different, so please **customize the controls to suit you**: in-game tap **`⚙` → Customize HUD** to move, resize and fade any button, and tweak steering style, tilt curve, sensitivity and control height under **`⚙` → Controls**.

Looking for the macOS version? See **[Need.for.Speed.Most.Wanted.U-Zen](https://github.com/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen)**.

---

## Table of Contents

- [Features](#features)
- [Performance on iPad Pro 11-inch (M1)](#performance-on-ipad-pro-11-inch-m1)
- [What you need](#what-you-need)
- [Building your IPA](#building-your-ipa)
- [Sideloading & adding your game file](#sideloading--adding-your-game-file)
- [Controls](#controls)
- [Known limitations](#known-limitations)
- [Rules for forks and downstream releases](#rules-for-forks-and-downstream-releases)
- [Credits](#credits)
- [License and legal](#license-and-legal)

---

## Features

| Category | What's Included |
|---|---|
| **No JIT / Free Sideload** | Pure ahead-of-time ARM64 native binary compiled with direct calls, lean float math, `-mcpu=apple-m1`, and profile-guided optimization (PGO). Works with free Apple ID sideloading (Sideloadly / Xcode). |
| **Frame Gen 60 & Native 60** | Choose between **Frame Gen 60** (30 fps game simulation + Apple MetalFX Frame Interpolation for a cool, **stable ~59–60 fps** on iPadOS 26+), **Native 60** (full 60 Hz simulation), and **30 fps**. |
| **Native Metal Renderer & Async Shaders** | Direct Wii U GX2/Latte → Metal renderer with background **async Metal shader & pipeline compilation** (eliminating shader freezes), persistent shader cache (`Application Support`), **540p / 720p / 900p / 1080p** render scales, **MetalFX Spatial** upscaling, and optional Metal performance HUD. |
| **Apple Game Mode** | Declares `LSSupportsGameMode` and `GCSupportsGameMode` so iPadOS prioritizes CPU/GPU clocks and reduces Bluetooth controller latency. |
| **Controller Support (Recommended)** | Native iPadOS `GameController` support for **Xbox, DualSense, DualShock 4, and MFi controllers** with full analog throttle, brake, and steering. Connecting a controller automatically hides the touch overlay. |
| **Native iPad Launcher** | Full-screen iPadOS launcher with **Graphics / Controls / System** tabs, `.wua` Files picker & SHA-256 verification, live controller status, shader cache manager, and session log viewer/sharer. Saves are directly accessible in the iPad **Files** app under `Documents/Saves`. |
| **Experimental Touch & Gyro HUD** | Customizable translucent racing HUD (angled pedals, left/right steering arrows, 1D slider or floating joystick, Bank/Wheel gyro with Smooth or Direct tilt curve and optional Steering Meter, Low/Mid/High control height, EasyDrive gestures, free drag/resize/per-button opacity editor, and secondary button Dim/Hide). *Marked experimental — still actively being improved.* |

---

## Performance on iPad Pro 11-inch (M1)

Tested on an **iPad Pro 11-inch (M1, 8 GB RAM, iPadOS 27.0, free Apple ID sideload)**:

- **Frame Gen 60 + 720p + MetalFX Spatial ON (Recommended):** Holds a **stable ~59–60 fps** with significantly lower heat on a fanless iPad (30 Hz simulation + Apple MetalFX optical-flow frame generation).
- **Native 60 + 720p:** Full 60 Hz simulation; holds 60 fps while cool and stays smooth with PGO + Game Mode.
- **Native 60 + 540p + MetalFX Spatial:** The coolest Native 60 setting for long sessions on the fanless M1 iPad Pro.
- **Native 60 + 1080p:** Sharpest output; heavier on GPU thermals during long sessions on the fanless M1 iPad Pro.

---

## What you need

- **An Apple Silicon iPad** (M1 or newer with 8 GB+ RAM recommended), **iPadOS 17.0+** (**iPadOS 26+** for Apple MetalFX Frame Gen 60).
- **An Apple Silicon Mac** (to compile your `.ipa` once) with **Xcode 16.4+** (iPhoneOS SDK), **CMake 3.24+**, and **zstd** (`brew install cmake zstd`).
- **A Bluetooth or USB-C controller** (strongly recommended for Beta v1).
- **Sideloadly** (Windows/macOS) or **Xcode** to sign and install the unsigned `.ipa` onto your iPad.
- **Your own copy of *Need for Speed: Most Wanted U* (2012, Wii U) as a `.wua` file:**

  | | |
  |---|---|
  | Release | USA, `WUP-P-ANSE`, title `00050000-10128800` |
  | Version | Base game (`v0`) |
  | `code/Hawaii.rpx` SHA-256 | `074e1eef1bc4b3f064a249a2918daa6ea120c43e41aa7b0a3f52620c650dc785` |

  *(Need to convert a `.wux`/`.wud` + key to `.wua`? Follow the [Cemu conversion guide](https://github.com/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen#getting-your-game-file) in the main repo.)*

---

## Building your IPA

> [!TIP]
> **Using an AI coding assistant (Claude Code, Codex, Antigravity, Cursor)?**
> Just point your AI at this repository and your own `nfsmwu.wua` file — it can run the entire build (either on your Mac or via a **private** GitHub Actions workflow if you're on Windows) and walk you through sideloading with Sideloadly!
>
> Example prompt:
> ```text
> Follow https://github.com/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen-iPad to build my personal NFS-Most-Wanted-iPad-unsigned.ipa from my local nfsmwu.wua (keep my game file and built IPA strictly private/local) and help me sideload it onto my iPad.
> ```

### Option A — On an Apple Silicon Mac (fastest, ~12 min)

```sh
git clone https://github.com/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen-iPad.git
cd Need.for.Speed.Most.Wanted.U-Zen-iPad
./ios/build_ipad_ipa.sh /path/to/nfsmwu.wua
```

The script automatically:
1. Downloads and SHA-256-verifies the 10 pre-built open-source static `ios-arm64` libraries (`device-deps-full.tar.gz`, 7.5 MB — or set `NFS_BUILD_DEPS_FROM_SOURCE=1` to compile them from source).
2. Verifies your US v0 `.wua` and statically recompiles the game into C++ (`--direct-calls --fp-lean`).
3. Compiles the iPadOS `arm64` binary with `-mcpu=apple-m1` and the driving PGO profile (~12 minutes on an M1 Mac).
4. Packages and verifies `build-ipad/NFS-Most-Wanted-iPad-unsigned.ipa`.

### Option B — No Mac (Windows / Linux via Private GitHub Actions, ~6–8 min)

You do **not** need a Mac or to upload the 4.5 GB `.wua` — compiling the `.ipa` only needs the **16 MB `code/Hawaii.rpx`** file from your own copy (the `.wua` stays on your PC and copies straight to your iPad):

1. Create a **private** copy of this repository on your own GitHub account *(the workflow automatically refuses to run on public repos so your game files stay strictly private)*.
2. Extract `code/Hawaii.rpx` (~16 MB) from your own US v0 `.wua` (e.g. via Cemu Title Manager or `wua_extract`) and place it at `private/Hawaii.rpx` inside your **private** repo.
3. Open **Actions → Build iPad IPA (Private Repo Only) → Run workflow** (uses GitHub's free `macos-15` Apple Silicon runner + pre-built open-source `device-deps-full.tar.gz`).
4. Download your personal `NFS-Most-Wanted-iPad-unsigned.ipa` artifact (auto-expires after 1 day), sideload it from Windows using **Sideloadly**, then delete your private repository so no game file stays online.

---

## Sideloading & adding your game file

1. Connect your iPad and install `build-ipad/NFS-Most-Wanted-iPad-unsigned.ipa` using **Sideloadly** (free Apple ID works — no paid entitlements required) or **Xcode**.
2. On your iPad, trust your developer profile in **Settings → General → VPN & Device Management**.
3. Copy your `nfsmwu.wua` onto your iPad (via **Files**, AirDrop, or USB) into **On My iPad → Most Wanted U → Game** (or open the app and tap **Select .wua**).
4. Pick your Graphics settings (recommended: **Frame Gen 60**, **720p**, **MetalFX Spatial ON**), connect your controller, and tap **PLAY**.

---

## Controls

### Controllers (Recommended)
Pair any **Xbox**, **DualSense**, **DualShock 4**, or **MFi** controller via Bluetooth or USB-C:
- Full analog throttle (`RT`/`R2`), brake/reverse (`LT`/`L2`), and steering (`Left Stick`)
- `A`/`Cross` Drift & Confirm · `B`/`Circle` Nitro & Back · `X`/`Square` Switch Car / Jackspot / Engine · `Y`/`Triangle` Camera · `D-Pad` EasyDrive · `Menu` Pause · `Options` Map
- Touch controls hide automatically as soon as a controller is active.

### On-Screen Touch & Gyro Controls *(Experimental — Work in Progress)*
- **Buttons mode:** Left/Right steering arrows, 1D horizontal slider or a floating **Joystick** (push up = gas, pull down = brake) + angled Gas/Brake pedals + Nitro (`B`) & Drift (`A`) + EasyDrive top-left swipes/D-pad + top-right action pills (`X`, `Y`, `Map`, `Pause`, `Menu Pad`, `⚙`).
- **Gyro mode:** **Bank** (dip left/right edge) or **Wheel** (flat rotation), **Smooth** (default, gentle near center, full lock at 50° on step 5) or **Direct** (full lock at 32° on step 5) tilt curve, `0–10` sensitivity, `0.5°` deadzone steps, and optional live **Steering Meter**.
- **Control height:** Low / Mid / High raises the thumb controls to keep the minimap and speedometer visible.
- **Customize HUD:** Tap **`⚙` → Customize HUD** in-game to freely drag, resize (`60–160%`), and adjust per-button opacity (`10–100%`) for Buttons and Gyro modes separately.

---

## Known limitations

- **Beta v1:** Primarily tested on an **iPad Pro 11-inch (M1, 8 GB, iPadOS 27.0)**. Devices with less than 6–8 GB RAM may hit iPadOS memory limits (the Wii U MEM2 + MEM1 mapping requires ~1.1 GB contiguous memory).
- **On-screen touch & gyro controls are experimental:** Physical controllers provide the best experience today while touch ergonomics and gyro tuning continue to be refined.
- **Frame Gen 60 requires iPadOS 26+:** Uses Apple's native `MTLFXFrameInterpolator`; older iPadOS 17–18 versions fall back cleanly to 30 fps (use **Native 60** on iPadOS 17–18).
- **Offline single-player only:** Online multiplayer, Autolog, and Wii U GamePad second-screen features are not supported.
- **USA base game (`v0`) only:** Other regions are untested.
- **Rare multi-core PM4 crash:** If you hit an intermittent crash, switch **System → CPU threads → 1 core**.

---

## Rules for forks and downstream releases

This project distributes **only** original runtime code, iPad UI, and build scripts — never Electronic Arts' or Nintendo's work. Every player builds locally from their own copy.

**Never distribute any of these:**

| Content | Reason |
|---|---|
| Game files: `.wua`, `.wud`, `.wux`, NUS files, extracted folders, `Hawaii.rpx`, keys | Copyrighted game files and console keys |
| Extracted assets: models, textures, audio, video, text | Copyrighted game data |
| **Generated C++** (`generated/`) | Mechanical translation of copyrighted game code |
| **Compiled game binaries & `.ipa` files** (`ttt2`, built `NFS-Most-Wanted-iPad-unsigned.ipa`) | Compiled game code |
| Shader caches, saves, memory dumps, or logs containing game memory | Game data |

---

## Credits

- **[Golden-Fist-Launcher](https://github.com/Petexy/Golden-Fist-Launcher)** by Petexy / Linexy (MIT) — Wii U static recompiler and runtime foundation.
- **[Need.for.Speed.Most.Wanted.U-Zen](https://github.com/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen)** — macOS Apple Silicon port and Metal renderer this iPadOS port builds upon.
- **[h264bsd](https://github.com/oneam/h264bsd)** (Apache 2.0) — H.264 video decoding.
- **[SPIRV-Cross](https://github.com/KhronosGroup/SPIRV-Cross)** (Apache 2.0), **shaderc**, **[SDL3](https://github.com/libsdl-org/SDL)**, **[ZArchive](https://github.com/Exzap/ZArchive)**, and **[zstd](https://github.com/facebook/zstd)**.
- **[Cemu](https://cemu.info)** and **[Dumpling](https://github.com/emiyl/dumpling)** — tools for dumping and converting your own Wii U copy.

---

## License and legal

This project's own code is licensed under the **MIT License** ([`LICENSE`](LICENSE)). Third-party libraries retain their respective licenses (see `LICENSES/`).

No Electronic Arts or Nintendo code, data, or keys are included in this repository.

*Need for Speed* and *Need for Speed: Most Wanted* are trademarks of Electronic Arts Inc. *Wii U* is a trademark of Nintendo. *iPad* and *iPadOS* are trademarks of Apple Inc. This project is not affiliated with or endorsed by Electronic Arts, Criterion Games, Nintendo, or Apple.

**Rights holders:** To request removal of any material, please open an issue — it will be taken down promptly and without dispute.

<sub>Made with help from Claude Code, Codex (GPT), and Gemini Neon (Antigravity).</sub>
