"""Read-only DeepCool installation scanner for protocol interoperability.

The scanner never opens the MYSTIQUE USB interface and never copies vendor
binaries.  It records an installation inventory plus short, bounded contexts
around display/RGB/protocol keywords in Electron and native-module files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence


KEYWORDS = (
    "mystique",
    "cpu fanspeed",
    "pump speed",
    "cpu fan speed",
    "motherboard rgb",
    "rgb light effect sync",
    "gyroscope",
    "rotate screen",
    "monitor mode",
    "winusb",
    "fanrpm",
    "pumprpm",
    "cpufanspeed",
    "pumpspeed",
    "displaymode",
    "machineinfo",
    "dataDisplayType",
    "dataDisplay",
    "displayConfig",
    "displayModel",
    "getAllGlobalSetting",
    "MystiqueUsbService",
    "api.Mystique",
    "MontherSync",
    "motherboardSync",
    "rgbSync",
    "setDisplay",
    "getDisplay",
    "L142",
    "127.0.0.1",
    "localhost",
    "named pipe",
    "namedpipe",
    "websocket",
    "socket",
    "listen",
    "sensor.json",
    "config.json",
)

ASAR_SOURCE_KEYWORDS = tuple(
    dict.fromkeys(
        KEYWORDS
        + (
            "machine info",
            "rotation",
            "sensorMessageHandler",
            "handleSensorMessage",
            "getAllConfig",
            "setAllConfig",
        )
    )
)

SCAN_SUFFIXES = {
    ".asar",
    ".bin",
    ".dat",
    ".dll",
    ".exe",
    ".js",
    ".json",
    ".ldb",
    ".log",
    ".node",
    ".pak",
    ".txt",
    ".yaml",
    ".yml",
}

HASH_SUFFIXES = {".asar", ".dll", ".exe", ".node"}
MAX_SCAN_BYTES = 512 * 1024 * 1024
MAX_HASH_BYTES = 256 * 1024 * 1024
CHUNK_BYTES = 4 * 1024 * 1024
CONTEXT_BYTES = 900
MAX_HITS_PER_KEYWORD_PER_FILE = 10
MAX_TOTAL_SNIPPETS = 1200
MAX_ASAR_SOURCE_SNIPPETS = 900
MAX_ASAR_HEADER_BYTES = 64 * 1024 * 1024
MAX_ASAR_ENTRY_SCAN_BYTES = 64 * 1024 * 1024
MAX_RUNTIME_JSON_BYTES = 2 * 1024 * 1024
MAX_LOG_TAIL_BYTES = 768 * 1024
MAX_LOG_LINES = 600

RUNTIME_JSON_RELATIVE_PATHS = (
    Path("resources/service/x64/config.json"),
    Path("resources/service/x64/default_config.json"),
    Path("resources/service/x64/sensor.json"),
)

RUNTIME_LOG_KEYWORDS = (
    "sensor",
    "fan",
    "pump",
    "rpm",
    "socket",
    "pipe",
    "listen",
    "port",
    "connect",
    "error",
    "fail",
)


@dataclass(frozen=True)
class Snippet:
    path: str
    keyword: str
    encoding: str
    offset: int
    text: str
    hex_window: str


@dataclass(frozen=True)
class AsarEntry:
    path: str
    size: int
    offset: int | None
    unpacked: bool
    executable: bool


@dataclass(frozen=True)
class AsarIndex:
    content_offset: int | None
    entries: tuple[AsarEntry, ...]
    paths: tuple[str, ...]


def _redact(text: str) -> str:
    patterns = (
        r"(?i)(password|passwd|secret|access[_-]?token|refresh[_-]?token)"
        r"(\s*[:=]\s*)['\"]?[^\s,'\"}]{4,}",
        r"(?i)(authorization\s*[:=]\s*)(bearer\s+)?[A-Za-z0-9._~+/=-]{12,}",
    )
    result = text
    for pattern in patterns:
        result = re.sub(pattern, lambda match: match.group(1) + "=<redacted>", result)
    return result


def _render_context(data: bytes) -> str:
    decoded = data.decode("utf-8", errors="replace")
    rendered = "".join(
        character if character in "\r\n\t" or character.isprintable() else "."
        for character in decoded
    )
    rendered = re.sub(r"[.\ufffd]{12,}", " … ", rendered)
    rendered = re.sub(r"[ \t]{4,}", "   ", rendered)
    return _redact(rendered.strip())


def _render_runtime_json(path: Path) -> str:
    """Render a bounded, redacted runtime JSON file for interoperability work."""
    if path.stat().st_size > MAX_RUNTIME_JSON_BYTES:
        return f"<skipped: file exceeds {MAX_RUNTIME_JSON_BYTES} bytes>"
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError:
        return _redact(text)

    def sanitize(value: object, key: str = "") -> object:
        if re.search(r"(?i)(password|passwd|secret|access[_-]?token|refresh[_-]?token)", key):
            return "<redacted>"
        if isinstance(value, dict):
            return {str(item_key): sanitize(item_value, str(item_key)) for item_key, item_value in value.items()}
        if isinstance(value, list):
            return [sanitize(item) for item in value]
        if isinstance(value, str):
            return _redact(value)
        return value

    return json.dumps(sanitize(decoded), indent=2, ensure_ascii=False)


def collect_runtime_json(roots: Sequence[Path]) -> str:
    lines = [
        "SBMD SensorBridge runtime JSON snapshot (read-only)",
        "Sensitive token-like values are redacted.",
    ]
    found = 0
    for root in roots:
        for relative in RUNTIME_JSON_RELATIVE_PATHS:
            path = root / relative
            if not path.is_file():
                continue
            found += 1
            lines.extend(("", f"===== {path} ====="))
            try:
                lines.append(_render_runtime_json(path))
            except OSError as exc:
                lines.append(f"<read error: {exc}>")
    if not found:
        lines.extend(("", "No standard SensorBridge runtime JSON file was found."))
    return "\n".join(lines) + "\n"


def _read_tail(path: Path, max_bytes: int = MAX_LOG_TAIL_BYTES) -> str:
    size = path.stat().st_size
    with path.open("rb") as handle:
        handle.seek(max(0, size - max_bytes))
        data = handle.read(max_bytes)
    return data.decode("utf-8", errors="replace")


def collect_sensorbridge_log_tail(roots: Sequence[Path]) -> str:
    candidates: list[Path] = []
    for root in roots:
        candidates.extend(root.glob("resources/service/x64/logs-server/app_*.log"))
    if not candidates:
        return "No SensorBridge log file was found.\n"
    latest = max(candidates, key=lambda path: path.stat().st_mtime)
    try:
        lines = _read_tail(latest).splitlines()
    except OSError as exc:
        return f"Could not read {latest}: {exc}\n"
    filtered = [
        _redact(line)
        for line in lines
        if any(keyword in line.lower() for keyword in RUNTIME_LOG_KEYWORDS)
    ][-MAX_LOG_LINES:]
    header = [
        "SBMD SensorBridge bounded matching log tail (read-only)",
        f"SOURCE={latest}",
        f"MATCHING_LINES={len(filtered)}",
        "",
    ]
    return "\n".join(header + (filtered or ["<no matching lines in bounded tail>"])) + "\n"


def _iter_file_chunks(path: Path) -> Iterable[tuple[int, bytes]]:
    overlap = CONTEXT_BYTES * 2 + 256
    with path.open("rb") as handle:
        absolute = 0
        previous = b""
        while True:
            block = handle.read(CHUNK_BYTES)
            if not block:
                break
            combined = previous + block
            yield absolute - len(previous), combined
            absolute += len(block)
            previous = combined[-overlap:]


def _scan_bytes(
    data: bytes,
    display_path: str,
    *,
    keywords: Sequence[str] = KEYWORDS,
    base_offset: int = 0,
    max_hits_per_keyword: int = MAX_HITS_PER_KEYWORD_PER_FILE,
) -> list[Snippet]:
    patterns: list[tuple[str, str, bytes]] = []
    for keyword in keywords:
        patterns.append((keyword, "ascii/utf-8", keyword.encode("utf-8")))
        patterns.append((keyword, "utf-16le", keyword.encode("utf-16le")))

    counts = {(keyword, encoding): 0 for keyword, encoding, _ in patterns}
    seen: set[tuple[str, str, int]] = set()
    snippets: list[Snippet] = []
    lowered = data.lower()
    for keyword, encoding, pattern in patterns:
        pattern_lower = pattern.lower()
        start = 0
        while counts[(keyword, encoding)] < max_hits_per_keyword:
            index = lowered.find(pattern_lower, start)
            if index < 0:
                break
            absolute_offset = base_offset + index
            identity = (keyword, encoding, absolute_offset)
            start = index + max(1, len(pattern_lower))
            if identity in seen:
                continue
            seen.add(identity)
            counts[(keyword, encoding)] += 1
            left = max(0, index - CONTEXT_BYTES)
            right = min(len(data), index + len(pattern) + CONTEXT_BYTES)
            context = data[left:right]
            hex_left = max(0, index - 48)
            hex_right = min(len(data), index + len(pattern) + 96)
            snippets.append(
                Snippet(
                    path=display_path,
                    keyword=keyword,
                    encoding=encoding,
                    offset=absolute_offset,
                    text=_render_context(context),
                    hex_window=data[hex_left:hex_right].hex(" "),
                )
            )
    return snippets


def scan_file(path: Path, display_path: str) -> list[Snippet]:
    """Return bounded keyword contexts without returning the original file."""
    snippets: list[Snippet] = []
    seen: set[tuple[str, str, int]] = set()
    counts: dict[tuple[str, str], int] = {}
    for chunk_offset, chunk in _iter_file_chunks(path):
        for snippet in _scan_bytes(chunk, display_path, base_offset=chunk_offset):
            identity = (snippet.keyword, snippet.encoding, snippet.offset)
            count_key = (snippet.keyword, snippet.encoding)
            if identity in seen or counts.get(count_key, 0) >= MAX_HITS_PER_KEYWORD_PER_FILE:
                continue
            seen.add(identity)
            counts[count_key] = counts.get(count_key, 0) + 1
            snippets.append(snippet)
    return snippets


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _decode_asar_header(path: Path) -> tuple[dict[str, object], int | None]:
    """Decode an Electron ASAR header and return its file-data base offset."""
    try:
        with path.open("rb") as handle:
            prefix = handle.read(8)
            header_size = struct.unpack("<I", prefix[4:8])[0] if len(prefix) == 8 else 0
            if 8 <= header_size <= MAX_ASAR_HEADER_BYTES:
                header = handle.read(header_size)
                content_offset: int | None = 8 + header_size
            else:
                handle.seek(0)
                header = handle.read(min(path.stat().st_size, MAX_ASAR_HEADER_BYTES))
                content_offset = None
    except OSError:
        return {}, None

    match = re.search(rb"\{\s*\"files\"\s*:", header)
    if not match:
        return {}, None
    decoded = header[match.start() :].decode("utf-8", errors="replace")
    try:
        index, _ = json.JSONDecoder().raw_decode(decoded)
    except (json.JSONDecodeError, TypeError):
        return {}, None
    if not isinstance(index, dict) or not isinstance(index.get("files"), dict):
        return {}, None
    return index, content_offset


def _read_asar_index(path: Path) -> AsarIndex:
    index, content_offset = _decode_asar_header(path)
    if not index:
        return AsarIndex(content_offset=None, entries=(), paths=())

    paths: list[str] = []
    file_entries: list[AsarEntry] = []

    def walk(entries: dict[str, object], prefix: str = "") -> None:
        for name, metadata in entries.items():
            current = f"{prefix}/{name}" if prefix else name
            paths.append(current)
            if isinstance(metadata, dict) and isinstance(metadata.get("files"), dict):
                walk(metadata["files"], current)
                continue
            if not isinstance(metadata, dict):
                continue
            try:
                size = int(metadata.get("size", 0))
            except (TypeError, ValueError):
                continue
            unpacked = bool(metadata.get("unpacked", False))
            try:
                offset = None if unpacked else int(metadata["offset"])
            except (KeyError, TypeError, ValueError):
                offset = None
            file_entries.append(
                AsarEntry(
                    path=current,
                    size=size,
                    offset=offset,
                    unpacked=unpacked,
                    executable=bool(metadata.get("executable", False)),
                )
            )

    walk(index["files"])
    return AsarIndex(
        content_offset=content_offset,
        entries=tuple(sorted(file_entries, key=lambda entry: entry.path.lower())),
        paths=tuple(sorted(paths, key=str.lower)),
    )


def _find_asar_paths(path: Path) -> list[str]:
    """Best-effort extraction of the plaintext Electron ASAR file index."""
    return list(_read_asar_index(path).paths)


def _asar_entry_is_relevant(entry: AsarEntry) -> bool:
    normalized = entry.path.replace("\\", "/").lower()
    if normalized.startswith("node_modules/") or entry.unpacked:
        return False
    if not normalized.startswith(("out/main/", "out/preload/", "out/renderer/")):
        return False
    return Path(normalized).suffix in {".js", ".jsc", ".json"}


def scan_asar_sources(
    path: Path,
    display_path: str,
    index: AsarIndex | None = None,
) -> tuple[list[Snippet], int]:
    """Scan bounded first-party ASAR entries and retain their internal paths."""
    index = index or _read_asar_index(path)
    if index.content_offset is None:
        return [], 0

    snippets: list[Snippet] = []
    scanned = 0
    with path.open("rb") as handle:
        for entry in index.entries:
            if not _asar_entry_is_relevant(entry):
                continue
            if entry.offset is None or entry.size <= 0 or entry.size > MAX_ASAR_ENTRY_SCAN_BYTES:
                continue
            absolute = index.content_offset + entry.offset
            handle.seek(absolute)
            data = handle.read(entry.size)
            if len(data) != entry.size:
                continue
            scanned += 1
            remaining = MAX_ASAR_SOURCE_SNIPPETS - len(snippets)
            if remaining <= 0:
                break
            snippets.extend(
                _scan_bytes(
                    data,
                    f"{display_path}::{entry.path}",
                    keywords=ASAR_SOURCE_KEYWORDS,
                    base_offset=0,
                    max_hits_per_keyword=24,
                )[:remaining]
            )
    return snippets, scanned


def _default_roots() -> list[Path]:
    candidates = [Path(r"C:\DeepCool")]
    for variable in ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA"):
        value = os.environ.get(variable)
        if value:
            candidates.append(Path(value) / "DeepCool")
    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def collect(output: Path, roots: Sequence[Path]) -> int:
    output.mkdir(parents=True, exist_ok=True)
    existing_roots = [root for root in roots if root.exists() and root.is_dir()]
    metadata = {
        "collector_version": "0.3.8",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "platform": sys.platform,
        "python": sys.version,
        "roots_requested": [str(root) for root in roots],
        "roots_found": [str(root) for root in existing_roots],
        "usb_handles_opened": 0,
        "commands_sent": 0,
    }
    (output / "collector-summary.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    inventory_lines = [
        "SBMD DeepCool protocol metadata collector v0.3.8 (read-only)",
        "No USB handle was opened and no command was sent.",
        "",
    ]
    asar_lines: list[str] = []
    asar_metadata_lines: list[str] = []
    asar_source_snippets: list[Snippet] = []
    asar_entries_scanned = 0
    snippets: list[Snippet] = []
    scanned_files = 0
    skipped_files = 0

    for root in existing_roots:
        inventory_lines.append(f"ROOT {root}")
        try:
            paths = sorted((path for path in root.rglob("*") if path.is_file()), key=str)
        except OSError as exc:
            inventory_lines.append(f"ERROR {exc}")
            continue
        for path in paths:
            try:
                relative = path.relative_to(root)
                display_path = f"{root}\\{relative}"
                size = path.stat().st_size
            except OSError as exc:
                inventory_lines.append(f"ERROR {path}: {exc}")
                continue
            sha = "-"
            if path.suffix.lower() in HASH_SUFFIXES and size <= MAX_HASH_BYTES:
                try:
                    sha = _sha256(path)
                except OSError as exc:
                    sha = f"ERROR:{exc}"
            inventory_lines.append(f"{size:12d} sha256={sha} {display_path}")

            if path.suffix.lower() == ".asar":
                asar_lines.append(f"===== {display_path} =====")
                asar_index = _read_asar_index(path)
                asar_paths = list(asar_index.paths)
                asar_lines.extend(asar_paths or ["<ASAR index was not decoded>"])
                asar_metadata_lines.append(f"===== {display_path} =====")
                asar_metadata_lines.append(f"CONTENT_OFFSET={asar_index.content_offset}")
                for entry in asar_index.entries:
                    asar_metadata_lines.append(
                        "PATH={0}\tSIZE={1}\tOFFSET={2}\tUNPACKED={3}\tEXECUTABLE={4}".format(
                            entry.path,
                            entry.size,
                            entry.offset,
                            entry.unpacked,
                            entry.executable,
                        )
                    )
                try:
                    source_hits, entry_count = scan_asar_sources(
                        path, display_path, asar_index
                    )
                    asar_entries_scanned += entry_count
                    remaining = MAX_ASAR_SOURCE_SNIPPETS - len(asar_source_snippets)
                    if remaining > 0:
                        asar_source_snippets.extend(source_hits[:remaining])
                except (OSError, PermissionError, ValueError) as exc:
                    asar_metadata_lines.append(f"SOURCE-SCAN-ERROR={exc}")

            if path.suffix.lower() not in SCAN_SUFFIXES or size > MAX_SCAN_BYTES:
                skipped_files += 1
                continue
            try:
                file_snippets = scan_file(path, display_path)
            except (OSError, PermissionError) as exc:
                inventory_lines.append(f"SCAN-ERROR {display_path}: {exc}")
                continue
            scanned_files += 1
            remaining = MAX_TOTAL_SNIPPETS - len(snippets)
            if remaining > 0:
                snippets.extend(file_snippets[:remaining])

    inventory_lines.extend(
        [
            "",
            f"Scanned candidate files: {scanned_files}",
            f"Skipped/non-candidate files: {skipped_files}",
            f"Protocol snippets: {len(snippets)}",
        ]
    )
    (output / "deepcool-install-inventory.txt").write_text(
        "\n".join(inventory_lines) + "\n", encoding="utf-8"
    )
    (output / "deepcool-asar-index.txt").write_text(
        "\n".join(asar_lines or ["No app.asar archive was found."]) + "\n",
        encoding="utf-8",
    )
    (output / "deepcool-asar-metadata.txt").write_text(
        "\n".join(asar_metadata_lines or ["No app.asar archive was decoded."]) + "\n",
        encoding="utf-8",
    )

    snippet_lines = [
        "SBMD DeepCool bounded protocol contexts",
        "Only keyword-adjacent excerpts are included; no vendor binary is copied.",
        "",
    ]
    for number, snippet in enumerate(snippets, start=1):
        snippet_lines.extend(
            [
                f"===== HIT {number:04d} =====",
                f"FILE={snippet.path}",
                f"KEYWORD={snippet.keyword}",
                f"ENCODING={snippet.encoding}",
                f"OFFSET={snippet.offset}",
                "TEXT:",
                snippet.text,
                "HEX:",
                snippet.hex_window,
                "",
            ]
        )
    (output / "deepcool-protocol-snippets.txt").write_text(
        "\n".join(snippet_lines), encoding="utf-8"
    )

    asar_snippet_lines = [
        "SBMD DeepCool bounded per-entry ASAR source contexts",
        "Each hit names its internal ASAR path; no complete vendor source file is copied.",
    ]
    for number, snippet in enumerate(asar_source_snippets, start=1):
        asar_snippet_lines.extend(
            [
                "",
                f"===== ASAR HIT {number:04d} =====",
                f"FILE={snippet.path}",
                f"KEYWORD={snippet.keyword}",
                f"ENCODING={snippet.encoding}",
                f"ENTRY_OFFSET={snippet.offset}",
                "TEXT:",
                snippet.text,
                "HEX:",
                snippet.hex_window,
            ]
        )
    (output / "deepcool-asar-source-snippets.txt").write_text(
        "\n".join(asar_snippet_lines) + "\n", encoding="utf-8"
    )
    (output / "sensorbridge-runtime-json.txt").write_text(
        collect_runtime_json(existing_roots), encoding="utf-8"
    )
    (output / "sensorbridge-log-tail.txt").write_text(
        collect_sensorbridge_log_tail(existing_roots), encoding="utf-8"
    )

    metadata["asar_entries_scanned"] = asar_entries_scanned
    metadata["asar_source_snippets"] = len(asar_source_snippets)
    (output / "collector-summary.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Roots found: {len(existing_roots)}/{len(roots)}")
    print(f"Candidate files scanned: {scanned_files}")
    print(f"Protocol snippets written: {len(snippets)}")
    print(f"First-party ASAR entries scanned: {asar_entries_scanned}")
    print(f"ASAR source snippets written: {len(asar_source_snippets)}")
    print("No USB handle was opened and no command was sent.")
    return 0 if existing_roots else 2


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only DeepCool protocol metadata collector")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--root",
        action="append",
        type=Path,
        default=[],
        help="additional/override root; may be repeated",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_argument_parser().parse_args(argv)
    roots = args.root or _default_roots()
    return collect(args.output, roots)


if __name__ == "__main__":
    raise SystemExit(main())
