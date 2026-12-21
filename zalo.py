"""Minimal client for the Zalo Bot Platform API (https://bot.zaloplatforms.com/docs/)."""
import logging

import config
import net
import usage

log = logging.getLogger(__name__)
MAX_TEXT = 2000  # sendMessage limit


class ZaloError(Exception):
    def __init__(self, code, description):
        super().__init__(f"Zalo API error {code}: {description}")
        self.code = code


class ZaloBot:
    def __init__(self, token: str = config.ZALO_BOT_TOKEN):
        if not token:
            raise SystemExit("Thiếu ZALO_BOT_TOKEN (xem .env.example)")
        self.base = f"{config.ZALO_API_BASE}/bot{token}"
        self.http = net.client(timeout=60)

    def call(self, method: str, _http_timeout: float = 60, **params):
        resp = self.http.post(f"{self.base}/{method}", json=params, timeout=_http_timeout)
        data = resp.json()
        log.debug("%s -> %s", method, str(data)[:300])
        if not data.get("ok"):
            raise ZaloError(data.get("error_code"), data.get("description"))
        return data.get("result")

    def get_me(self):
        return self.call("getMe")

    def get_update(self, timeout: int = 30):
        """Long-poll one event. Returns None when nothing arrived within the timeout."""
        try:
            return self.call("getUpdates", _http_timeout=timeout + 10, timeout=str(timeout))
        except ZaloError as e:
            if e.code == 408:
                return None
            raise

    def delete_webhook(self):
        return self.call("deleteWebhook")

    def set_webhook(self, url: str, secret: str):
        return self.call("setWebhook", url=url, secret_token=secret)

    def typing(self, chat_id: str):
        try:
            self.call("sendChatAction", chat_id=chat_id, action="typing")
        except Exception as e:  # cosmetic only
            log.debug("typing failed: %s", e)

    def send_text(self, chat_id: str, text: str):
        for part in split_text(text):
            self.call("sendMessage", chat_id=chat_id, text=part)
            usage.record_zalo(1)


def split_text(text: str, limit: int = MAX_TEXT - 50) -> list[str]:
    """Split on paragraph/line/space boundaries so each part fits sendMessage."""
    text = text.strip() or "(trống)"
    parts = []
    while len(text) > limit:
        cut = max(text.rfind("\n\n", 0, limit), text.rfind("\n", 0, limit), text.rfind(" ", 0, limit))
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    parts.append(text)
    return parts
