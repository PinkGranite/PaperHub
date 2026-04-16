from __future__ import annotations

import os
from pathlib import Path


def load_runtime_env(root: Path) -> dict[str, str]:
    env = dict(os.environ)
    env_file = root / ".env.paperhub.local"
    if env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip())
    return env
