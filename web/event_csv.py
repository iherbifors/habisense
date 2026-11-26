"""CSV encoding for local event exports."""

import csv
from datetime import datetime
from itertools import chain

from database.statistics import SEOUL, event_rows
from detection.base import HABIT_LABELS


class _Line:
    def write(self, value: str) -> str:
        return value


def _cell(value):
    if isinstance(value, str):
        value = value.replace(chr(0), "")
        if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
    return value


def _local(value: str | None) -> str:
    return datetime.fromisoformat(value).astimezone(SEOUL).isoformat() if value else ""


def export_events(path, query):
    writer = csv.writer(_Line())
    rows = event_rows(path, query)
    try:
        first = next(rows, None)
        yield "\ufeff" + writer.writerow(("이벤트 ID", "습관", "좌우", "시작 (한국 시간)", "감지 확정 (한국 시간)",
                                            "종료 (한국 시간)", "관측 지속 (초)", "반복 진동", "상태", "알림 전송 상태"))
        if first is not None:
            for row in chain((first,), rows):
                values = (row["event_id"], HABIT_LABELS[row["habit_type"]], row["side"], _local(row["started_at"]),
                          _local(row["detected_at"]), _local(row["ended_at"]), row["duration_seconds"],
                          row["repetition_count"], row["status"], row["notification_status"])
                yield writer.writerow([_cell(value) for value in values])
    finally:
        rows.close()
