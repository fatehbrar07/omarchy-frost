"""Local zero-dependency semantic file search backed by SQLite TF-IDF + char n-grams."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3

from assistant.core import find_secret_warnings

TOKEN_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_./-]*")
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".ssh",
    ".gnupg",
    ".aws",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
    "target",
    "keyrings",
}
SENSITIVE_NAME_RE = re.compile(
    r"(?i)(?:^\.env(?:\..+)?$|\.pem$|\.key$|\.p12$|\.pfx$|\.kdbx$|^id_(?:rsa|dsa|ecdsa|ed25519)|"
    r"^\.?netrc$|^\.npmrc$|^\.pypirc$|^auth\.json$|^cookies?\.(?:json|txt|sqlite)|"
    r"credentials|secrets?\.|.*secret.*\.(?:json|toml|ya?ml|env|ini|txt)$|"
    r".*token.*\.(?:json|toml|ya?ml|env|ini|txt)$|\.sqlite(?:-wal|-shm)?$|\.db$)"
)
TEXT_EXTENSIONS = {
    ".md", ".txt", ".rst", ".py", ".sh", ".lua", ".conf", ".cfg", ".ini", ".toml",
    ".json", ".yaml", ".yml", ".qml", ".js", ".ts", ".tsx", ".jsx", ".html", ".css",
    ".rs", ".go", ".c", ".h", ".cpp", ".hpp", ".java", ".kt", ".sql", ".xml", ".svg",
}
DEFAULT_MAX_BYTES = 512 * 1024
CHUNK_CHARS = 900
CHUNK_OVERLAP = 150
SUFFIXES = ("ization", "ation", "ition", "ment", "ness", "able", "ible", "ing", "ers", "ion", "ies", "ed", "es", "ly", "s")


@dataclass
class SearchHit:
    """Ranked semantic search match from the local SQLite index."""

    score: float
    path: str
    start_line: int
    end_line: int
    snippet: str
    secret_warnings: list[str]


def default_index_path() -> Path:
    cache_home = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return cache_home / "omarchy-frost" / "semantic.sqlite"


def _stem(word: str) -> str:
    if len(word) <= 3:
        return word
    for suffix in SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "ies":
                return word[:-3] + "y"
            return word[: -len(suffix)]
    return word


def embed_terms(text: str) -> dict[str, float]:
    """Compute weighted token + stemmed + char-trigram sparse term weights."""
    weights: Counter[str] = Counter()
    lower = text.lower()
    raw_tokens = TOKEN_RE.findall(lower)
    for tok in raw_tokens:
        parts = [p for p in re.split(r"[_./-]+", tok) if len(p) >= 2]
        if len(tok) >= 2:
            weights[f"w:{tok}"] += 1.0
        for part in parts:
            weights[f"w:{part}"] += 0.8
            stemmed = _stem(part)
            if stemmed != part:
                weights[f"s:{stemmed}"] += 0.7
            # Character 3-grams give fuzzy/morphological recall without neural weights.
            if len(part) >= 4:
                for i in range(len(part) - 2):
                    weights[f"g:{part[i : i + 3]}"] += 0.18
    return {k: 1.0 + math.log(v) for k, v in weights.items()}


def _is_sensitive_name(name: str) -> bool:
    return bool(SENSITIVE_NAME_RE.search(name))


def _looks_binary(sample: bytes) -> bool:
    return b"\x00" in sample


def _is_indexable(path: Path, max_bytes: int) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    if _is_sensitive_name(path.name):
        return False
    if path.suffix.lower() not in TEXT_EXTENSIONS and path.name.lower() not in {"readme", "license", "makefile", "frost", "liquid", "install"}:
        return False
    try:
        st = path.stat()
    except OSError:
        return False
    if st.st_size == 0 or st.st_size > max_bytes:
        return False
    try:
        with path.open("rb") as fh:
            if _looks_binary(fh.read(4096)):
                return False
    except OSError:
        return False
    return True


def chunk_text(text: str) -> list[tuple[int, int, str]]:
    """Split text into overlapping line-bounded chunks."""
    lines = text.splitlines()
    if not lines:
        return []
    chunks: list[tuple[int, int, str]] = []
    start = 0
    total = len(lines)
    while start < total:
        end = start
        size = 0
        while end < total and (size == 0 or size + len(lines[end]) + 1 <= CHUNK_CHARS):
            size += len(lines[end]) + 1
            end += 1
        chunk = "\n".join(lines[start:end]).strip()
        if chunk:
            chunks.append((start + 1, end, chunk))
        if end >= total:
            break
        # Step back a few lines to preserve cross-line context.
        overlap_lines = 0
        back = 0
        while end - 1 - overlap_lines > start and back < CHUNK_OVERLAP:
            back += len(lines[end - 1 - overlap_lines]) + 1
            overlap_lines += 1
        start = max(start + 1, end - overlap_lines)
    return chunks


class SemanticIndex:
    """Explicit-root local SQLite semantic search index."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = Path(db_path) if db_path else default_index_path()

    def _connect(self, create: bool = False) -> sqlite3.Connection:
        if create:
            self.db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if create:
            self._ensure_schema(conn)
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass
        return conn

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY,
                root TEXT NOT NULL,
                mtime_ns INTEGER NOT NULL,
                size INTEGER NOT NULL,
                sha256 TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
                start_line INTEGER NOT NULL,
                end_line INTEGER NOT NULL,
                snippet TEXT NOT NULL,
                tf_json TEXT NOT NULL,
                norm REAL NOT NULL DEFAULT 1.0
            );
            CREATE TABLE IF NOT EXISTS idf (
                term TEXT PRIMARY KEY,
                value REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

    def _iter_root_files(self, root: Path, max_bytes: int, include_hidden: bool) -> tuple[list[Path], int]:
        files: list[Path] = []
        skipped = 0
        if root.is_symlink():
            return files, 1
        resolved_root = root.resolve()
        if root.is_file():
            if _is_indexable(root, max_bytes):
                return [resolved_root], 0
            return [], 1
        for dirpath, dirnames, filenames in os.walk(resolved_root, followlinks=False):
            current = Path(dirpath)
            pruned: list[str] = []
            for d in sorted(dirnames):
                candidate = current / d
                if candidate.is_symlink() or d in SKIP_DIRS or (not include_hidden and d.startswith(".")):
                    skipped += 1
                    continue
                pruned.append(d)
            dirnames[:] = pruned
            for name in sorted(filenames):
                candidate = current / name
                if not include_hidden and name.startswith("."):
                    skipped += 1
                    continue
                if not _is_indexable(candidate, max_bytes):
                    skipped += 1
                    continue
                resolved = candidate.resolve()
                try:
                    resolved.relative_to(resolved_root)
                except ValueError:
                    skipped += 1
                    continue
                files.append(resolved)
        return files, skipped

    def index_paths(
        self,
        roots: list[Path],
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        include_hidden: bool = False,
    ) -> dict[str, int]:
        """Index one or more explicitly provided directories or files."""
        conn = self._connect(create=True)
        indexed = 0
        unchanged = 0
        removed = 0
        skipped = 0
        try:
            with conn:
                for raw_root in roots:
                    root = Path(raw_root).expanduser()
                    if not root.exists():
                        raise FileNotFoundError(f"Path does not exist: {raw_root}")
                    root_key = str(root.resolve())
                    candidates, root_skipped = self._iter_root_files(root, max_bytes, include_hidden)
                    skipped += root_skipped
                    seen: set[str] = set()
                    existing = {
                        row["path"]: (row["mtime_ns"], row["size"], row["sha256"])
                        for row in conn.execute("SELECT path, mtime_ns, size, sha256 FROM files WHERE root = ?", (root_key,))
                    }
                    for path in candidates:
                        path_str = str(path)
                        seen.add(path_str)
                        st = path.stat()
                        prev = existing.get(path_str)
                        if prev and prev[0] == st.st_mtime_ns and prev[1] == st.st_size:
                            unchanged += 1
                            continue
                        raw = path.read_bytes()
                        digest = hashlib.sha256(raw).hexdigest()
                        if prev and prev[2] == digest:
                            conn.execute(
                                "UPDATE files SET mtime_ns = ?, size = ? WHERE path = ?",
                                (st.st_mtime_ns, st.st_size, path_str),
                            )
                            unchanged += 1
                            continue
                        text = raw.decode("utf-8", errors="replace")
                        conn.execute("DELETE FROM files WHERE path = ?", (path_str,))
                        conn.execute(
                            "INSERT INTO files(path, root, mtime_ns, size, sha256) VALUES (?, ?, ?, ?, ?)",
                            (path_str, root_key, st.st_mtime_ns, st.st_size, digest),
                        )
                        header_hint = f"{path.name} {path.parent.name}\n"
                        for start_line, end_line, snippet in chunk_text(text):
                            tf = embed_terms(header_hint + snippet)
                            if not tf:
                                continue
                            conn.execute(
                                "INSERT INTO chunks(path, start_line, end_line, snippet, tf_json, norm) VALUES (?, ?, ?, ?, ?, ?)",
                                (path_str, start_line, end_line, snippet, json.dumps(tf, separators=(",", ":")), 1.0),
                            )
                        indexed += 1
                    for stale in set(existing) - seen:
                        conn.execute("DELETE FROM files WHERE path = ?", (stale,))
                        removed += 1
                self._rebuild_idf_and_norms(conn)
        finally:
            conn.close()
        return {"indexed": indexed, "unchanged": unchanged, "removed": removed, "skipped": skipped}

    def _rebuild_idf_and_norms(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute("SELECT id, tf_json FROM chunks").fetchall()
        total_docs = len(rows)
        df: Counter[str] = Counter()
        parsed: list[tuple[int, dict[str, float]]] = []
        for row in rows:
            tf = json.loads(row["tf_json"])
            parsed.append((row["id"], tf))
            for term in tf:
                df[term] += 1
        idf = {term: math.log((total_docs + 1.0) / (count + 1.0)) + 1.0 for term, count in df.items()}
        conn.execute("DELETE FROM idf")
        conn.executemany("INSERT INTO idf(term, value) VALUES (?, ?)", idf.items())
        norm_updates = []
        for chunk_id, tf in parsed:
            sq = sum((w * idf[t]) ** 2 for t, w in tf.items() if t in idf)
            norm_updates.append((math.sqrt(sq) if sq > 0 else 1.0, chunk_id))
        conn.executemany("UPDATE chunks SET norm = ? WHERE id = ?", norm_updates)

    def search(self, query: str, *, limit: int = 8) -> list[SearchHit]:
        """Search the existing local SQLite index without scanning the filesystem."""
        q_tf = embed_terms(query)
        if not q_tf or not self.db_path.is_file():
            return []
        conn = self._connect(create=False)
        try:
            idf_rows = conn.execute("SELECT term, value FROM idf").fetchall()
            idf = {row["term"]: row["value"] for row in idf_rows}
            q_vec = {t: w * idf.get(t, 1.0) for t, w in q_tf.items()}
            q_norm = math.sqrt(sum(v * v for v in q_vec.values()))
            if q_norm == 0:
                return []
            best_by_chunk: list[SearchHit] = []
            for row in conn.execute("SELECT path, start_line, end_line, snippet, tf_json, norm FROM chunks"):
                tf = json.loads(row["tf_json"])
                dot = 0.0
                for term, q_weight in q_vec.items():
                    if term in tf:
                        dot += q_weight * (tf[term] * idf.get(term, 1.0))
                if dot <= 0:
                    continue
                score = dot / (q_norm * (row["norm"] or 1.0))
                if score < 0.02:
                    continue
                best_by_chunk.append(
                    SearchHit(
                        score=round(score, 4),
                        path=row["path"],
                        start_line=row["start_line"],
                        end_line=row["end_line"],
                        snippet=row["snippet"],
                        secret_warnings=find_secret_warnings(row["snippet"]),
                    )
                )
            best_by_chunk.sort(key=lambda h: (-h.score, h.path, h.start_line))
            return best_by_chunk[: max(1, limit)]
        finally:
            conn.close()

    def status(self) -> dict[str, object]:
        """Report index location, file count, chunk count, and indexed roots."""
        if not self.db_path.is_file():
            return {"exists": False, "db_path": str(self.db_path), "files": 0, "chunks": 0, "roots": []}
        conn = self._connect(create=False)
        try:
            files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            roots = [r[0] for r in conn.execute("SELECT DISTINCT root FROM files ORDER BY root").fetchall()]
            return {"exists": True, "db_path": str(self.db_path), "files": files, "chunks": chunks, "roots": roots}
        finally:
            conn.close()

    def clear(self) -> bool:
        """Delete the local semantic index file."""
        if self.db_path.is_file() and not self.db_path.is_symlink():
            self.db_path.unlink()
            return True
        return False
