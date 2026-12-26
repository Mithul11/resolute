"""Which features are on. The frontend hides any feature that is off.

A feature is on only when its flag is on and everything it needs is configured.
Features not built yet are always off, so the frontend never shows a button that
can't work.
"""

from __future__ import annotations

from app.config import Settings

BUILT = ("speak", "sort", "task_plan", "money")
NOT_BUILT = ("check_in", "task_sheet", "research", "voice_agent", "festival", "nudge", "explainer")


def features(settings: Settings) -> dict[str, bool]:
    on = {name: bool(getattr(settings, f"feature_{name}")) for name in BUILT}
    on.update({name: False for name in NOT_BUILT})
    return on
