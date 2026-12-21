"""Offline tests: Zalo and Claude are faked, so no tokens or network are needed."""
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("GEMINI_API_KEY", "test")

import pytest

import bot as botmod
import config
import ingest
import llm
from store import Store, chunk_text
from zalo import split_text


@pytest.fixture
def env(tmp_path, monkeypatch):
    sent, calls = [], []

    def fake_answer(question, docs, history, note=""):
        calls.append({"question": question, "docs": list(docs), "history": list(history), "note": note})
        return f"TRẢ LỜI: {question}"

    monkeypatch.setattr(llm, "answer", fake_answer)
    monkeypatch.setattr(llm, "transcribe_image", lambda data, mt: "Nội dung chữ đọc được từ ảnh chụp tài liệu.")
    b = botmod.DocBot(Store(tmp_path / "t.db"), send=lambda chat_id, text: sent.append((chat_id, text)))
    return b, sent, calls


def text_update(chat, text, mid="1"):
    return {"event_name": "message.text.received",
            "message": {"message_id": mid, "from": {"id": "u", "is_bot": False},
                        "chat": {"id": chat, "chat_type": "PRIVATE"}, "text": text}}


LONG_DOC = "Quy định nghỉ phép\n\n" + "Nhân viên được nghỉ phép 12 ngày mỗi năm. " * 30


def test_ask_without_documents(env):
    b, sent, calls = env
    b.handle(text_update("A", "Nghỉ phép mấy ngày?"))
    assert "chưa gửi tài liệu" in sent[-1][1] and not calls


def test_long_text_becomes_document_then_answer_uses_it(env):
    b, sent, calls = env
    b.handle(text_update("A", LONG_DOC))
    assert "Đã lưu tài liệu số 1" in sent[-1][1]
    b.handle(text_update("A", "Nghỉ phép mấy ngày?"))
    assert calls[-1]["docs"][0][0] == "Quy định nghỉ phép"
    assert "12 ngày" in calls[-1]["docs"][0][1]
    # Second question carries the first Q&A as history.
    b.handle(text_update("A", "Còn ngày lễ thì sao?"))
    assert calls[-1]["history"][0]["question"] == "Nghỉ phép mấy ngày?"


def test_libraries_are_separate_per_chat(env):
    b, sent, calls = env
    b.handle(text_update("A", "/them " + LONG_DOC))
    b.handle(text_update("B", "Nghỉ phép mấy ngày?"))
    assert "chưa gửi tài liệu" in sent[-1][1]


def test_multiple_documents_are_remembered(env):
    b, sent, calls = env
    b.handle(text_update("A", "/them " + LONG_DOC))
    b.handle(text_update("A", "/them Bảng giá\n\nGói cơ bản giá 99.000 đồng một tháng, gói nâng cao 199.000 đồng."))
    b.handle(text_update("A", "/ds"))
    assert "1. Quy định nghỉ phép" in sent[-1][1] and "2. Bảng giá" in sent[-1][1]
    b.handle(text_update("A", "Gói cơ bản giá bao nhiêu?"))
    assert [t for t, _ in calls[-1]["docs"]] == ["Quy định nghỉ phép", "Bảng giá"]


def test_retrieval_mode_matches_without_diacritics(env, monkeypatch):
    b, sent, calls = env
    monkeypatch.setattr(config, "FULL_CONTEXT_CHARS", 100)
    b.handle(text_update("A", "/them " + LONG_DOC))
    b.handle(text_update("A", "/them Bảng giá\n\nGói cơ bản giá 99.000 đồng một tháng."))
    b.handle(text_update("A", "goi co ban gia bao nhieu"))
    titles = [t for t, _ in calls[-1]["docs"]]
    assert titles[0].startswith("Bảng giá")
    assert "Toàn bộ tài liệu" in calls[-1]["note"]


def test_delete_commands(env):
    b, sent, calls = env
    b.handle(text_update("A", "/them " + LONG_DOC))
    b.handle(text_update("A", "/xóa 1"))
    assert "Đã xóa tài liệu số 1" in sent[-1][1]
    b.handle(text_update("A", "/them " + LONG_DOC))
    b.handle(text_update("A", "/xoahet"))
    assert "/xoahet ok" in sent[-1][1]
    assert len(b.store.list_documents("A")) == 1
    b.handle(text_update("A", "/xoahet ok"))
    assert b.store.list_documents("A") == []


def test_file_event_docx(env, monkeypatch):
    import docx

    d = docx.Document()
    d.add_paragraph("Hợp đồng thuê nhà, giá thuê 5 triệu đồng mỗi tháng.")
    buf = io.BytesIO()
    d.save(buf)
    monkeypatch.setattr(ingest, "download", lambda url: (buf.getvalue(), ""))
    b, sent, calls = env
    b.handle({"event_name": "message.file.received",
              "message": {"message_id": "f1", "from": {"id": "u"}, "chat": {"id": "A"},
                          "file_url": "https://x/y", "file_name": "hopdong.docx", "file_size": 1000}})
    assert "Đã lưu tài liệu số 1: \"hopdong.docx\"" in sent[-1][1]
    assert "5 triệu" in b.store.get_documents("A")[0]["content"]


def test_xlsx_extract():
    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.append(["Sản phẩm", "Giá"])
    wb.active.append(["Ổ cắm", 150000])
    buf = io.BytesIO()
    wb.save(buf)
    text = ingest.extract(buf.getvalue(), "gia.xlsx")
    assert "Ổ cắm | 150000" in text


def test_image_with_question_caption_saves_then_answers(env, monkeypatch):
    monkeypatch.setattr(ingest, "download", lambda url: (b"\x89PNG\r\n\x1a\nxxxx", "image/png"))
    b, sent, calls = env
    b.handle({"event_name": "message.image.received",
              "message": {"message_id": "i1", "from": {"id": "u"}, "chat": {"id": "G", "chat_type": "GROUP"},
                          "photo_url": "https://x/p.png", "caption": "@DocBot trang này nói gì?"}})
    assert "Đã lưu tài liệu số 1" in sent[0][1]
    assert calls[-1]["question"] == "trang này nói gì?"


def test_unsupported_file_type_message(env, monkeypatch):
    monkeypatch.setattr(ingest, "download", lambda url: (b"\x00\x01\x02" * 100, "application/octet-stream"))
    b, sent, calls = env
    b.handle({"event_name": "message.file.received",
              "message": {"message_id": "f2", "from": {"id": "u"}, "chat": {"id": "A"},
                          "file_url": "https://x", "file_name": "a.bin"}})
    assert "chưa đọc được loại file" in sent[-1][1]


def test_html_to_text_and_google_export():
    html = "<html><head><title>Trang A</title><script>x=1</script></head><body><nav>menu</nav><article><p>Nội dung chính</p></article></body></html>"
    assert ingest.html_to_text(html) == "Nội dung chính"
    assert ingest.html_title(html) == "Trang A"
    assert ingest.google_export_url("https://docs.google.com/document/d/abc_1/edit") == \
        "https://docs.google.com/document/d/abc_1/export?format=txt"


def test_split_and_chunk():
    parts = split_text("đoạn văn. " * 600)
    assert all(len(p) <= 2000 for p in parts) and len(parts) > 1
    chunks = chunk_text("\n\n".join(f"Đoạn {i} " + "chữ " * 100 for i in range(20)))
    assert all(len(c) <= 1800 for c in chunks) and len(chunks) > 3


def test_deduper():
    d = botmod.Deduper()
    u = text_update("A", "hi", mid="m1")
    assert d.first_time(u) and not d.first_time(u)


def test_build_query_drops_question_words_and_adds_phrases():
    from store import build_query

    q = build_query("RASP là gì?")
    assert '"rasp"' in q and '"là"' not in q and '"gì"' not in q
    assert '"kênh truyền"' in build_query("bảo vệ kênh truyền thế nào")


def test_clean_mention():
    assert botmod.clean_mention("@/help") == "/help"
    assert botmod.clean_mention("@DocBot trang này nói gì?") == "trang này nói gì?"


def test_token_report(env, monkeypatch):
    import usage

    b, sent, calls = env
    monkeypatch.setattr(usage, "_store", b.store)
    monkeypatch.setattr(config, "GEMINI_RPD", 1000)
    usage.record_ai("gemini-test", 8000, 200)
    usage.record_ai("gemini-test", 7000, 100)
    usage.record_zalo(3)
    b.handle(text_update("A", "/usage"))
    text = sent[-1][1]
    assert "Hôm nay đã dùng 2/1.000 lượt (0%)" in text
    assert "Còn khoảng 998 câu hỏi" in text
    assert "Token đã dùng: 15.300, trung bình 7.650/câu" in text
    assert "Zalo tháng" in text and "3/3.000 tin (0%)" in text


def _quota_error(quota_id):
    from google.genai import errors

    return errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded",
                                              "details": [{"violations": [{"quotaId": quota_id}]}]}})


@pytest.mark.parametrize("quota_id, expected", [
    ("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "hết lượt hỏi miễn phí hôm nay"),
    ("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "đợi khoảng 1 phút"),
])
def test_gemini_quota_messages(monkeypatch, quota_id, expected):
    import llm_gemini
    from user_error import UserError

    tried = []

    def fake_generate(model, contents, config):
        tried.append(model)
        raise _quota_error(quota_id)

    monkeypatch.setattr(llm_gemini.client.models, "generate_content", fake_generate)
    with pytest.raises(UserError) as exc:
        llm_gemini.answer("hỏi", [("doc", "nội dung")], [])
    assert expected in str(exc.value)
    assert tried == config.GEMINI_MODELS  # every model was tried before giving up


def test_gemini_falls_back_when_first_model_quota_is_used(monkeypatch):
    import llm_gemini

    class Resp:
        text = "trả lời từ model dự phòng"
        usage_metadata = None
        candidates = []

    def fake_generate(model, contents, config):
        if model == config_models[0]:
            raise _quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
        return Resp()

    config_models = config.GEMINI_MODELS
    monkeypatch.setattr(llm_gemini.client.models, "generate_content", fake_generate)
    assert llm_gemini.answer("hỏi", [("doc", "nội dung")], []) == "trả lời từ model dự phòng"
