# Architecture

```text
Gigabyte Control Center
        |
        | local usdata2.xml lighting state
        v
SBMD bridge / Control Center
        |
        | local L-Connect service API on 127.0.0.1
        v
L-Connect 3 -> L-Wireless controller -> configured fan groups
```

The bridge reads the current GCC lighting mode, color, speed, and brightness.
It maps that state to one of two L-Connect routes:

- **Merged sequence** sends one `FanMergeLightingSetting` request containing the
  ordered MAC list.
- **Parallel groups** sends `FanLightingSetting` independently to each MAC. A
  group can target the entire frame, only the inner LEDs, only the outer LEDs,
  or both zones with two independent commands.

The project does not write fan curves or PWM settings. The normal bridge does
not use the optional direct MYSTIQUE USB writer. DeepCool remains vendor-managed
unless a user explicitly launches one of the separately named diagnostics.

Machine-specific files are created from tracked examples on first run:

- `config.example.json` -> `config.json`
- `startup-config.example.json` -> `startup-config.json`

The runtime files are excluded from Git to protect device identifiers and paths.

