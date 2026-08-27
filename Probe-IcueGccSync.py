#!/usr/bin/env python3
"""Capture GCC state and rendered Corsair RAM RGB frames without controlling LEDs."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from gcc_lconnect_bridge.effect_detector import EffectDetector
from gcc_lconnect_bridge.gcc_source import GccStateError, parse_gcc_state
from gcc_lconnect_bridge.icue_source import IcueError, IcueMemorySource


DEFAULT_GCC_PATH = Path(r"C:\Program Files\GIGABYTE\Control Center\usdata2.xml")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only GCC/iCUE phase and waveform capture."
    )
    parser.add_argument("--fps", type=float, default=20.0, help="Polling rate (1-30).")
    parser.add_argument(
        "--duration", type=float, default=75.0, help="Capture duration in seconds."
    )
    parser.add_argument("--gcc-state", type=Path, default=DEFAULT_GCC_PATH)
    parser.add_argument("--output", type=Path, help="Optional JSON Lines output path.")
    return parser.parse_args()


def default_output() -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    local = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return local / "SBMD-GCC-LConnect-Bridge" / "captures" / f"icue-gcc-sync-{stamp}.jsonl"


def gcc_dict(path: Path) -> tuple[dict[str, object] | None, str | None]:
    try:
        state = parse_gcc_state(path)
    except GccStateError as exc:
        return None, str(exc)
    return (
        {
            "mode_code": state.mode_code,
            "mode": state.mode,
            "color": state.color.hex,
            "speed": state.speed_level,
            "brightness": state.brightness_level,
        },
        None,
    )


def main() -> int:
    args = parse_args()
    fps = min(30.0, max(1.0, args.fps))
    duration = max(5.0, args.duration)
    interval = 1.0 / fps
    output_path = args.output or default_output()
    summary_path = output_path.with_suffix(".summary.json")

    print("SBMD v0.2.6 iCUE/GCC sync probe (READ-ONLY)")
    print("This probe sends no command to L-Connect, iCUE, GCC, LCD, RGB or PWM.")
    print("During the capture, select Pulse, Flash and Double Flash in GCC")
    print("and leave each mode active for at least 10 seconds.")
    print()

    source = IcueMemorySource()
    try:
        source.connect(timeout=12.0)
    except IcueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    detector = EffectDetector(history_size=max(18, round(fps)))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    started_mono = time.monotonic()
    next_tick = started_mono
    sample_count = 0
    read_errors = 0
    late_samples = 0
    last_mode: int | None = None
    last_console = -10.0
    transitions: list[dict[str, object]] = []
    mode_stats: dict[str, dict[str, object]] = defaultdict(
        lambda: {
            "samples": 0,
            "icue_brightness_min": 100,
            "icue_brightness_max": 0,
            "icue_colors": set(),
        }
    )

    print(f"Connected: {len(source.devices)} memory device(s). Target={fps:.1f} fps.")
    print(f"Capture file: {output_path}")

    try:
        with output_path.open("w", encoding="utf-8", buffering=1) as output:
            while time.monotonic() - started_mono < duration:
                iteration_start = time.monotonic()
                try:
                    frame = source.read_frame()
                except IcueError as exc:
                    read_errors += 1
                    print(f"ERROR: {exc}", file=sys.stderr)
                    break

                detected = detector.push(frame)
                gcc, gcc_error = gcc_dict(args.gcc_state)
                elapsed = time.monotonic() - started_mono
                read_ms = (time.monotonic() - iteration_start) * 1000.0
                row = {
                    "schema": 1,
                    "sample": sample_count,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "elapsed_ms": round(elapsed * 1000.0, 3),
                    "read_ms": round(read_ms, 3),
                    "gcc": gcc,
                    "gcc_error": gcc_error,
                    "icue": detected.to_dict(),
                }
                output.write(json.dumps(row, ensure_ascii=False) + "\n")
                sample_count += 1

                mode_code = int(gcc["mode_code"]) if gcc else None
                if mode_code != last_mode:
                    transition = {
                        "elapsed_ms": round(elapsed * 1000.0, 3),
                        "mode_code": mode_code,
                        "mode": gcc["mode"] if gcc else "unreadable",
                    }
                    transitions.append(transition)
                    print(
                        f"GCC transition: mode={transition['mode']}({mode_code}) "
                        f"at {elapsed:.2f}s"
                    )
                    last_mode = mode_code

                stat_key = str(gcc["mode"]) if gcc else "unreadable"
                stat = mode_stats[stat_key]
                brightness = detected.brightness_percent
                stat["samples"] = int(stat["samples"]) + 1
                stat["icue_brightness_min"] = min(int(stat["icue_brightness_min"]), brightness)
                stat["icue_brightness_max"] = max(int(stat["icue_brightness_max"]), brightness)
                colors = stat["icue_colors"]
                assert isinstance(colors, set)
                if len(colors) < 128:
                    colors.add(detected.color.hex)

                if elapsed - last_console >= 5.0:
                    mode_text = str(gcc["mode"]) if gcc else "unreadable"
                    print(
                        f"t={elapsed:5.1f}s GCC={mode_text:<12} "
                        f"iCUE={detected.color.hex} {brightness:3d}% "
                        f"read={read_ms:5.1f}ms"
                    )
                    last_console = elapsed

                next_tick += interval
                delay = next_tick - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                else:
                    late_samples += 1
                    next_tick = time.monotonic()
    except KeyboardInterrupt:
        print("Capture stopped with Ctrl+C.")
    finally:
        source.close()

    finished = time.monotonic()
    serializable_stats: dict[str, dict[str, object]] = {}
    for mode, stat in mode_stats.items():
        colors = stat["icue_colors"]
        serializable_stats[mode] = {
            "samples": stat["samples"],
            "icue_brightness_min": stat["icue_brightness_min"],
            "icue_brightness_max": stat["icue_brightness_max"],
            "distinct_average_colors": len(colors) if isinstance(colors, set) else 0,
        }

    elapsed_total = max(0.001, finished - started_mono)
    summary = {
        "schema": 1,
        "read_only": True,
        "lconnect_commands_sent": 0,
        "target_fps": fps,
        "actual_fps": round(sample_count / elapsed_total, 3),
        "duration_seconds": round(elapsed_total, 3),
        "samples": sample_count,
        "late_samples": late_samples,
        "read_errors": read_errors,
        "transitions": transitions,
        "modes": serializable_stats,
        "capture_file": str(output_path),
    }
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print()
    print(f"Finished: {sample_count} samples, actual {summary['actual_fps']} fps.")
    print(f"Summary: {summary_path}")
    print("Now run 08-Collect-v0.3.7-Diagnostics.cmd and upload the created ZIP.")
    return 0 if sample_count else 3


if __name__ == "__main__":
    raise SystemExit(main())
