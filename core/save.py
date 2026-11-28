"""Simple JSON save manager for campaign clear ranks and endless high scores."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _resolve_save_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


DEFAULT_SAVE_PATH = _resolve_save_dir() / "save.json"

_RANK_ORDER = {"C": 1, "B": 2, "A": 3, "S": 4}


def _empty_save() -> dict[str, Any]:
    return {
        "campaign": {},  # stage_id -> {"rank": str, "score": int, "revenue": int}
        "endless": {},   # difficulty_id -> {"days": int, "revenue": int, "rank": str}
    }


def load_save(path: Path | str = DEFAULT_SAVE_PATH) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return _empty_save()
    try:
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _empty_save()
        data.setdefault("campaign", {})
        data.setdefault("endless", {})
        return data
    except Exception:
        return _empty_save()


def save_data(data: dict[str, Any], path: Path | str = DEFAULT_SAVE_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def record_campaign_clear(
    stage_id: str,
    rank: str,
    score: int,
    revenue: int,
    path: Path | str = DEFAULT_SAVE_PATH,
) -> bool:
    """Persist campaign clear result. Returns True if new best score/rank."""
    data = load_save(path)
    prev = data["campaign"].get(stage_id)
    is_new_best = (
        prev is None
        or _RANK_ORDER.get(rank, 0) > _RANK_ORDER.get(prev.get("rank", ""), 0)
        or score > int(prev.get("score", -1))
    )
    if prev is None:
        data["campaign"][stage_id] = {
            "rank": rank,
            "score": int(score),
            "revenue": int(revenue),
        }
    else:
        if _RANK_ORDER.get(rank, 0) > _RANK_ORDER.get(prev.get("rank", ""), 0):
            prev["rank"] = rank
        prev["score"] = max(int(prev.get("score", 0)), int(score))
        prev["revenue"] = max(int(prev.get("revenue", 0)), int(revenue))
    save_data(data, path)
    return is_new_best


def record_endless_run(
    difficulty_id: str,
    days: int,
    revenue: int,
    rank: str,
    path: Path | str = DEFAULT_SAVE_PATH,
) -> bool:
    """Persist endless run result. Returns True if new best revenue."""
    data = load_save(path)
    prev = data["endless"].get(difficulty_id)
    is_new_record = prev is None or int(revenue) > int(prev.get("revenue", -1))
    if prev is None:
        data["endless"][difficulty_id] = {
            "days": int(days),
            "revenue": int(revenue),
            "rank": rank,
        }
    else:
        prev["days"] = max(int(prev.get("days", 0)), int(days))
        if int(revenue) >= int(prev.get("revenue", 0)):
            prev["revenue"] = int(revenue)
            prev["rank"] = rank
    save_data(data, path)
    return is_new_record
