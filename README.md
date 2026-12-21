# Zalo Doc Bot

Chatbot Zalo: gửi tài liệu vào (file, ảnh, link, đoạn văn), rồi hỏi đáp nội dung. Bot nhớ toàn bộ tài liệu đã nạp
(lưu SQLite), mỗi cuộc trò chuyện riêng / mỗi nhóm có thư viện riêng. Dùng Zalo Bot Platform + Google Gemini (gói miễn phí); có thể đổi sang Claude API (trả phí).

## Bot làm được gì

| Gửi vào Zalo | Bot làm gì |
|---|---|
| File PDF, DOCX, XLSX, TXT/MD/CSV | Lấy chữ, lưu thành tài liệu. PDF scan (không có lớp chữ) thì AI đọc ảnh trang |
| Ảnh chụp trang tài liệu | AI đọc chữ trong ảnh, lưu lại. Caption kết thúc bằng `?` thì trả lời luôn |
| Link web / link PDF / Google Docs công khai | Tải về, lấy nội dung chính |
| Đoạn văn dài (≥ 1000 ký tự) hoặc `/them <nội dung>` | Lưu thành tài liệu |
| Câu hỏi bình thường | Trả lời dựa trên tài liệu, có ghi nguồn, nhớ 6 lượt hỏi đáp gần nhất để hỏi tiếp |

Lệnh: `/ds` (danh sách), `/xoa <số>`, `/xoahet ok`, `/quen` (quên lịch sử hỏi đáp), `/token` (lượt/token AI đã dùng
và ước tính còn lại theo hạn mức điền trong `.env`; Google không có API trả về số còn lại), `/help`.

Cách trả lời: khi tổng tài liệu của cuộc chat ≤ 200.000 ký tự, bot gửi **toàn bộ** tài liệu cho AI (chính xác nhất). Lớn hơn thì tìm các đoạn liên quan nhất (SQLite FTS5, gõ không dấu
vẫn tìm được) rồi mới hỏi AI.

## Cài đặt

1. **Tạo bot Zalo**: mở Zalo, tìm OA **Zalo Bot Manager** → chọn **Tạo bot** trong menu chat (mở mini app Zalo Bot
   Creator) → đặt tên bắt đầu bằng "Bot" (vd. `Bot Tài Liệu`) → **Tạo Bot**. Zalo nhắn **Bot Token** về tài khoản của bạn.
   Tài liệu: https://bot.zaloplatforms.com/docs/create-bot/
2. **Lấy Gemini API key miễn phí** tại https://aistudio.google.com/apikey (đăng nhập Google → Create API key)
3. Cài và cấu hình:

```bash
cd ~/Documents/Code/zalo-doc-bot
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env   # rồi điền ZALO_BOT_TOKEN và GEMINI_API_KEY
```

4. **Thử trên máy trước, chưa cần Zalo** (chỉ cần GEMINI_API_KEY):

```bash
.venv/bin/python bot.py cli
```

Gõ `file ~/Downloads/abc.pdf` để nạp file, rồi hỏi.

5. **Chạy với Zalo (polling, không cần server public)**:

```bash
.venv/bin/python bot.py poll
```

Mở Zalo, nhắn cho bot. Để bot chạy liên tục, chạy trong `tmux`/`screen` hoặc systemd.

## Chạy production (webhook)

Zalo khuyên dùng webhook cho production (polling có thể sót sự kiện). Cần URL HTTPS public, ví dụ qua Cloudflare Tunnel
hoặc VPS có domain:

```bash
# .env: WEBHOOK_SECRET=<chuỗi 8-256 ký tự>, WEBHOOK_PORT=8080
.venv/bin/python bot.py webhook
cloudflared tunnel --url http://localhost:8080      # lấy URL https://xxx.trycloudflare.com
curl -X POST "https://bot-api.zaloplatforms.com/bot$ZALO_BOT_TOKEN/setWebhook" \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://xxx.trycloudflare.com/","secret_token":"<WEBHOOK_SECRET>"}'
```

Muốn quay lại polling thì cứ chạy `bot.py poll` (tự gọi `deleteWebhook`).

## Nhóm Zalo

Zalo đang thử nghiệm (beta) bot trong nhóm: chủ nhóm mở link mời bot trong Bot Creator. Trong nhóm bot chỉ nhận tin
**@nhắc tên bot** hoặc **trả lời tin của bot**. File gửi thẳng vào nhóm mà không nhắc bot thì bot không nhận được,
nên trong nhóm hãy nạp tài liệu bằng link hoặc `@bot /them ...`. Cả nhóm dùng chung một thư viện.

## Chi phí

- Zalo: mỗi tin bot gửi tính vào hạn mức tin nhắn/tháng của gói bot (vượt thì lỗi 429).
- Gemini (mặc định `gemini-3.5-flash-lite`, tự chuyển sang `gemini-3.5-flash` khi quá tải; đổi trong `GEMINI_MODELS`): gói miễn phí giới hạn số lượt theo phút và theo ngày (xem trong AI Studio).
  Hết lượt thì bot báo người dùng đợi rồi hỏi lại. Với gói miễn phí, Google có thể dùng nội dung gửi lên để cải thiện
  sản phẩm, nên **đừng nạp tài liệu nhạy cảm** (hợp đồng, CCCD, dữ liệu khách hàng).
- Claude (tùy chọn, trả phí): `LLM_PROVIDER=claude` + `ANTHROPIC_API_KEY` trong `.env`. Mặc định `claude-opus-5-5`
  ($4 / $20 mỗi 1M token vào/ra), có thể đổi `CLAUDE_MODEL=claude-sonnet-5-5` hoặc `claude-haiku-5-5` cho rẻ hơn.

## Cấu trúc

- `bot.py` – xử lý tin nhắn, lệnh, 3 chế độ chạy (poll / webhook / cli)
- `ingest.py` – đọc PDF/DOCX/XLSX/ảnh/link thành chữ
- `store.py` – SQLite: tài liệu, chỉ mục FTS5, lịch sử hỏi đáp (`data/bot.db`)
- `llm.py` – chọn AI theo `LLM_PROVIDER`; `llm_gemini.py` / `llm_claude.py` – trả lời, đọc ảnh/PDF scan; `prompts.py` – prompt dùng chung
- `zalo.py` – client Zalo Bot API
- `tests/` – test offline: `.venv/bin/python -m pytest -q tests`

## Hướng nâng cấp

- Thư viện rất lớn: thay FTS5 bằng embedding (vector search) để tìm theo nghĩa thay vì theo từ.
- Tin nhắn thoại: chuyển giọng nói thành chữ rồi hỏi.
- Chia sẻ thư viện giữa nhiều cuộc chat (thư viện chung cho nội bộ công ty).
