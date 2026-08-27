from __future__ import annotations

import argparse
import re
import shutil
import tempfile
import zipfile
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
PROJECT_NAME = "SBMD-GCC-LConnect-RGB-Stack-Control-Center"
IGNORED_NAMES = {
    ".git",
    ".github",
    ".idea",
    ".vscode",
    "__pycache__",
    "build",
    "captures",
    "diagnostics",
    "dist",
    "config.json",
    "startup-config.json",
}


def _ignore(_directory: str, names: list[str]) -> set[str]:
    ignored = {name for name in names if name in IGNORED_NAMES}
    ignored.update(name for name in names if name.endswith((".pyc", ".pyo")))
    return ignored


def build_release(version: str, output_directory: Path) -> Path:
    version = version.strip().removeprefix("v")
    if not version or not re.fullmatch(r"[0-9A-Za-z._-]+", version):
        raise ValueError("Version may contain only letters, numbers, dots, underscores and hyphens")

    package_name = f"{PROJECT_NAME}-v{version}"
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / f"{package_name}.zip"

    with tempfile.TemporaryDirectory(prefix="sbmd-release-") as temporary:
        staging_root = Path(temporary)
        package_root = staging_root / package_name
        shutil.copytree(REPOSITORY_ROOT, package_root, ignore=_ignore)

        for runtime_name in ("config", "startup-config"):
            example_path = package_root / f"{runtime_name}.example.json"
            runtime_path = package_root / f"{runtime_name}.json"
            if not example_path.is_file():
                raise FileNotFoundError(f"Missing release template: {example_path.name}")
            shutil.copyfile(example_path, runtime_path)

        if output_path.exists():
            output_path.unlink()
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for item in sorted(package_root.rglob("*")):
                if item.is_file():
                    archive.write(item, item.relative_to(staging_root))

    with zipfile.ZipFile(output_path) as archive:
        bad_member = archive.testzip()
        if bad_member is not None:
            raise RuntimeError(f"Release ZIP validation failed at {bad_member}")
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a sanitized SBMD Windows release ZIP")
    parser.add_argument("--version", default="0.7.0-beta.1")
    parser.add_argument("--output", type=Path, default=REPOSITORY_ROOT / "dist")
    arguments = parser.parse_args()
    output_path = build_release(arguments.version, arguments.output.resolve())
    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

