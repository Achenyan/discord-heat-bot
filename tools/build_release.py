"""打包便携版目录和 zip。

用法（项目根目录）：
    .venv\\Scripts\\python.exe tools\\build_release.py
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

FILES = [
    "run.py",
    "README.md",
    "PRIVACY.md",
    "LICENSE",
    "NOTICE",
    "PORTABLE.md",
    "start.bat",
    "start.sh",
    "config.example.yaml",
    ".env.example",
    "requirements.txt",
    "requirements-charts.txt",
    "requirements-dev.txt",
]
TREES = ["heatbot", "docs", "deploy", "assets"]
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}


def _version() -> str:
    namespace: dict[str, object] = {}
    exec((ROOT / "heatbot" / "__init__.py").read_text(encoding="utf-8"), namespace)
    return str(namespace.get("__version__", "0.0.0"))


def _ignored(directory: str, names: list[str]) -> set[str]:
    return {name for name in names if name in SKIP_DIRS or name.endswith(".pyc")}


def _zip_dir(stage: Path, archive: Path) -> None:
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for path in sorted(stage.rglob("*")):
            if not path.is_file():
                continue
            relative = Path(stage.name) / path.relative_to(stage)
            info = zipfile.ZipInfo(str(relative).replace("\\", "/"), time.localtime(path.stat().st_mtime)[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if path.name == "start.sh" else 0o644) << 16
            with path.open("rb") as handle:
                bundle.writestr(info, handle.read())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--text-only",
        action="store_true",
        help="生成关闭图片榜单的文字版包",
    )
    args = parser.parse_args()

    version = _version()
    if args.text_only:
        version = f"{version}-text"
    stage = DIST / f"discord-heat-bot-{version}"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    for name in FILES:
        source = ROOT / name
        if source.exists():
            shutil.copy2(source, stage / name)
    for name in TREES:
        source = ROOT / name
        if source.exists():
            shutil.copytree(source, stage / name, ignore=_ignored)

    if args.text_only:
        (stage / "heatbot" / "build_info.py").write_text(
            '"""构建期功能开关：文字榜单专用包。"""\n\nTEXT_ONLY = True\n',
            encoding="utf-8",
        )

    # 用户数据目录和 config.yaml / .env 不打包，覆盖升级时保留旧文件。
    (stage / "data").mkdir(exist_ok=True)

    archive = DIST / f"discord-heat-bot-{version}-portable.zip"
    _zip_dir(stage, archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    print(f"archive: {archive}")
    print(f"size:    {archive.stat().st_size / 1024 / 1024:.1f} MB")
    print(f"sha256:  {digest}")


if __name__ == "__main__":
    main()
