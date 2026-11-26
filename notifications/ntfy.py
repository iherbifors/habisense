"""HTTPS JSON publishing with explicit treatment of ambiguous outcomes."""

from dataclasses import dataclass
import http.client
import json
import ssl
from urllib.parse import urlsplit

from config.alerts import AlertConfig
from detection.base import HABIT_LABELS, HabitType


TITLE = "HabiSense 습관 경고"


@dataclass(frozen=True)
class Delivery:
    status: str
    reason: str | None = None
    retry_delay: float | None = None


def message_for(job: dict) -> str:
    if job["kind"] == "test":
        return "HabiSense 테스트 알림입니다."
    label = HABIT_LABELS[job["habit_type"]]
    if job["habit_type"] == HabitType.LEG_SHAKING:
        label = {"left": "왼쪽 ", "right": "오른쪽 "}.get(job["side"], "") + label
    return f"{label} 감지가 설정한 시간 이상 이어졌습니다."


class NtfyTransport:
    def __init__(self, config: AlertConfig) -> None:
        self.config = config

    def send(self, message: str) -> Delivery:
        if self.config.mode == "dry_run":
            return Delivery("mocked")
        address = urlsplit(self.config.ntfy_server)
        connection = http.client.HTTPSConnection(address.hostname, address.port,
                                                 timeout=self.config.timeout_seconds)
        try:
            try:
                connection.connect()
            except ssl.SSLError:
                return Delivery("failed", "tls_error")
            except OSError:
                # The request has not started. Retrying cannot send a duplicate.
                return Delivery("failed", "connect_error", retry_delay=1)

            headers = {"Content-Type": "application/json; charset=utf-8"}
            if self.config.token:
                headers["Authorization"] = f"Bearer {self.config.token}"
            body = json.dumps({"topic": self.config.topic, "title": TITLE, "message": message},
                              ensure_ascii=False).encode("utf-8")
            try:
                connection.request("POST", "/", body=body, headers=headers)
                response = connection.getresponse()
                code = response.status
                retry_after = response.getheader("Retry-After") if code == 429 else None
            except (OSError, http.client.HTTPException):
                return Delivery("uncertain", "response_unavailable")
            if 200 <= code < 300:
                return Delivery("sent")
            if code == 429:
                # Honor bounded numeric Retry-After. Other values stop automatic retries.
                delay = 1 if retry_after is None else (
                    int(retry_after) if retry_after.isascii() and retry_after.isdigit() and len(retry_after) <= 2 else None)
                return Delivery("failed", "http_429", retry_delay=delay if delay is not None and delay <= 10 else None)
            status = "uncertain" if code >= 500 or code == 408 else "failed"
            return Delivery(status, f"http_{code}")
        finally:
            connection.close()
