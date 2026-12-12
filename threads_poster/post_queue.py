"""投稿キュー（CSV）と投稿済み記録（JSON）。"""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .compose import Item

JST = timezone(timedelta(hours=9))
COLUMNS = ("id", "text", "url", "image_url", "not_before")


def load_items(path: str | Path) -> list[Item]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = {"id", "text"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: 必須列がありません: {', '.join(sorted(missing))}")
        items, seen = [], set()
        for n, row in enumerate(reader, start=2):
            item_id = (row.get("id") or "").strip()
            if not item_id:
                continue  # 空行
            if item_id in seen:
                raise ValueError(f"{path}:{n}: id が重複しています: {item_id}")
            seen.add(item_id)
            items.append(Item(**{c: (row.get(c) or "").strip() for c in COLUMNS}))
        return items


def parse_time(value: str) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("/", "-"))
    return dt if dt.tzinfo else dt.replace(tzinfo=JST)  # タイムゾーンなしは日本時間


class State:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.posted: dict[str, dict] = {}
        if self.path.exists():
            self.posted = json.loads(self.path.read_text(encoding="utf-8") or "{}")

    def is_posted(self, item_id: str) -> bool:
        return item_id in self.posted

    def last_posted_at(self) -> datetime | None:
        times = [parse_time(v["posted_at"]) for v in self.posted.values()
                 if v.get("posted_at")]
        return max(times) if times else None

    def mark(self, item_id: str, post_id: str, now: datetime) -> None:
        self.posted[item_id] = {"post_id": post_id,
                                "posted_at": now.isoformat(timespec="seconds")}
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.posted, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        os.replace(tmp, self.path)


def due_items(items: list[Item], state: State, now: datetime) -> list[Item]:
    out = []
    for item in items:
        if state.is_posted(item.id):
            continue
        nb = parse_time(item.not_before)
        if nb and nb > now:
            continue
        out.append(item)
    return out
