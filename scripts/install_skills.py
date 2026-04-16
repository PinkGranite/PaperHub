from __future__ import annotations

import os
import shutil
from pathlib import Path


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    source_root = repo_root / "skills"
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    claude_home = Path.home() / ".claude"

    # Install to both Codex and Claude Code locations
    target_roots = [
        codex_home / "skills",
        claude_home / "skills",
    ]

    installed: list[str] = []
    for target_root in target_roots:
        target_root.mkdir(parents=True, exist_ok=True)

        for skill_dir in sorted(path for path in source_root.iterdir() if path.is_dir()):
            if not (skill_dir / "SKILL.md").exists():
                continue
            target_dir = target_root / skill_dir.name
            if target_dir.exists():
                shutil.rmtree(target_dir)
            shutil.copytree(skill_dir, target_dir)
            if skill_dir.name not in installed:
                installed.append(skill_dir.name)

    print("Installed skills:")
    for name in installed:
        print(f"- {name}")
    print(f"Targets: {', '.join(str(r) for r in target_roots)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
