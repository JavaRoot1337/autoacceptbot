import random
from datetime import UTC, datetime, timedelta

from bot.database.repositories.channels import Channel
from bot.texts.ru import parse_tz_offset


def _parse_hhmm(value: str) -> tuple[int, int]:
    parts = value.strip().split(":")
    return int(parts[0]), int(parts[1])


def next_work_window_utc(work_hours: dict, tz_str: str, now_utc: datetime | None = None) -> datetime:
    now = now_utc or datetime.now(UTC)
    if not work_hours.get("enabled"):
        return now

    tz = parse_tz_offset(tz_str)
    local_now = now.astimezone(tz)
    sh, sm = _parse_hhmm(str(work_hours.get("start", "09:00")))
    eh, em = _parse_hhmm(str(work_hours.get("end", "23:00")))

    cur_min = local_now.hour * 60 + local_now.minute
    start_m = sh * 60 + sm
    end_m = eh * 60 + em

    in_window = (
        start_m <= cur_min < end_m
        if start_m <= end_m
        else (cur_min >= start_m or cur_min < end_m)
    )
    if in_window:
        return now

    candidate = local_now.replace(hour=sh, minute=sm, second=0, microsecond=0)
    if candidate <= local_now:
        candidate += timedelta(days=1)
    return candidate.astimezone(UTC)


def compute_approve_at(
    channel: Channel,
    mode_override: str | None = None,
    delay_override: tuple[int, int] | None = None,
    now_utc: datetime | None = None,
) -> datetime:
    now = now_utc or datetime.now(UTC)
    base = next_work_window_utc(channel.work_hours, channel.timezone, now)
    mode = mode_override or channel.mode
    if mode != "delay":
        return base

    dmin, dmax = delay_override if delay_override is not None else (channel.delay_min, channel.delay_max)
    if dmax > dmin > 0:
        sec = random.randint(dmin, dmax)
    elif dmax > 0 and dmin == 0:
        sec = random.randint(0, dmax)
    else:
        sec = max(0, dmin)
    return base + timedelta(seconds=sec)
