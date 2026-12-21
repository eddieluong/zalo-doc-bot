"""Anthropic Claude backend (paid API key from console.anthropic.com)."""
import base64
import logging

import anthropic

import config
import usage as usage_counter
from prompts import OCR_SYSTEM, REFUSED, SYSTEM, TRANSCRIBE, format_documents

log = logging.getLogger(__name__)
client = anthropic.Anthropic()


def _request(system, messages, max_tokens=8000):
    response = client.beta.messages.create(
        model=config.CLAUDE_MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
        output_config={"effort": config.CLAUDE_EFFORT},
        cache_control={"type": "ephemeral"},
        # On a safety decline, the API retries on a suitable fallback model inside the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        return REFUSED
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    u = response.usage
    usage_counter.record_ai(config.CLAUDE_MODEL, u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0), u.output_tokens)
    log.info("claude in=%s cache_read=%s cache_write=%s out=%s",
             u.input_tokens, u.cache_read_input_tokens, u.cache_creation_input_tokens, u.output_tokens)
    return text


def answer(question: str, docs, history, library_note: str = "") -> str:
    """docs: (title, text) pairs; history: rows with .question/.answer (oldest first)."""
    system = [
        {"type": "text", "text": SYSTEM},
        # Documents sit in a stable block so repeated questions read them from the prompt cache.
        {"type": "text", "text": format_documents(docs) + library_note, "cache_control": {"type": "ephemeral"}},
    ]
    messages = []
    for turn in history:
        messages.append({"role": "user", "content": turn["question"]})
        messages.append({"role": "assistant", "content": turn["answer"]})
    messages.append({"role": "user", "content": question})
    return _request(system, messages)


def transcribe_image(data: bytes, media_type: str) -> str:
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                     "data": base64.standard_b64encode(data).decode()}},
        {"type": "text", "text": TRANSCRIBE.format(what="ảnh")},
    ]
    return _request(OCR_SYSTEM, [{"role": "user", "content": content}], max_tokens=16000)


def transcribe_pdf(data: bytes) -> str:
    """For scanned PDFs with no text layer."""
    content = [
        {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                        "data": base64.standard_b64encode(data).decode()}},
        {"type": "text", "text": TRANSCRIBE.format(what="tài liệu PDF")},
    ]
    with client.beta.messages.stream(
        model=config.CLAUDE_MODEL,
        max_tokens=64000,
        system=OCR_SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        response = stream.get_final_message()
    return "".join(b.text for b in response.content if b.type == "text").strip()
