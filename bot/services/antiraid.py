import time
from collections import deque
from dataclasses import dataclass


@dataclass(slots=True)
class AntiraidTrigger:
    count: int
    window_sec: int
    threshold: int
    action: str


class AntiraidService:
    def __init__(self) -> None:
        self._windows: dict[int, deque[float]] = {}
        self._last_alert_at: dict[int, float] = {}

    def record_and_check(
        self,
        chat_id: int,
        config: dict,
        now: float | None = None,
    ) -> AntiraidTrigger | None:
        if not config.get("enabled", True):
            return None

        ts = now if now is not None else time.monotonic()
        window_sec = max(5, int(config.get("window_sec", 60)))
        threshold = max(2, int(config.get("threshold", 50)))

        dq = self._windows.setdefault(chat_id, deque())
        dq.append(ts)
        cutoff = ts - window_sec
        while dq and dq[0] < cutoff:
            dq.popleft()

        if len(dq) <= threshold:
            return None

        last_alert = self._last_alert_at.get(chat_id)
        if last_alert is not None and ts - last_alert < window_sec:
            return None

        self._last_alert_at[chat_id] = ts
        return AntiraidTrigger(
            count=len(dq),
            window_sec=window_sec,
            threshold=threshold,
            action=str(config.get("action", "hold")),
        )

    def reset(self, chat_id: int) -> None:
        self._windows.pop(chat_id, None)
        self._last_alert_at.pop(chat_id, None)
