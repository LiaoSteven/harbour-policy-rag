from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from .parsing import parse
from .search import Chunk, tokens, vector


SEEDS = {
    "travel-policy.md": "staff",
    "data-handling.md": "staff",
    "vendor-rules.md": "staff",
    "payments-review.md": "restricted",
}


class Index:
    def __init__(self, data_dir, ocr=False, ocr_language="eng"):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "index.sqlite3"
        self.ocr = ocr
        self.ocr_language = ocr_language
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, access TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
                    section TEXT, location TEXT, text TEXT, terms TEXT, embedding TEXT
                );
                CREATE INDEX IF NOT EXISTS chunks_document ON chunks(document_id);
            """)
        for name, access in SEEDS.items():
            data = (Path(__file__).parent / "samples" / name).read_bytes()
            self.ingest(name, access, data)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def ingest(self, name, access, data):
        # Scope and filename are part of the identity so duplicate detection reveals no other scope.
        doc_id = hashlib.sha256(f"{access}:{name}\n".encode() + data).hexdigest()
        with closing(self.connect()) as db, db:
            found = db.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if found:
                count = db.execute("SELECT COUNT(*) FROM chunks WHERE document_id = ?", (doc_id,)).fetchone()[0]
                return {"id": doc_id, "name": name, "chunks": count, "created": False}
        passages = parse(data, Path(name).suffix.lower(), self.ocr, self.ocr_language)
        rows = []
        for index, part in enumerate(passages, 1):
            searchable = f"{part.section} {part.text}"
            rows.append((
                f"{doc_id}:{index}", doc_id, part.section, part.location, part.text,
                json.dumps(Counter(tokens(searchable))), json.dumps(vector(searchable)),
            ))
        with closing(self.connect()) as db, db:
            cursor = db.execute("INSERT OR IGNORE INTO documents VALUES (?, ?, ?)", (doc_id, name, access))
            created = cursor.rowcount == 1
            if created:
                db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return {"id": doc_id, "name": name, "chunks": len(rows), "created": created}

    def documents(self, role):
        with closing(self.connect()) as db:
            rows = db.execute("""
                SELECT d.id, d.name, d.access, COUNT(c.id) AS chunks FROM documents d
                JOIN chunks c ON c.document_id = d.id
                WHERE d.access = 'staff' OR ? = 'analyst'
                GROUP BY d.id ORDER BY d.name, d.id
            """, (role,))
            return [dict(row) for row in rows]

    def chunks(self, role, chunk_id=None):
        query = """
            SELECT c.*, d.name AS document FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE (d.access = 'staff' OR ? = 'analyst')
        """
        args = (role,)
        if chunk_id is not None:
            query += " AND c.id = ?"
            args += (chunk_id,)
        with closing(self.connect()) as db:
            return [
                Chunk(row["id"], row["document"], row["section"], row["location"], row["text"],
                      json.loads(row["terms"]), json.loads(row["embedding"]))
                for row in db.execute(query, args)
            ]
