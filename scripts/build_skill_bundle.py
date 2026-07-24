"""Synchronize the standalone Skill runtime with the main CLI package."""

from pathlib import Path
from shutil import copy2

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_PACKAGE = PROJECT_ROOT / "ai_news_vault"
TARGET_PACKAGE = PROJECT_ROOT / "skills" / "ai-news" / "scripts" / "ai_news_vault"


def main() -> None:
    TARGET_PACKAGE.mkdir(parents=True, exist_ok=True)
    source_files = {path.name: path for path in SOURCE_PACKAGE.glob("*.py")}

    for stale_path in TARGET_PACKAGE.glob("*.py"):
        if stale_path.name not in source_files:
            stale_path.unlink()

    for name, source_path in source_files.items():
        copy2(source_path, TARGET_PACKAGE / name)

    print(f"Synchronized {len(source_files)} Skill script files to: {TARGET_PACKAGE}")


if __name__ == "__main__":
    main()
