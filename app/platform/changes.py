"""Change log and per-user visit tracking for "Since your last visit" (real application events, real timestamps).

Replay and simulation activity is logged as what it is (a replay started, a simulation run) — historical replay never
produces "new data" events.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select

from app.platform import store
from app.platform.models import PlatChange, PlatVisit


def user_ref(email: str) -> str:
    return "sha256:" + hashlib.sha256((email or "").strip().lower().encode()).hexdigest()[:16]


def log(workspace: str, kind: str, summary: str, details: Optional[dict[str, Any]] = None) -> None:
    with store.platform() as s:
        s.add(PlatChange(workspace=workspace, at=datetime.now(timezone.utc), kind=kind, summary=summary, details=details or {}))


def visit(workspace: str, email: str, record: bool = True) -> dict[str, Any]:
    """Return the previous visit time and the changes since then; record this visit when ``record``."""
    ref = user_ref(email)
    now = datetime.now(timezone.utc)
    with store.platform() as s:
        v = s.get(PlatVisit, (workspace, ref))
        since = v.last_visit_at if v else None
        q = select(PlatChange).where(PlatChange.workspace == workspace)
        if since is not None:
            q = q.where(PlatChange.at > since)
        items = s.execute(q.order_by(PlatChange.at.desc()).limit(30)).scalars().all()
        out = {"previous_visit_at": since.isoformat() if since else None, "first_visit": since is None,
               "changes": [{"at": c.at.isoformat() if c.at else None, "kind": c.kind, "summary": c.summary} for c in items]}
        if record:
            if v is None:
                s.add(PlatVisit(workspace=workspace, user_ref=ref, last_visit_at=now, previous_visit_at=None))
            else:
                v.previous_visit_at, v.last_visit_at = v.last_visit_at, now
    return out
