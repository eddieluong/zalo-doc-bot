"""Counts AI calls/tokens and Zalo messages, and formats the /usage report.

Google has no API for remaining free-tier quota, so the bot counts what it used itself and compares
it with the daily request limit you copy from AI Studio into .env (GEMINI_RPD).
"""
import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config

log = logging.getLogger(__name__)
_store = None
PACIFIC = ZoneInfo("America/Los_Angeles")  # Gemini daily quotas reset at midnight Pacific time
LOCAL = ZoneInfo("Asia/Ho_Chi_Minh")


def _get_store():
    global _store
    if _store is None:
        from store import Store
        _store = Store()
    return _store


def record_ai(model: str, in_tokens: int, out_tokens: int) -> None:
    try:
        _get_store().add_usage("ai", model, in_tokens or 0, out_tokens or 0)
    except Exception:  # counting must never break an answer
        log.exception("usage record failed")


def record_zalo(messages: int) -> None:
    try:
        _get_store().add_usage("zalo", count=messages)
    except Exception:
        log.exception("usage record failed")


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def next_reset_local(now: float | None = None) -> datetime:
    """When the Gemini daily quota resets (midnight Pacific), in Vietnam time."""
    day_start = datetime.fromtimestamp(now or time.time(), PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
    return (day_start + timedelta(days=1)).astimezone(LOCAL)


def report(now: float | None = None) -> str:
    store = _get_store()
    now = now or time.time()
    day_start = datetime.fromtimestamp(now, PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
    reset_local = (day_start + timedelta(days=1)).astimezone(LOCAL)
    month_start = datetime.fromtimestamp(now, LOCAL).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    calls, tok_in, tok_out = store.usage_since("ai", day_start.timestamp())
    zalo_sent, _, _ = store.usage_since("zalo", month_start.timestamp())
    tokens = tok_in + tok_out

    lines = []
    if config.GEMINI_RPD:
        left = max(0, config.GEMINI_RPD - calls)
        lines.append(f"Hôm nay đã dùng {_fmt(calls)}/{_fmt(config.GEMINI_RPD)} lượt ({calls * 100 // config.GEMINI_RPD}%)")
        lines.append(f"Còn khoảng {_fmt(left)} câu hỏi")
    else:
        lines.append(f"Hôm nay đã dùng {_fmt(calls)} lượt (điền GEMINI_RPD vào .env để biết còn bao nhiêu)")
    avg = f", trung bình {_fmt(tokens // calls)}/câu" if calls else ""
    lines.append(f"Token đã dùng: {_fmt(tokens)}{avg}")
    lines.append(f"Reset lúc {reset_local:%H:%M} ngày {reset_local:%d/%m}")
    if config.ZALO_MONTHLY_QUOTA:
        lines.append(f"Zalo tháng {month_start:%m}: {_fmt(zalo_sent)}/{_fmt(config.ZALO_MONTHLY_QUOTA)} tin "
                     f"({zalo_sent * 100 // config.ZALO_MONTHLY_QUOTA}%)")
    return "\n".join(lines)
