"""Calendar statistics and paginated queries, independent of Flask."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from config.alerts import ALERT_HABITS
from database.storage import connect, utc_text
from detection.base import HABIT_LABELS, HabitType


SEOUL = ZoneInfo("Asia/Seoul")
RECORD_TYPES = (*ALERT_HABITS, HabitType.HAND_TO_FACE)


def _boundary(day: date) -> str:
    return utc_text(datetime.combine(day, time.min, SEOUL))


def _local(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(SEOUL)


@dataclass
class Metrics:
    count: int = 0
    total_duration_seconds: float = 0
    longest_duration_seconds: float = 0
    repetition_count: int = 0

    def add(self, row) -> None:
        self.count += row["count"]
        self.total_duration_seconds += row["duration"]
        self.longest_duration_seconds = max(self.longest_duration_seconds, row["longest"])
        self.repetition_count += row["repetitions"]

    def values(self) -> dict:
        return {"count": self.count, "total_duration_seconds": round(self.total_duration_seconds, 3),
                "average_duration_seconds": round(self.total_duration_seconds / self.count, 3) if self.count else 0,
                "longest_duration_seconds": round(self.longest_duration_seconds, 3),
                "repetition_count": self.repetition_count}


class HabitStatistics:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _aggregate(self, start: date, end: date, habit_type: str | None):
        params = [_boundary(start), _boundary(end + timedelta(days=1))]
        filter_type = " AND habit_type = ?" if habit_type is not None else ""
        if habit_type is not None:
            params.append(habit_type)
        with connect(self.path) as db:
            db.create_function("seoul_day", 1, lambda value: _local(value).date().isoformat(), deterministic=True)
            db.create_function("seoul_hour", 1, lambda value: _local(value).hour, deterministic=True)
            return db.execute(
                """SELECT seoul_day(started_at) AS day, seoul_hour(started_at) AS hour, habit_type, side,
                          COUNT(*) AS count, SUM(duration_seconds) AS duration,
                          MAX(duration_seconds) AS longest, SUM(repetition_count) AS repetitions
                   FROM habit_events WHERE started_at >= ? AND started_at < ? AND status != 'reclassified'"""
                + filter_type + " GROUP BY day, hour, habit_type, side", params,
            ).fetchall()

    def period(self, start: date, end: date, habit_type: str | None = None) -> dict:
        return self._summarize(start, end, self._aggregate(start, end, habit_type))

    def today(self, day: date, habit_type: str | None = None) -> dict:
        yesterday = day - timedelta(days=1)
        rows = self._aggregate(yesterday, day, habit_type)
        result = self._summarize(day, day, [row for row in rows if row["day"] == day.isoformat()])
        previous = Metrics()
        for row in rows:
            if row["day"] == yesterday.isoformat():
                previous.add(row)
        change = result["totals"]["count"] - previous.count
        result["yesterday"] = {"date": yesterday.isoformat(), **previous.values()}
        result["change_from_yesterday"] = {"count": change,
                                           "percent": round(change * 100 / previous.count, 2) if previous.count else None}
        return result

    @staticmethod
    def _summarize(start: date, end: date, rows) -> dict:
        daily = {(start + timedelta(days=i)).isoformat(): Metrics() for i in range((end - start).days + 1)}
        hours = [Metrics() for _ in range(24)]
        types = {habit: Metrics() for habit in RECORD_TYPES}
        legs = {side: Metrics() for side in ("left", "right", "unknown")}
        total = Metrics()
        for row in rows:
            total.add(row)
            daily[row["day"]].add(row)
            hours[row["hour"]].add(row)
            types[row["habit_type"]].add(row)
            if row["habit_type"] == HabitType.LEG_SHAKING:
                legs[row["side"]].add(row)
        top = max(types, key=lambda habit: types[habit].count)
        return {
            "timezone": "Asia/Seoul", "start": start.isoformat(), "end": end.isoformat(), "totals": total.values(),
            "daily": [{"date": day, **value.values()} for day, value in daily.items()],
            "hourly": [{"hour": hour, **value.values()} for hour, value in enumerate(hours)],
            "by_habit": {habit: {"label": HABIT_LABELS[habit], **value.values()} for habit, value in types.items()},
            "leg_sides": {side: value.values() for side, value in legs.items()},
            "most_frequent_habit": {"habit_type": top, "label": HABIT_LABELS[top], "count": types[top].count}
            if total.count else None,
        }


@dataclass(frozen=True)
class HistoryQuery:
    start: date | None = None
    end: date | None = None
    habit_type: str | None = None
    page: int = 1
    per_page: int = 25
    order: str = "desc"

    def where(self, timestamp_column: str) -> tuple[str, list]:
        clauses = []
        params = []
        if self.start is not None:
            clauses.append(f"{timestamp_column} >= ?")
            params.append(_boundary(self.start))
        if self.end is not None:
            clauses.append(f"{timestamp_column} < ?")
            params.append(_boundary(self.end + timedelta(days=1)))
        if self.habit_type is not None:
            clauses.append("records.habit_type = ?")
            params.append(self.habit_type)
        return " AND ".join(clauses) if clauses else "1", params


def _history_source(query: HistoryQuery, notifications: bool):
    if notifications:
        table = "notifications"
        time_field = "records.created_at"
        join = ""
        columns = ("records.id, records.event_id, records.kind, records.habit_type, records.side, records.mode, "
                   "records.status, records.attempts, records.reason, records.created_at, records.updated_at")
    else:
        table = "habit_events"
        time_field = "records.started_at"
        join = " LEFT JOIN notifications n ON n.event_id = records.event_id"
        columns = "records.*, COALESCE(n.status, 'none') AS notification_status"
    where, params = query.where(time_field)
    if not notifications:
        where += " AND records.status != 'reclassified'"
    direction = "ASC" if query.order == "asc" else "DESC"
    selection = (f"SELECT {columns} FROM {table} records{join} WHERE {where} "
                 f"ORDER BY {time_field} {direction}, records.id {direction}")
    return table, where, params, selection


def history(path: Path, query: HistoryQuery, *, notifications: bool = False) -> dict:
    table, where, params, selection = _history_source(query, notifications)
    with connect(path) as db:
        db.execute("BEGIN")
        total = db.execute(f"SELECT COUNT(*) FROM {table} records WHERE {where}", params).fetchone()[0]
        rows = db.execute(selection + " LIMIT ? OFFSET ?",
                          [*params, query.per_page, (query.page - 1) * query.per_page]).fetchall()
    items = [dict(row) for row in rows]
    for item in items:
        item["label"] = HABIT_LABELS.get(item["habit_type"]) if item["habit_type"] else "테스트 알림"
    return {"items": items, "pagination": {"page": query.page, "per_page": query.per_page, "total": total}}


def event_rows(path: Path, query: HistoryQuery):
    _, _, params, selection = _history_source(query, False)
    with connect(path) as db:
        yield from db.execute(selection, params)
