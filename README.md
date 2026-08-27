# SBMD GCC ↔ L-Connect RGB Stack Control Center

[Българска версия](README_BG.md)

[![Tests](https://github.com/SoulBladerMD/SBMD-GCC-LConnect-RGB-Stack-Control-Center/actions/workflows/tests.yml/badge.svg)](https://github.com/SoulBladerMD/SBMD-GCC-LConnect-RGB-Stack-Control-Center/actions/workflows/tests.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4.svg)](#requirements)
[![Donate via PayPal](https://img.shields.io/badge/PayPal-Donate-00457C?logo=paypal&logoColor=white)](https://www.paypal.com/cgi-bin/webscr?cmd=_s-xclick&hosted_button_id=MMDUSVMYVEV6E)

A Windows RGB interoperability bridge that reads the active lighting state from
**Gigabyte Control Center (GCC)** and applies a configurable native effect to
**Lian Li L-Connect 3 / L-Wireless** fan groups.

The project also includes a cyberpunk-inspired Control Center for effect routing,
per-group Inner/Outer lighting, startup ordering, diagnostics, and optional RGB
application coexistence.

> [!IMPORTANT]
> This is an independent community project. It is not affiliated with, endorsed
> by, or supported by Gigabyte, Lian Li, Corsair, or DeepCool.

## Highlights

- Automatic GCC mode, color, speed, and brightness tracking.
- Configurable mapping for Static, Pulse, Flash, Double Flash, Cycle, Rainbow,
  and GCC OFF.
- GCC OFF can either black out L-Connect or run a selected effect.
- **Merged sequence:** one native request for the strongest cross-group sync.
- **Parallel groups:** one native request per fan-group MAC.
- Per-group **Entire**, **Inner only**, **Outer only**, or **Split Inner + Outer**
  zones.
- Independent effects, palettes, speed, brightness, and supported directions.
- Automatic discovery of L-Wireless groups from local L-Connect logs.
- Ordered login startup pipeline for L-Connect, GCC, iCUE, DeepCool, Armoury
  Crate, Razer, MSI Center, OpenRGB, SignalRGB, and custom applications.
- Local operation with no cloud service or project telemetry.
- Vendor fan/PWM control and LCD ownership remain untouched by the normal bridge.

## Lighting routes

| Route | L-Connect request | Best use | Zone control |
| --- | --- | --- | --- |
| Merged sequence | One `FanMergeLightingSetting` request | Maximum synchronization across all groups | One common sequence and direction |
| Parallel groups | One `FanLightingSetting` request per MAC | Different effects for each group | Entire, Inner, Outer, or Split |

The Parallel route uses the payload shape confirmed from L-Connect 3 v2.1.28.
It has been verified on both single-fan and three-fan SL Wireless groups. Split
mode has also been verified with simultaneous independent Inner and Outer effects
moving in opposite directions.

## Requirements

- Windows 10 or Windows 11.
- Python 3.11 or newer with Tkinter.
- Gigabyte Control Center with a readable `usdata2.xml` lighting state.
- Lian Li L-Connect 3 running with its local service available.
- A supported L-Wireless controller and compatible fan groups.

Confirmed development baseline:

- L-Connect 3 v2.1.28.
- SL Wireless single-fan and three-fan LCD groups.

Other versions and devices may work, but should be reported as unverified until
confirmed on hardware.

## Quick start

1. Download and extract the latest ZIP from [Releases](https://github.com/SoulBladerMD/SBMD-GCC-LConnect-RGB-Stack-Control-Center/releases).
2. Start L-Connect 3 and Gigabyte Control Center normally.
3. Run `30-Open-Control-Center.cmd`.
4. Open **L-WIRELESS** and select **Discover from logs**.
5. Confirm the discovered group names, fan counts, and MAC addresses.
6. Open **EFFECT MATRIX** and choose `Merged sequence` or `Parallel groups`.
7. Configure the GCC-to-L-Connect mappings and select **Save + Restart Bridge**.

On first run, the application creates private runtime files from the tracked
examples:

- `config.example.json` -> `config.json`
- `startup-config.example.json` -> `startup-config.json`

The runtime files are ignored by Git because they contain machine-specific MAC
addresses and executable paths.

## Parallel and Split profiles

In **L-WIRELESS**, select a discovered group and choose **Edit RGB Profile**.
Each group can use one of four zone modes:

- **Entire fan** — one effect for the complete lighting frame.
- **Inner only** — only the inner LEDs receive the mapped effect.
- **Outer only** — only the outer LEDs receive the mapped effect.
- **Split — Inner + Outer** — separate effects, colors, and directions for both
  zones.

Direction selectors are enabled only for effects that expose direction in the
corresponding L-Connect catalog.

## GCC OFF behavior

The current GCC state is applied immediately when the bridge starts or restarts.
If GCC is OFF and **Blackout L-Connect** is selected, the fans will intentionally
go dark. Select **Run mapped L-Connect effect** if an effect should continue while
GCC lighting is OFF.

## Startup pipeline

Open **BOOT PIPELINE** to arrange vendor tools and the bridge from top to bottom.
Every item has:

- an enable/disable flag;
- an executable path;
- process names used for readiness checks;
- a post-start settle delay;
- a specialized handler or a generic application handler.

After saving the pipeline, select **Install login startup**. This installs the
project's launcher for the current Windows user without modifying fan firmware.

## Diagnostics

Useful non-destructive RGB checks include:

- `31-Test-Parallel-Blue-FIRST-GROUP-10s.cmd`
- `32-Test-Split-Meteor-LEFT-Rainbow-RIGHT-FIRST-GROUP-12s.cmd`
- `33-Test-Parallel-Blue-ALL-GROUPS-10s.cmd`

These tests stop only the SBMD bridge. They do not stop L-Connect or change
fan/PWM control. They restore all groups through the Merged route using the
current GCC state. Therefore, restoration is expected to be dark when GCC is OFF
and blackout behavior is active.

The separately named MYSTIQUE/DeepCool scripts are experimental, opt-in tools.
The normal bridge and Control Center leave DeepCool LCD, rotation, sensor service,
and motherboard RGB-sync ownership vendor-managed.

## Development

Run the test suite:

```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONPATH = "$PWD\src"
python -m unittest discover -s tests -v
```

Build a sanitized Windows release ZIP:

```powershell
python tools/build_release.py --version 0.7.0-beta.1
```

The builder never packages an existing runtime `config.json` or
`startup-config.json`; fresh copies are generated from the public examples.

See [CONTRIBUTING.md](CONTRIBUTING.md), [architecture](docs/ARCHITECTURE.md), and
[privacy guidance](docs/PRIVACY.md) for more details.

## Support development

If the bridge is useful to you, you can support continued device testing, effect
mapping, and UI development:

- [Sponsor SoulBladerMD on GitHub](https://github.com/sponsors/SoulBladerMD)
- [Donate through PayPal](https://www.paypal.com/cgi-bin/webscr?cmd=_s-xclick&hosted_button_id=MMDUSVMYVEV6E)

Donations are optional and do not change the rights granted by the GPL.

## License

Copyright (C) 2026 SoulBladerMD.

This project is licensed under the **GNU General Public License version 3 only**.
You may use, study, modify, redistribute, and sell the software or a product that
contains it. When you convey a covered binary or modified version, you must
preserve the GPL rights and provide the corresponding source under GPLv3.

See [LICENSE](LICENSE) for the complete terms and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for incorporated third-party
notices.

## Trademarks

Gigabyte, Gigabyte Control Center, GCC, Lian Li, L-Connect, SL Wireless, Corsair,
iCUE, and DeepCool are trademarks of their respective owners. Product names are
used only to describe interoperability.

