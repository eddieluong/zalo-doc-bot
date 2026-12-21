"""Counts AI calls/tokens and Zalo messages, and formats the /token report.

Google has no API for remaining free-tier quota, so the bot counts what it used itself and compares
it with the limits you copy from AI Studio into .env (GEMINI_RPM / GEMINI_TPM / GEMINI_RPD).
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


def report(now: float | None = None) -> str:
    store = _get_store()
    now = now or time.time()
    pac_now = datetime.fromtimestamp(now, PACIFIC)
    day_start = pac_now.replace(hour=0, minute=0, second=0, microsecond=0)
    reset_local = (day_start + timedelta(days=1)).astimezone(LOCAL)
    month_start = datetime.fromtimestamp(now, LOCAL).replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    day_calls, day_in, day_out = store.usage_since("ai", day_start.timestamp())
    min_calls, min_in, min_out = store.usage_since("ai", now - 60)
    zalo_month, _, _ = store.usage_since("zalo", month_start.timestamp())

    lines = [f"AI ({config.LLM_PROVIDER}) hôm nay, tính từ lúc reset gần nhất:",
             f"- {_fmt(day_calls)} lượt gọi, {_fmt(day_in)} token vào, {_fmt(day_out)} token ra",
             f"- 1 phút qua: {_fmt(min_calls)} lượt, {_fmt(min_in + min_out)} token"]
    limits = []
    if config.GEMINI_RPD:
        limits.append(f"- Lượt/ngày: còn ~{_fmt(max(0, config.GEMINI_RPD - day_calls))} / {_fmt(config.GEMINI_RPD)}")
    if config.GEMINI_RPM:
        limits.append(f"- Lượt/phút: còn ~{_fmt(max(0, config.GEMINI_RPM - min_calls))} / {_fmt(config.GEMINI_RPM)}")
    if config.GEMINI_TPM:
        limits.append(f"- Token/phút: còn ~{_fmt(max(0, config.GEMINI_TPM - min_in - min_out))} / {_fmt(config.GEMINI_TPM)}")
    if limits:
        lines += ["Ước tính còn lại (theo hạn mức trong .env):"] + limits
    else:
        lines.append("Chưa điền hạn mức nên chưa tính được phần còn lại. Xem hạn mức ở aistudio.google.com "
                     "(mục Usage) rồi điền GEMINI_RPD, GEMINI_RPM, GEMINI_TPM vào .env.")
    lines.append(f"Lượt/ngày reset lúc {reset_local:%H:%M %d/%m} (giờ VN).")
    zalo_line = f"Zalo tháng {month_start:%m}: bot đã gửi {_fmt(zalo_month)}"
    if config.ZALO_MONTHLY_QUOTA:
        zalo_line += f" / {_fmt(config.ZALO_MONTHLY_QUOTA)} tin (còn ~{_fmt(max(0, config.ZALO_MONTHLY_QUOTA - zalo_month))})"
    lines += ["", zalo_line + ".", "Số liệu do bot tự đếm, chỉ để tham khảo; số chính xác xem trên AI Studio và Zalo Bot Creator."]
    return "\n".join(lines)
