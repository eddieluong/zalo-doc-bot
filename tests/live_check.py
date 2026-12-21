"""Live Q&A check against the real AI with a real document:  .venv/bin/python -u tests/live_check.py"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # loads .env
import ingest
import bot as botmod
from store import Store

DOC = Path.home() / "Downloads/Handout 4 - Bài tập chuyên đề Ứng dụng Follow up questions.docx"
QUESTIONS = [
    ("Tài liệu có bao nhiêu dạng bài?", "8 dạng"),
    ("Dạng 3 là dạng gì?", "Nêu lý do"),
    ("Mỗi dạng gồm những bài tập nào?", "3 bài: sắp xếp từ thành câu, nối hai nửa câu, sắp xếp ý"),
    ("Cho mình đáp án Bài 2 nối câu của Dạng 1", "1-b, 2-d, 3-e, 4-a, 5-c"),
    ("Sắp xếp các ý của câu 'How do you usually find news?' ở Bài 3 Dạng 1", "B → D → E → A → C"),
    ("Ở Dạng 8 Bài 2, câu 'Travelling by car is more flexible' ghép với vế nào?", "c (while travelling by train is often more relaxing)"),
    ("Còn câu 3 trong bài đó thì sao?", "a (while going to a gym provides more equipment) — cần nhớ ngữ cảnh"),
    ("dang 5 noi ve gi", "Quan điểm – đồng ý / không đồng ý"),
    ("Tài liệu có hướng dẫn cách chấm điểm IELTS Speaking không?", "Không đề cập"),
]

db = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(config.ROOT / "data" / "live_check.db")
db.unlink(missing_ok=True)
out = []
b = botmod.DocBot(Store(db), send=lambda chat_id, text: out.append(text))
t0 = time.time()
b.save("test", DOC.name, "file", ingest.extract(DOC.read_bytes(), DOC.name))
print("NẠP:", out[-1], "\n")
for i, (q, expected) in enumerate(QUESTIONS, 1):
    if i > 1:
        time.sleep(13)
    t = time.time()
    b.handle({"event_name": "message.text.received",
              "message": {"message_id": str(i), "from": {"id": "u"}, "chat": {"id": "test"}, "text": q}})
    print(f"[{i}] HỎI: {q}\n    ĐÁP ÁN ĐÚNG: {expected}\n    BOT ({time.time() - t:.1f}s): {out[-1]}\n")
print(f"models={config.GEMINI_MODELS} tổng {time.time() - t0:.0f}s")
