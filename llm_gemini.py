"""Google Gemini backend (free tier available: https://aistudio.google.com/apikey)."""
import logging
import os

from google import genai
from google.genai import errors, types

import config
from user_error import UserError
from prompts import OCR_SYSTEM, SYSTEM, TRANSCRIBE, format_documents

log = logging.getLogger(__name__)
if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
    raise SystemExit("Thiếu GEMINI_API_KEY trong .env (lấy miễn phí tại https://aistudio.google.com/apikey)")
# Reads GEMINI_API_KEY (or GOOGLE_API_KEY). Timeout in ms, so a network problem fails instead of hanging.
client = genai.Client(http_options=types.HttpOptions(timeout=180_000))


class QuotaError(UserError):
    """Free-tier limit hit; the message is shown to the user."""


def _generate(system: str, contents, max_tokens: int = 8000) -> str:
    try:
        response = client.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens),
        )
    except errors.ClientError as e:
        if e.code == 429:
            raise QuotaError("Bot đang hết lượt miễn phí của Gemini (giới hạn theo phút/ngày). "
                             "Bạn đợi khoảng 1 phút rồi hỏi lại nhé.") from e
        raise
    usage = response.usage_metadata
    if usage:
        log.info("gemini in=%s cached=%s out=%s", usage.prompt_token_count,
                 usage.cached_content_token_count, usage.candidates_token_count)
    text = (response.text or "").strip()
    if not text:
        log.warning("empty Gemini response: %s", response.candidates[0].finish_reason if response.candidates else None)
    return text


def answer(question: str, docs, history, library_note: str = "") -> str:
    # Documents go first and stay identical between questions, so Gemini's implicit cache can reuse them.
    contents = [types.Content(role="user", parts=[types.Part(text=format_documents(docs) + library_note)]),
                types.Content(role="model", parts=[types.Part(text="Đã đọc tài liệu.")])]
    for turn in history:
        contents.append(types.Content(role="user", parts=[types.Part(text=turn["question"])]))
        contents.append(types.Content(role="model", parts=[types.Part(text=turn["answer"])]))
    contents.append(types.Content(role="user", parts=[types.Part(text=question)]))
    return _generate(SYSTEM, contents) or "Xin lỗi, mình chưa trả lời được câu này, bạn hỏi lại theo cách khác nhé."


def transcribe_image(data: bytes, media_type: str) -> str:
    parts = [types.Part.from_bytes(data=data, mime_type=media_type), TRANSCRIBE.format(what="ảnh")]
    return _generate(OCR_SYSTEM, parts, max_tokens=16000)


def transcribe_pdf(data: bytes) -> str:
    parts = [types.Part.from_bytes(data=data, mime_type="application/pdf"), TRANSCRIBE.format(what="tài liệu PDF")]
    return _generate(OCR_SYSTEM, parts, max_tokens=60000)
