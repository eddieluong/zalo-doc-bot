"""SQLite storage: documents and their chunks (FTS5 full-text index), plus Q&A history.

Everything is scoped by chat_id, so each private chat or group has its own library.
"""
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS documents_chat ON documents(chat_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(
    text, chat_id UNINDEXED, doc_id UNINDEXED, seq UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS history_chat ON history(chat_id);
CREATE TABLE IF NOT EXISTS usage (
    ts REAL NOT NULL,
    kind TEXT NOT NULL,          -- 'ai' (one model call) or 'zalo' (one message sent)
    model TEXT NOT NULL DEFAULT '',
    in_tokens INTEGER NOT NULL DEFAULT 0,
    out_tokens INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS usage_ts ON usage(kind, ts);
"""


class Store:
    def __init__(self, path: Path = config.DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        try:
            yield db
            db.commit()
        finally:
            db.close()

    # ---- documents -------------------------------------------------------
    def add_document(self, chat_id: str, title: str, source: str, content: str) -> int:
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO documents (chat_id, title, source, content, created_at) VALUES (?,?,?,?,?)",
                (chat_id, title, source, content, time.time()),
            )
            doc_id = cur.lastrowid
            db.executemany(
                "INSERT INTO chunks (text, chat_id, doc_id, seq) VALUES (?,?,?,?)",
                [(c, chat_id, doc_id, i) for i, c in enumerate(chunk_text(content))],
            )
        return doc_id

    def list_documents(self, chat_id: str) -> list[sqlite3.Row]:
        with self._db() as db:
            return db.execute(
                "SELECT id, title, source, length(content) AS chars, created_at FROM documents "
                "WHERE chat_id=? ORDER BY id",
                (chat_id,),
            ).fetchall()

    def get_documents(self, chat_id: str) -> list[sqlite3.Row]:
        with self._db() as db:
            return db.execute(
                "SELECT id, title, content FROM documents WHERE chat_id=? ORDER BY id", (chat_id,)
            ).fetchall()

    def total_chars(self, chat_id: str) -> int:
        with self._db() as db:
            row = db.execute("SELECT COALESCE(SUM(length(content)),0) FROM documents WHERE chat_id=?", (chat_id,)).fetchone()
            return row[0]

    def delete_document(self, chat_id: str, doc_id: int) -> bool:
        with self._db() as db:
            cur = db.execute("DELETE FROM documents WHERE chat_id=? AND id=?", (chat_id, doc_id))
            db.execute("DELETE FROM chunks WHERE chat_id=? AND doc_id=?", (chat_id, doc_id))
            return cur.rowcount > 0

    def delete_all(self, chat_id: str) -> int:
        with self._db() as db:
            cur = db.execute("DELETE FROM documents WHERE chat_id=?", (chat_id,))
            db.execute("DELETE FROM chunks WHERE chat_id=?", (chat_id,))
            db.execute("DELETE FROM history WHERE chat_id=?", (chat_id,))
            return cur.rowcount

    def search(self, chat_id: str, query: str, k: int = config.TOP_K_CHUNKS) -> list[sqlite3.Row]:
        """Best-matching chunks (BM25), each with its document title."""
        fts_query = build_query(query)
        if not fts_query:
            return []
        with self._db() as db:
            return db.execute(
                "SELECT c.text, c.doc_id, c.seq, d.title FROM chunks c "
                "JOIN documents d ON d.id = c.doc_id "
                "WHERE chunks MATCH ? AND c.chat_id = ? ORDER BY bm25(chunks) LIMIT ?",
                (fts_query, chat_id, k),
            ).fetchall()

    # ---- usage counters (for /token) ----------------------------------------
    def add_usage(self, kind: str, model: str = "", in_tokens: int = 0, out_tokens: int = 0, count: int = 1) -> None:
        with self._db() as db:
            db.executemany(
                "INSERT INTO usage (ts, kind, model, in_tokens, out_tokens) VALUES (?,?,?,?,?)",
                [(time.time(), kind, model, in_tokens, out_tokens)] + [(time.time(), kind, model, 0, 0)] * (count - 1),
            )

    def usage_since(self, kind: str, since: float) -> tuple[int, int, int]:
        """(calls, input tokens, output tokens) since a unix timestamp."""
        with self._db() as db:
            row = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(in_tokens),0), COALESCE(SUM(out_tokens),0) FROM usage "
                "WHERE kind=? AND ts>=?", (kind, since)).fetchone()
        return tuple(row)

    # ---- conversation memory ---------------------------------------------
    def add_turn(self, chat_id: str, question: str, answer: str) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO history (chat_id, question, answer, created_at) VALUES (?,?,?,?)",
                (chat_id, question, answer, time.time()),
            )

    def recent_turns(self, chat_id: str, n: int = config.HISTORY_TURNS) -> list[sqlite3.Row]:
        with self._db() as db:
            rows = db.execute(
                "SELECT question, answer FROM history WHERE chat_id=? ORDER BY id DESC LIMIT ?", (chat_id, n)
            ).fetchall()
        return rows[::-1]

    def clear_history(self, chat_id: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM history WHERE chat_id=?", (chat_id,))


# Question words and fillers that match almost every chunk and drown out the real keywords.
STOPWORDS = set(
    "là gì có không bao nhiêu như thế nào được và của cho các những một với trong khi thì này đó ở tại về "
    "theo hay hoặc đã sẽ đang ai sao vì nên mấy cái việc người bạn mình tôi hỏi giúp ạ nhé vậy".split()
)


def build_query(query: str) -> str:
    """FTS5 query: adjacent-syllable phrases ("tiêu chí") rank above single syllables.

    Vietnamese words are often two syllables, so phrases match meaning better than lone syllables.
    """
    words = re.findall(r"\w+", query.lower())
    singles = [w for w in words if w not in STOPWORDS and len(w) > 1] or [w for w in words if len(w) > 1]
    phrases = [f"{a} {b}" for a, b in zip(words, words[1:])]
    terms = dict.fromkeys(phrases + singles)
    return " OR ".join(f'"{t}"' for t in terms)


def chunk_text(text: str, size: int = 1500, overlap: int = 200) -> list[str]:
    """Split into ~size-character chunks on paragraph boundaries, with some overlap."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        while len(p) > size:  # very long paragraph: hard split
            head, p = p[:size], p[size - overlap:]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if cur and len(cur) + len(p) + 2 > size:
            chunks.append(cur)
            cur = cur[-overlap:] + "\n\n" + p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    return chunks or [text]
