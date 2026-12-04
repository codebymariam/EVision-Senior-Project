"""Identity of this EVision copy, reported by GET /health so the launcher can tell which backend owns the port.

Nothing secret is exposed: the instance id is a hash of this project's folder path; the release is a version string.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

EVISION_RELEASE = "21.5"
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def instance_id(root: Path | str = PROJECT_ROOT) -> str:
    return hashlib.sha256(str(Path(root).resolve()).encode("utf-8")).hexdigest()[:16]


INSTANCE_ID = instance_id()
