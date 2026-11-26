"""Read local history and manage notification policy through a JSON API."""

from datetime import date, timedelta
from itertools import chain
import sqlite3

from flask import Blueprint, Response, jsonify, request
from werkzeug.exceptions import HTTPException

from database.statistics import HabitStatistics, HistoryQuery, RECORD_TYPES, SEOUL, history
from web.event_csv import export_events


def _date(name: str) -> date | None:
    raw = request.args.get(name)
    if raw is None:
        return None
    try:
        value = date.fromisoformat(raw)
        if raw == value.isoformat() and date(2, 1, 1) <= value < date.max:
            return value
    except ValueError:
        pass
    raise ValueError(f"{name} 값은 YYYY-MM-DD 형식이어야 합니다.")


def _habit_type() -> str | None:
    value = request.args.get("habit_type")
    if value is not None and value not in RECORD_TYPES:
        raise ValueError("지원하는 habit_type 값을 지정하세요.")
    return value


def _integer(name: str, default: int, maximum: int) -> int:
    raw = request.args.get(name, str(default))
    if not raw.isascii() or not raw.isdigit() or len(raw) > len(str(maximum)) or not 1 <= int(raw) <= maximum:
        raise ValueError(f"{name} 값은 1~{maximum} 사이 정수여야 합니다.")
    return int(raw)


def _range(start: date | None, end: date | None, *, maximum_days: int | None = None) -> None:
    if start is None or end is None:
        return
    if end < start:
        raise ValueError("end 값은 start와 같거나 이후여야 합니다.")
    if maximum_days is not None and (end - start).days >= maximum_days:
        raise ValueError(f"한 번에 최대 {maximum_days}일까지 통계를 조회할 수 있습니다.")


def _history_query(*, paginate: bool = True) -> HistoryQuery:
    start, end = _date("start"), _date("end")
    _range(start, end)
    order = request.args.get("order", "desc")
    if order not in ("asc", "desc"):
        raise ValueError("order는 asc 또는 desc여야 합니다.")
    return HistoryQuery(start, end, _habit_type(), _integer("page", 1, 100000) if paginate else 1,
                        _integer("per_page", 25, 100) if paginate else 25, order)


def _error(code: str, message: str, status: int):
    return jsonify(error={"code": code, "message": message}), status


def create_stage4_api(runtime) -> Blueprint:
    api = Blueprint("stage4", __name__, url_prefix="/api")
    stats = HabitStatistics(runtime.path)

    @api.before_request
    def validate_write():
        if request.method in {"POST", "PATCH"} and request.headers.get("X-HabiSense") != "1":
            return _error("control_header_required", "X-HabiSense 제어 헤더가 필요합니다.", 403)

    @api.after_request
    def prevent_caching(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.errorhandler(ValueError)
    def invalid_request(error):
        return _error("invalid_request", str(error), 400)

    @api.errorhandler(sqlite3.Error)
    def storage_unavailable(error):
        return _error("storage_unavailable", "습관 기록 DB에 접근할 수 없습니다.", 503)

    @api.app_errorhandler(HTTPException)
    def routing_error(error):
        path = request.path
        if path.startswith(("/api/stats/", "/api/notifications/", "/api/dashboard/")) or path in {
            "/api/events", "/api/events/export.csv", "/api/notifications", "/api/settings",
        }:
            response = error.get_response()
            response.set_data(jsonify(error={"code": error.name.lower().replace(" ", "_"),
                                             "message": error.description}).get_data())
            response.mimetype = "application/json"
            return response
        return error

    def current_day() -> date:
        return runtime.clock().astimezone(SEOUL).date()

    @api.get("/stats/today")
    def today():
        return jsonify(data=stats.today(_date("date") or current_day(), _habit_type()))

    @api.get("/stats/weekly", defaults={"days": 7})
    @api.get("/stats/monthly", defaults={"days": 30})
    @api.get("/stats/hourly", defaults={"days": 1})
    def period(days: int):
        end = _date("end") or current_day()
        start = _date("start") or (end - timedelta(days=days - 1))
        _range(start, end, maximum_days=366)
        return jsonify(data=stats.period(start, end, _habit_type()))

    @api.get("/events", defaults={"alerts": False})
    @api.get("/notifications", defaults={"alerts": True})
    def listing(alerts: bool):
        return jsonify(data=history(runtime.path, _history_query(), notifications=alerts))

    @api.get("/events/export.csv")
    def csv_events():
        query = _history_query(paginate=False)
        stream = export_events(runtime.path, query)
        header = next(stream)  # Open the DB before Flask sends the response headers.
        filename = "habisense-demo-events.csv" if runtime.demo else "habisense-events.csv"
        response = Response(chain((header,), stream), content_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                     "X-Content-Type-Options": "nosniff"})
        response.call_on_close(stream.close)
        return response

    @api.route("/settings", methods=["GET", "PATCH"])
    def settings():
        if request.method == "GET":
            return jsonify(data=runtime.public_settings())
        changes = request.get_json(silent=True)
        if not isinstance(changes, dict):
            raise ValueError("JSON 객체로 경고 정책을 지정하세요.")
        return jsonify(data=runtime.public_settings(changes))

    @api.post("/notifications/test")
    def test_notification():
        notification_id = runtime.queue_test()
        if notification_id is None:
            return _error("alerts_disabled", "경고가 비활성화되어 있습니다.", 409)
        return jsonify(data={"id": notification_id, "status": "pending"}), 202

    return api
