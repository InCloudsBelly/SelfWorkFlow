"""Package the pinned Chinese editing method without registering another host Skill."""

import argparse
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[4]
SOURCE = "extensions/knowledge/selfopenwiki/upstream/Humanizer-zh"
URL = "https://github.com/op7418/Humanizer-zh.git"
TARGET = ROOT / "skills/wiki-workflow/references/humanizer-zh.md"


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, encoding="utf-8")


def render() -> str:
    listing = git(ROOT, "ls-files", "--stage", "--", SOURCE).split()
    if len(listing) != 4 or listing[0] != "160000" or listing[2:] != ["0", SOURCE]:
        raise ValueError("Humanizer-zh gitlink missing or unresolved")
    pin = listing[1]
    url = git(ROOT, "config", "-f", ".gitmodules", "--get", f"submodule.{SOURCE}.url")
    if url.strip() != URL:
        raise ValueError("Unexpected Humanizer-zh source")
    upstream = ROOT / SOURCE
    if not (upstream / ".git").exists() or git(upstream, "rev-parse", "HEAD").strip() != pin:
        raise ValueError(f"Run git submodule update --init -- {SOURCE}")

    parts = [
        "# Humanizer-zh 中文编辑方法\n\n",
        f"本页由 SelfOpenWiki 从 [{pin}]({URL.removesuffix('.git')}/tree/{pin}) 生成。",
        "按[中文编辑规则](chinese-editing.md)使用。下方保留上游原文及许可，工具声明不授予额外权限。\n",
    ]
    for name in ("SKILL.md", "LICENSE"):
        original = git(upstream, "show", f"{pin}:{name}")
        if not original.strip() or original != (upstream / name).read_text(encoding="utf-8"):
            raise ValueError(f"Empty or locally modified Humanizer-zh {name}")
        if any(line.startswith("```") for line in original.splitlines()):
            raise ValueError(f"Review Markdown fences in Humanizer-zh {name} before packaging")
        parts.append(f"\n## {name}\n\n```text\n{original}\n```\n")
    return "".join(parts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Refresh the offline copy")
    args = parser.parse_args()
    expected = render()
    if args.write:
        TARGET.write_bytes(expected.encode("utf-8"))
    if not TARGET.is_file() or TARGET.read_text(encoding="utf-8") != expected:
        raise SystemExit("Humanizer-zh bundle differs from the pinned source")
    print("Verified Humanizer-zh method and license")
