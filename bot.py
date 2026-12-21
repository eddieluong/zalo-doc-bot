"""Zalo document Q&A bot.

    python bot.py poll        # long-polling (no public URL needed) - dev / small use
    python bot.py webhook     # HTTP server for Zalo webhooks - production
    python bot.py cli         # chat in the terminal, no Zalo needed (to test)
"""
import json
import logging
import os
import re
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config
import ingest
import llm
import usage
from store import Store
from user_error import UserError

log = logging.getLogger("bot")

HELP = """Mình là bot hỏi đáp tài liệu.

Nạp tài liệu (mình nhớ hết, gửi thêm bao nhiêu cũng được):
- Gửi file PDF, Word (.docx), Excel (.xlsx), TXT
- Gửi ảnh chụp trang tài liệu
- Gửi link trang web, link PDF, Google Docs công khai
- Dán đoạn văn dài, hoặc gõ: /them <nội dung>

Hỏi: cứ nhắn câu hỏi bình thường.

Lệnh:
/ds - danh sách tài liệu đã nạp
/xoa <số> - xóa 1 tài liệu (số lấy từ /ds)
/xoahet - xóa toàn bộ tài liệu của cuộc trò chuyện này
/quen - quên lịch sử hỏi đáp (vẫn giữ tài liệu)
/usage - đã dùng bao nhiêu % lượt AI hôm nay, giờ reset
/help - hướng dẫn"""

URL_ONLY = re.compile(r"^\s*(https?://\S+)\s*$")


def strip_accents_cmd(text: str) -> str:
    """'/xóa 2' and '/XOA 2' both become '/xoa 2'."""
    table = str.maketrans("áàảãạăắằẳẵặâấầẩẫậđéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ",
                          "aaaaaaaaaaaaaaaaadeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyy")
    return text.lower().translate(table)


class DocBot:
    def __init__(self, store: Store, send, typing=lambda chat_id: None):
        self.store = store
        self.send = send          # send(chat_id, text)
        self.typing = typing      # typing(chat_id)
        self.locks: dict[str, threading.Lock] = {}
        self.locks_guard = threading.Lock()

    def lock_for(self, chat_id: str) -> threading.Lock:
        with self.locks_guard:
            return self.locks.setdefault(chat_id, threading.Lock())

    # ---- entry point -----------------------------------------------------
    def handle(self, update: dict) -> None:
        event = update.get("event_name", "")
        msg = update.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        if not chat_id or (msg.get("from") or {}).get("is_bot"):
            return
        # One message at a time per chat, so a question asked right after a file waits for that file.
        with self.lock_for(chat_id):
            try:
                self._dispatch(event, msg, chat_id)
            except UserError as e:
                self.send(chat_id, str(e))
            except Exception:
                log.exception("failed on %s", event)
                self.send(chat_id, "Có lỗi khi xử lý tin nhắn này, bạn thử lại sau ít phút nhé.")

    def _dispatch(self, event: str, msg: dict, chat_id: str) -> None:
        if event == "message.text.received":
            self.on_text(chat_id, clean_mention(msg.get("text", "")))
        elif event == "message.file.received":
            self.on_file(chat_id, msg)
        elif event == "message.image.received":
            self.on_image(chat_id, msg)
        elif event == "message.link.received":
            caption = clean_mention(msg.get("caption", ""))
            self.add_link(chat_id, msg.get("link_url", ""), fallback_title=msg.get("title", ""))
            if caption.endswith("?"):
                self.ask(chat_id, caption)
        elif event == "message.voice.received":
            self.send(chat_id, "Mình chưa nghe được tin nhắn thoại, bạn gõ chữ giúp mình nhé.")
        elif event == "message.sticker.received":
            pass
        else:
            self.send(chat_id, "Mình chưa xử lý được loại tin nhắn này. Gõ /help để xem cách dùng.")

    # ---- handlers --------------------------------------------------------
    def on_text(self, chat_id: str, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if text.startswith("/"):
            return self.command(chat_id, text)
        if m := URL_ONLY.match(text):
            return self.add_link(chat_id, m.group(1))
        if len(text) >= config.AUTO_DOC_CHARS:
            return self.add_text(chat_id, text)
        self.ask(chat_id, text)

    def command(self, chat_id: str, text: str) -> None:
        cmd, _, arg = text.partition(" ")
        cmd = strip_accents_cmd(cmd)
        arg = arg.strip()
        if cmd in ("/help", "/start", "/huongdan"):
            self.send(chat_id, HELP)
        elif cmd in ("/them", "/add"):
            if not arg:
                self.send(chat_id, "Gõ /them rồi dán nội dung (hoặc link) ngay sau đó.")
            elif URL_ONLY.match(arg):
                self.add_link(chat_id, arg)
            else:
                self.add_text(chat_id, arg)
        elif cmd in ("/ds", "/list"):
            self.send(chat_id, self.library_text(chat_id))
        elif cmd in ("/xoa", "/del"):
            if not arg.isdigit():
                self.send(chat_id, "Gõ /xoa <số>, ví dụ /xoa 3. Xem số bằng lệnh /ds.")
            elif self.store.delete_document(chat_id, int(arg)):
                self.send(chat_id, f"Đã xóa tài liệu số {arg}.")
            else:
                self.send(chat_id, f"Không có tài liệu số {arg}. Xem /ds.")
        elif cmd in ("/xoahet", "/clear"):
            if strip_accents_cmd(arg) != "ok":
                self.send(chat_id, "Lệnh này xóa TOÀN BỘ tài liệu và lịch sử hỏi đáp, không khôi phục được. "
                                   "Chắc chắn thì gõ: /xoahet ok")
            else:
                n = self.store.delete_all(chat_id)
                self.send(chat_id, f"Đã xóa {n} tài liệu và lịch sử hỏi đáp.")
        elif cmd in ("/usage", "/token", "/quota", "/hanmuc"):
            self.send(chat_id, usage.report())
        elif cmd in ("/quen", "/forget"):
            self.store.clear_history(chat_id)
            self.send(chat_id, "Đã quên lịch sử hỏi đáp. Tài liệu vẫn còn nguyên.")
        else:
            self.send(chat_id, "Không có lệnh này. Gõ /help để xem các lệnh.")

    def on_file(self, chat_id: str, msg: dict) -> None:
        name = msg.get("file_name") or "tai-lieu"
        if (msg.get("file_size") or 0) > config.MAX_FILE_MB * 1024 * 1024:
            raise ingest.IngestError(f"File lớn hơn {config.MAX_FILE_MB}MB, mình chưa nhận được.")
        self.typing(chat_id)
        data, ctype = ingest.download(msg["file_url"])  # Zalo file URLs expire: fetch right away
        self.save(chat_id, name, f"file:{name}", ingest.extract(data, name, ctype))

    def on_image(self, chat_id: str, msg: dict) -> None:
        caption = clean_mention(msg.get("caption", ""))
        self.typing(chat_id)
        data, ctype = ingest.download(msg["photo_url"])
        text = llm.transcribe_image(data, ingest.image_media_type(data, ctype))
        title = caption if caption and not caption.endswith("?") else f"Ảnh {datetime.now():%d/%m %H:%M}"
        self.save(chat_id, title[:80], "image", text)
        if caption.endswith("?"):
            self.ask(chat_id, caption)

    def add_link(self, chat_id: str, url: str, fallback_title: str = "") -> None:
        if not url:
            return
        self.typing(chat_id)
        title, text = ingest.from_url(url)
        self.save(chat_id, title or fallback_title or url, url, text)

    def add_text(self, chat_id: str, text: str) -> None:
        first_line = text.strip().splitlines()[0]
        title = first_line[:60] + ("…" if len(first_line) > 60 else "")
        self.save(chat_id, title, "text", text)

    def save(self, chat_id: str, title: str, source: str, text: str) -> None:
        text = (text or "").strip()
        if len(text) < 20:
            raise ingest.IngestError("Mình không tìm thấy chữ nào trong nội dung này.")
        doc_id = self.store.add_document(chat_id, title, source, text)
        count = len(self.store.list_documents(chat_id))
        self.send(chat_id, f"Đã lưu tài liệu số {doc_id}: \"{title}\" ({len(text):,} ký tự).\n"
                           f"Thư viện hiện có {count} tài liệu. Cứ hỏi nhé!")

    def ask(self, chat_id: str, question: str) -> None:
        total = self.store.total_chars(chat_id)
        if total == 0:
            self.send(chat_id, "Bạn chưa gửi tài liệu nào. Gửi file, ảnh, link hoặc dán nội dung vào trước, "
                               "rồi hỏi mình nhé. Gõ /help để xem hướng dẫn.")
            return
        self.typing(chat_id)
        if total <= config.FULL_CONTEXT_CHARS:
            docs = [(d["title"], d["content"]) for d in self.store.get_documents(chat_id)]
            note = ""
        else:
            hits = self.store.search(chat_id, question)
            docs = [(f'{h["title"]} (đoạn {h["seq"] + 1})', h["text"]) for h in hits]
            titles = ", ".join(f'"{d["title"]}"' for d in self.store.list_documents(chat_id))
            note = (f"\n\nThư viện quá lớn nên trên đây chỉ là các đoạn liên quan nhất tới câu hỏi. "
                    f"Toàn bộ tài liệu trong thư viện: {titles}.")
        history = self.store.recent_turns(chat_id)
        reply = llm.answer(question, docs, history, note)
        self.store.add_turn(chat_id, question, reply)
        self.send(chat_id, reply)

    def library_text(self, chat_id: str) -> str:
        docs = self.store.list_documents(chat_id)
        if not docs:
            return "Chưa có tài liệu nào. Gửi file/ảnh/link hoặc dán nội dung để bắt đầu."
        lines = [f"{d['id']}. {d['title']} ({d['chars']:,} ký tự, {datetime.fromtimestamp(d['created_at']):%d/%m/%Y})"
                 for d in docs]
        return "Tài liệu đã nạp:\n" + "\n".join(lines) + "\n\nXóa: /xoa <số>"


def clean_mention(text: str) -> str:
    """In groups the bot only sees messages that @mention it; drop the leading mention."""
    text = (text or "").strip()
    if text.startswith("@/"):  # Zalo web can prefix commands with "@"
        return text[1:]
    return re.sub(r"^\s*@\S+\s*", "", text).strip()


# ---- runners -------------------------------------------------------------
class Deduper:
    """Zalo may deliver an event twice; skip repeats by message_id."""

    def __init__(self, size: int = 2000):
        self.seen, self.order, self.lock = set(), deque(), threading.Lock()

    def first_time(self, update: dict) -> bool:
        key = (update.get("event_name"), (update.get("message") or {}).get("message_id"))
        with self.lock:
            if key in self.seen:
                return False
            self.seen.add(key)
            self.order.append(key)
            if len(self.order) > 2000:
                self.seen.discard(self.order.popleft())
            return True


def make_zalo_bot():
    from zalo import ZaloBot

    zalo = ZaloBot()
    me = zalo.get_me()
    log.info("connected as %s", me)
    return zalo, DocBot(Store(), send=zalo.send_text, typing=zalo.typing)


def run_poll() -> None:
    zalo, bot = make_zalo_bot()
    try:
        zalo.delete_webhook()  # getUpdates only works without a webhook
    except Exception as e:  # Zalo answers 400 when no webhook was ever set
        log.info("deleteWebhook: %s (ok if no webhook was set)", e)
    pool, dedupe = ThreadPoolExecutor(config.WORKERS), Deduper()
    log.info("polling...")
    while True:
        try:
            update = zalo.get_update(timeout=30)
        except Exception as e:
            log.warning("getUpdates failed: %s; retrying in 5s", e)
            time.sleep(5)
            continue
        if update:
            msg = update.get("message") or {}
            log.info("event %s chat=%s", update.get("event_name"), (msg.get("chat") or {}).get("id"))
        if update and dedupe.first_time(update):
            pool.submit(bot.handle, update)


def run_webhook() -> None:
    if len(config.WEBHOOK_SECRET) < 8:
        raise SystemExit("Đặt WEBHOOK_SECRET (8-256 ký tự) trong .env, rồi setWebhook với cùng secret đó.")
    _, bot = make_zalo_bot()
    pool, dedupe = ThreadPoolExecutor(config.WORKERS), Deduper()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.headers.get("X-Bot-Api-Secret-Token") != config.WEBHOOK_SECRET:
                self.send_response(403)
                self.end_headers()
                return
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200)  # answer fast; work happens in the pool
            self.end_headers()
            try:
                update = json.loads(body)
            except ValueError:
                return
            update = update.get("result", update)
            if dedupe.first_time(update):
                pool.submit(bot.handle, update)

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    log.info("webhook listening on :%s", config.WEBHOOK_PORT)
    ThreadingHTTPServer(("0.0.0.0", config.WEBHOOK_PORT), Handler).serve_forever()


def run_cli() -> None:
    """Terminal chat that fakes Zalo events. Type text, or: file <path>, image <path>."""
    import mimetypes
    from pathlib import Path

    bot = DocBot(Store(), send=lambda chat_id, text: print(f"\nBOT> {text}\n"))
    print("Chế độ thử (không cần Zalo). Gõ câu hỏi, /help, 'file <đường dẫn>' hoặc 'image <đường dẫn>'. Ctrl+C để thoát.")
    n = 0
    while True:
        try:
            line = input("BẠN> ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        n += 1
        msg = {"message_id": f"cli{n}", "from": {"id": "cli", "is_bot": False}, "chat": {"id": "cli", "chat_type": "PRIVATE"}}
        kind, _, path = line.partition(" ")
        if kind in ("file", "image") and Path(path).expanduser().is_file():
            p = Path(path).expanduser()
            data, ctype = p.read_bytes(), mimetypes.guess_type(p.name)[0] or ""
            # Bypass download: extract straight from disk.
            with bot.lock_for("cli"):
                try:
                    if kind == "image":
                        bot.save("cli", p.stem, "image", llm.transcribe_image(data, ingest.image_media_type(data, ctype)))
                    else:
                        bot.save("cli", p.name, f"file:{p.name}", ingest.extract(data, p.name, ctype))
                except UserError as e:
                    print(f"\nBOT> {e}\n")
            continue
        bot.handle({"event_name": "message.text.received", "message": {**msg, "text": line}})


if __name__ == "__main__":
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    mode = sys.argv[1] if len(sys.argv) > 1 else "poll"
    {"poll": run_poll, "webhook": run_webhook, "cli": run_cli}.get(mode, lambda: print(__doc__))()
