"""Turn files, images and links into plain text."""
import io
import re
from pathlib import PurePosixPath
from urllib.parse import unquote, urlparse

import httpx

import config
import net
import llm
from user_error import UserError

UA = {"User-Agent": "Mozilla/5.0 (zalo-doc-bot)"}
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".log", ".html", ".htm", ".xml"}


class IngestError(UserError):
    """Message is shown to the user as-is."""


def download(url: str) -> tuple[bytes, str]:
    limit = config.MAX_FILE_MB * 1024 * 1024
    with net.client(timeout=60) as http, http.stream("GET", url, headers=UA) as r:
        r.raise_for_status()
        buf = bytearray()
        for chunk in r.iter_bytes():
            buf += chunk
            if len(buf) > limit:
                raise IngestError(f"File lớn hơn {config.MAX_FILE_MB}MB, mình chưa nhận được.")
        return bytes(buf), r.headers.get("content-type", "").split(";")[0].strip().lower()


def name_from_url(url: str) -> str:
    return unquote(PurePosixPath(urlparse(url).path).name) or urlparse(url).netloc


def extract(data: bytes, filename: str, content_type: str = "") -> str:
    """Extract text from file bytes; dispatch on extension, then content type, then magic bytes."""
    ext = PurePosixPath(filename.lower()).suffix
    if ext == ".pdf" or content_type == "application/pdf" or data[:5] == b"%PDF-":
        return extract_pdf(data)
    if ext == ".docx" or "wordprocessingml" in content_type:
        return extract_docx(data)
    if ext in {".xlsx", ".xlsm"} or "spreadsheetml" in content_type:
        return extract_xlsx(data)
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"} or content_type.startswith("image/"):
        return llm.transcribe_image(data, image_media_type(data, content_type))
    if ext in {".html", ".htm"} or content_type == "text/html":
        return html_to_text(data.decode("utf-8", errors="replace"))
    if ext in TEXT_EXT or content_type.startswith("text/") or content_type in {"application/json", ""}:
        text = data.decode("utf-8", errors="replace")
        if text.count("�") < len(text) // 50:
            return text
    if ext == ".doc":
        raise IngestError("File .doc (Word cũ) chưa hỗ trợ. Bạn lưu lại thành .docx hoặc PDF rồi gửi nhé.")
    raise IngestError(f"Mình chưa đọc được loại file này ({ext or content_type or 'không rõ'}). "
                      "Hỗ trợ: PDF, DOCX, XLSX, TXT/MD/CSV, ảnh, link web.")


def extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(p.extract_text() or "").strip() for p in reader.pages]
    text = "\n\n".join(f"[Trang {i}]\n{t}" for i, t in enumerate(pages, 1) if t)
    # Scanned PDF (little or no text layer): let Claude read the page images.
    if len(text) < 100 * max(1, len(pages)) // 2:
        if len(pages) > 100:
            raise IngestError("PDF dạng ảnh scan dài hơn 100 trang, bạn tách nhỏ rồi gửi nhé.")
        return llm.transcribe_pdf(data)
    return text


def extract_docx(data: bytes) -> str:
    import docx

    d = docx.Document(io.BytesIO(data))
    lines = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            lines.append(" | ".join(cells))
    return "\n".join(lines)


def extract_xlsx(data: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        out.append(f"[Sheet {ws.title}]")
        for row in ws.iter_rows(values_only=True):
            if any(v is not None for v in row):
                out.append(" | ".join("" if v is None else str(v) for v in row))
    return "\n".join(out)


def html_to_text(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    text = main.get_text("\n")
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def html_title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip()[:120] if m else ""


def image_media_type(data: bytes, content_type: str = "") -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:4] == b"GIF8":
        return "image/gif"
    return content_type if content_type in {"image/png", "image/jpeg", "image/webp", "image/gif"} else "image/jpeg"


def from_url(url: str) -> tuple[str, str]:
    """Fetch a link (web page, PDF, DOCX...) and return (title, text)."""
    url = google_export_url(url)
    try:
        data, ctype = download(url)
    except httpx.HTTPError as e:
        raise IngestError(f"Không tải được link ({e.__class__.__name__}).")
    if ctype == "text/html" or (not ctype and data.lstrip()[:1] == b"<"):
        html = data.decode("utf-8", errors="replace")
        return html_title(html) or name_from_url(url), html_to_text(html)
    return name_from_url(url), extract(data, name_from_url(url), ctype)


def google_export_url(url: str) -> str:
    """Public Google Docs/Sheets links → plain export, so we get the text instead of the editor page."""
    m = re.match(r"https://docs\.google\.com/(document|spreadsheets)/d/([\w-]+)", url)
    if not m:
        return url
    kind, doc_id = m.groups()
    fmt = "txt" if kind == "document" else "csv"
    return f"https://docs.google.com/{kind}/d/{doc_id}/export?format={fmt}"
