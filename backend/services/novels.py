"""小说模块：存储、解析、搜索与编辑的服务层实现。"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Iterable

from core.config import NOVEL_IMPORT_ENABLED, NOVEL_MAX_MB, NOVEL_STORAGE_DIR
from core.db import db_session, get_connection
from schemas import (
    ChapterContent,
    ChapterOut,
    NovelDetail,
    NovelOut,
    NovelUpdate,
    SearchHit,
    SearchMatch,
    utcnow_iso,
)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
_DEFAULT_CHAPTER_PATTERN = (
    r"^\s*("
    r"序章|楔子|引子|前言|后记"
    r"|第\s*[\d零一二三四五六七八九十百千万两]+\s*[章卷节回部篇集]"
    r"|Chapter\s*\d+"
    r")[^\n]*$"
)

_FALLBACK_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk", "big5", "latin-1")

_SEARCH_SNIPPET_RADIUS = 30
_SEARCH_MAX_HITS_PER_CHAPTER = 5

_NOVEL_COLUMNS = (
    "id",
    "title",
    "author",
    "source_filename",
    "storage_path",
    "encoding",
    "size_bytes",
    "total_chars",
    "chapter_count",
    "parse_status",
    "parse_error",
    "remark",
    "content_version",
    "created_at",
    "updated_at",
)
_NOVEL_COLUMNS_SQL = ", ".join(_NOVEL_COLUMNS)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class NovelNotFound(LookupError):
    """请求的小说不存在。"""


class ChapterNotFound(LookupError):
    """请求的章节不存在。"""


class NovelConflict(ValueError):
    """书名重复或其它唯一性冲突。"""


class NovelImportDisabled(PermissionError):
    """本地路径导入已被禁用。"""


class NovelInvalidFile(ValueError):
    """文件不存在 / 类型不允许 / 编码无法识别。"""


class NovelTooLarge(ValueError):
    """文件超过大小限制。"""


# ---------------------------------------------------------------------------
# 行级 helper
# ---------------------------------------------------------------------------
def _row_to_novel(row: sqlite3.Row) -> NovelOut:
    return NovelOut(
        id=row["id"],
        title=row["title"],
        author=row["author"] or "",
        source_filename=row["source_filename"] or "",
        encoding=row["encoding"] or "utf-8",
        size_bytes=row["size_bytes"] or 0,
        total_chars=row["total_chars"] or 0,
        chapter_count=row["chapter_count"] or 0,
        parse_status=row["parse_status"],
        parse_error=row["parse_error"] or "",
        remark=row["remark"] or "",
        content_version=row["content_version"] or 1,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_chapter(row: sqlite3.Row) -> ChapterOut:
    return ChapterOut(
        id=row["id"],
        novel_id=row["novel_id"],
        order_index=row["order_index"],
        title=row["title"],
        char_count=row["char_count"] or 0,
    )


def _storage_path(novel_id: int) -> Path:
    return Path(NOVEL_STORAGE_DIR) / f"{novel_id}.txt"


# ---------------------------------------------------------------------------
# 文件相关
# ---------------------------------------------------------------------------
def _decode_bytes(raw: bytes) -> tuple[str, str]:
    """尝试多种编码解析，返回 (text, encoding)。"""
    last_error: Exception | None = None
    for enc in _FALLBACK_ENCODINGS:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
    raise NovelInvalidFile(f"无法识别文件编码：{last_error}")


def _normalize_text(text: str) -> str:
    # 统一换行
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # 去除 BOM
    if text.startswith("\ufeff"):
        text = text[1:]
    return text


def _ensure_size(num_bytes: int) -> None:
    limit = NOVEL_MAX_MB * 1024 * 1024
    if num_bytes > limit:
        raise NovelTooLarge(f"文件大小超过 {NOVEL_MAX_MB} MB 限制")


def _write_text(path: Path, text: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    path.write_bytes(data)
    return len(data)


def _read_text(novel: NovelOut) -> str:
    path = _storage_path(novel.id)
    if not path.exists():
        raise NovelInvalidFile(f"小说源文件丢失：{path}")
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 章节解析
# ---------------------------------------------------------------------------
def _compile_pattern(pattern: str | None) -> re.Pattern[str]:
    raw = pattern.strip() if pattern else _DEFAULT_CHAPTER_PATTERN
    try:
        return re.compile(raw, re.MULTILINE)
    except re.error as exc:
        raise NovelInvalidFile(f"章节匹配正则无效：{exc}") from exc


def _parse_chapters(text: str, pattern: re.Pattern[str]) -> list[dict]:
    """根据正则切分文本，返回章节元信息列表。"""
    matches = list(pattern.finditer(text))
    chapters: list[dict] = []

    if not matches:
        chapters.append(
            {
                "order_index": 0,
                "title": "正文",
                "anchor": "",
                "start_offset": 0,
                "end_offset": len(text),
                "char_count": len(text),
            }
        )
        return chapters

    # 第一个匹配之前的内容若不为空，归到「前言」
    first = matches[0]
    if first.start() > 0 and text[: first.start()].strip():
        chapters.append(
            {
                "order_index": 0,
                "title": "前言",
                "anchor": "",
                "start_offset": 0,
                "end_offset": first.start(),
                "char_count": first.start(),
            }
        )

    for idx, match in enumerate(matches):
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        anchor = match.group(0).strip()
        title = anchor or f"第 {idx + 1} 章"
        chapters.append(
            {
                "order_index": len(chapters),
                "title": title[:255],
                "anchor": anchor[:255],
                "start_offset": match.start(),
                "end_offset": end,
                "char_count": end - match.start(),
            }
        )

    return chapters


def _replace_chapters(
    conn: sqlite3.Connection, novel_id: int, chapters: list[dict]
) -> None:
    conn.execute("DELETE FROM novel_chapters WHERE novel_id = ?", (novel_id,))
    if not chapters:
        return
    conn.executemany(
        """
        INSERT INTO novel_chapters (
            novel_id, order_index, title, anchor,
            start_offset, end_offset, char_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                novel_id,
                ch["order_index"],
                ch["title"],
                ch["anchor"],
                ch["start_offset"],
                ch["end_offset"],
                ch["char_count"],
            )
            for ch in chapters
        ],
    )


def _set_parse_status(
    novel_id: int,
    status: str,
    *,
    error: str = "",
    total_chars: int | None = None,
    chapter_count: int | None = None,
) -> None:
    fields = ["parse_status = ?", "parse_error = ?", "updated_at = ?"]
    params: list = [status, error, utcnow_iso()]
    if total_chars is not None:
        fields.append("total_chars = ?")
        params.append(total_chars)
    if chapter_count is not None:
        fields.append("chapter_count = ?")
        params.append(chapter_count)
    params.append(novel_id)
    with db_session() as conn:
        conn.execute(
            f"UPDATE novels SET {', '.join(fields)} WHERE id = ?",
            params,
        )


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------
def list_novels(q: str | None = None) -> list[NovelOut]:
    sql = f"SELECT {_NOVEL_COLUMNS_SQL} FROM novels"
    params: list = []
    if q:
        sql += " WHERE title LIKE ? OR author LIKE ?"
        like = f"%{q.strip()}%"
        params.extend([like, like])
    sql += " ORDER BY id DESC"
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_novel(r) for r in rows]


def get_novel(novel_id: int) -> NovelOut:
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_NOVEL_COLUMNS_SQL} FROM novels WHERE id = ?", (novel_id,)
        ).fetchone()
    if row is None:
        raise NovelNotFound(f"novel {novel_id} not found")
    return _row_to_novel(row)


def list_chapters(novel_id: int) -> list[ChapterOut]:
    # 确保小说存在
    get_novel(novel_id)
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, novel_id, order_index, title, char_count "
            "FROM novel_chapters WHERE novel_id = ? ORDER BY order_index ASC",
            (novel_id,),
        ).fetchall()
    return [_row_to_chapter(r) for r in rows]


def get_novel_detail(novel_id: int) -> NovelDetail:
    novel = get_novel(novel_id)
    chapters = list_chapters(novel_id)
    return NovelDetail(**novel.model_dump(), chapters=chapters)


def _next_title(title: str) -> str:
    """如果书名重复，自动追加 (1)(2)…"""
    base = title.strip()
    candidate = base
    suffix = 1
    with get_connection() as conn:
        while True:
            row = conn.execute(
                "SELECT 1 FROM novels WHERE title = ?", (candidate,)
            ).fetchone()
            if row is None:
                return candidate
            suffix += 1
            candidate = f"{base} ({suffix})"


def _insert_novel_row(
    *,
    title: str,
    author: str,
    source_filename: str,
    encoding: str,
    size_bytes: int,
    total_chars: int,
) -> int:
    now = utcnow_iso()
    try:
        with db_session() as conn:
            cursor = conn.execute(
                """
                INSERT INTO novels (
                    title, author, source_filename, storage_path,
                    encoding, size_bytes, total_chars, chapter_count,
                    parse_status, parse_error, remark, content_version,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'pending', '', '', 1, ?, ?)
                """,
                (
                    title,
                    author,
                    source_filename,
                    "",  # 先占位，等拿到 id 后回填
                    encoding,
                    size_bytes,
                    total_chars,
                    now,
                    now,
                ),
            )
            novel_id = cursor.lastrowid
            storage_path = str(_storage_path(novel_id))
            conn.execute(
                "UPDATE novels SET storage_path = ? WHERE id = ?",
                (storage_path, novel_id),
            )
            return novel_id
    except sqlite3.IntegrityError as exc:
        raise NovelConflict(f"书名已存在或违反约束：{exc}") from exc


def create_novel_from_bytes(
    *,
    raw: bytes,
    source_filename: str,
    title: str | None = None,
    author: str | None = None,
) -> NovelOut:
    _ensure_size(len(raw))
    text, encoding = _decode_bytes(raw)
    text = _normalize_text(text)

    final_title = (title or "").strip() or Path(source_filename).stem or "未命名小说"
    final_title = _next_title(final_title)

    novel_id = _insert_novel_row(
        title=final_title,
        author=(author or "").strip(),
        source_filename=source_filename,
        encoding=encoding,
        size_bytes=0,
        total_chars=len(text),
    )

    path = _storage_path(novel_id)
    written = _write_text(path, text)

    with db_session() as conn:
        conn.execute(
            "UPDATE novels SET size_bytes = ?, updated_at = ? WHERE id = ?",
            (written, utcnow_iso(), novel_id),
        )

    return get_novel(novel_id)


def create_novel_from_path(
    *,
    src_path: str,
    title: str | None = None,
    author: str | None = None,
) -> NovelOut:
    if not NOVEL_IMPORT_ENABLED:
        raise NovelImportDisabled("本地路径导入已被禁用")

    path = Path(src_path)
    if not path.is_absolute():
        raise NovelInvalidFile("必须传入绝对路径")
    if not path.exists() or not path.is_file():
        raise NovelInvalidFile(f"文件不存在：{src_path}")
    if path.suffix.lower() != ".txt":
        raise NovelInvalidFile("仅支持 .txt 文件")

    raw = path.read_bytes()
    return create_novel_from_bytes(
        raw=raw,
        source_filename=path.name,
        title=title,
        author=author,
    )


def update_novel(novel_id: int, payload: NovelUpdate) -> NovelOut:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return get_novel(novel_id)

    assignments = ", ".join(f"{col} = ?" for col in updates)
    params: list = list(updates.values())
    params.extend([utcnow_iso(), novel_id])
    try:
        with db_session() as conn:
            cursor = conn.execute(
                f"UPDATE novels SET {assignments}, updated_at = ? WHERE id = ?",
                params,
            )
            if cursor.rowcount == 0:
                raise NovelNotFound(f"novel {novel_id} not found")
    except sqlite3.IntegrityError as exc:
        raise NovelConflict(f"更新失败：{exc}") from exc
    return get_novel(novel_id)


def delete_novel(novel_id: int) -> None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT storage_path FROM novels WHERE id = ?", (novel_id,)
        ).fetchone()
        if row is None:
            raise NovelNotFound(f"novel {novel_id} not found")
        conn.execute("DELETE FROM novels WHERE id = ?", (novel_id,))

    storage_path = row["storage_path"]
    if storage_path:
        try:
            os.remove(storage_path)
        except FileNotFoundError:
            pass
        except OSError:
            pass


# ---------------------------------------------------------------------------
# 解析（异步入口）
# ---------------------------------------------------------------------------
def parse_novel_task(novel_id: int, pattern: str | None = None) -> None:
    """供 FastAPI BackgroundTasks 调用：解析章节并回写数据库。"""
    try:
        novel = get_novel(novel_id)
    except NovelNotFound:
        return

    _set_parse_status(novel_id, "parsing", error="")
    try:
        compiled = _compile_pattern(pattern)
        text = _read_text(novel)
        chapters = _parse_chapters(text, compiled)
        with db_session() as conn:
            _replace_chapters(conn, novel_id, chapters)
        _set_parse_status(
            novel_id,
            "ready",
            error="",
            total_chars=len(text),
            chapter_count=len(chapters),
        )
    except Exception as exc:  # noqa: BLE001 - 把错误回写到 DB
        _set_parse_status(novel_id, "failed", error=str(exc))


def reparse_novel(novel_id: int, pattern: str | None = None) -> NovelDetail:
    """同步重新解析（接口里直接调用，返回最新详情）。"""
    parse_novel_task(novel_id, pattern)
    return get_novel_detail(novel_id)


# ---------------------------------------------------------------------------
# 章节读取
# ---------------------------------------------------------------------------
def _fetch_chapter_row(novel_id: int, chapter_id: int) -> sqlite3.Row:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, novel_id, order_index, title, start_offset, end_offset, char_count "
            "FROM novel_chapters WHERE id = ? AND novel_id = ?",
            (chapter_id, novel_id),
        ).fetchone()
    if row is None:
        raise ChapterNotFound(f"chapter {chapter_id} not found")
    return row


def get_chapter_content(novel_id: int, chapter_id: int) -> ChapterContent:
    novel = get_novel(novel_id)
    row = _fetch_chapter_row(novel_id, chapter_id)
    text = _read_text(novel)
    content = text[row["start_offset"] : row["end_offset"]]

    with get_connection() as conn:
        prev_row = conn.execute(
            "SELECT id FROM novel_chapters WHERE novel_id = ? AND order_index < ? "
            "ORDER BY order_index DESC LIMIT 1",
            (novel_id, row["order_index"]),
        ).fetchone()
        next_row = conn.execute(
            "SELECT id FROM novel_chapters WHERE novel_id = ? AND order_index > ? "
            "ORDER BY order_index ASC LIMIT 1",
            (novel_id, row["order_index"]),
        ).fetchone()

    return ChapterContent(
        id=row["id"],
        novel_id=row["novel_id"],
        order_index=row["order_index"],
        title=row["title"],
        content=content,
        prev_id=prev_row["id"] if prev_row else None,
        next_id=next_row["id"] if next_row else None,
    )


# ---------------------------------------------------------------------------
# 章节编辑保存（重写整文 + 重新计算 offset）
# ---------------------------------------------------------------------------
def save_chapter_content(
    novel_id: int, chapter_id: int, new_content: str
) -> NovelDetail:
    novel = get_novel(novel_id)
    target = _fetch_chapter_row(novel_id, chapter_id)
    text = _read_text(novel)

    rebuilt = (
        text[: target["start_offset"]]
        + new_content
        + text[target["end_offset"] :]
    )
    written = _write_text(_storage_path(novel_id), rebuilt)

    # 重算所有章节的 offset：保留原 title / anchor，仅按章节边界顺移
    with get_connection() as conn:
        chapter_rows = conn.execute(
            "SELECT id, order_index, title, anchor, start_offset, end_offset "
            "FROM novel_chapters WHERE novel_id = ? ORDER BY order_index ASC",
            (novel_id,),
        ).fetchall()

    delta = len(new_content) - (target["end_offset"] - target["start_offset"])
    new_chapter_meta: list[tuple] = []
    for row in chapter_rows:
        start = row["start_offset"]
        end = row["end_offset"]
        if row["id"] == chapter_id:
            end = end + delta
        elif start > target["start_offset"]:
            start += delta
            end += delta
        new_chapter_meta.append(
            (start, end, end - start, row["id"], novel_id)
        )

    now = utcnow_iso()
    with db_session() as conn:
        conn.executemany(
            "UPDATE novel_chapters SET start_offset = ?, end_offset = ?, char_count = ? "
            "WHERE id = ? AND novel_id = ?",
            new_chapter_meta,
        )
        conn.execute(
            "UPDATE novels SET size_bytes = ?, total_chars = ?, "
            "content_version = content_version + 1, updated_at = ? WHERE id = ?",
            (written, len(rebuilt), now, novel_id),
        )

    return get_novel_detail(novel_id)


# ---------------------------------------------------------------------------
# 全文搜索
# ---------------------------------------------------------------------------
def search_novel(novel_id: int, query: str, limit: int = 50) -> list[SearchHit]:
    query = (query or "").strip()
    if not query:
        return []
    novel = get_novel(novel_id)
    text = _read_text(novel)

    with get_connection() as conn:
        chapter_rows = conn.execute(
            "SELECT id, order_index, title, start_offset, end_offset "
            "FROM novel_chapters WHERE novel_id = ? ORDER BY order_index ASC",
            (novel_id,),
        ).fetchall()

    hits: list[SearchHit] = []
    remain = limit
    q_lower = query.lower()
    for row in chapter_rows:
        if remain <= 0:
            break
        segment = text[row["start_offset"] : row["end_offset"]]
        matches = _find_matches(segment, q_lower, remain)
        if not matches:
            continue
        hits.append(
            SearchHit(
                chapter_id=row["id"],
                order_index=row["order_index"],
                title=row["title"],
                matches=matches,
                match_count=len(matches),
            )
        )
        remain -= len(matches)
    return hits


def _find_matches(
    segment: str, q_lower: str, max_hits: int
) -> list[SearchMatch]:
    matches: list[SearchMatch] = []
    seg_lower = segment.lower()
    start = 0
    cap = min(max_hits, _SEARCH_MAX_HITS_PER_CHAPTER)
    while len(matches) < cap:
        pos = seg_lower.find(q_lower, start)
        if pos == -1:
            break
        snippet = _make_snippet(segment, pos, len(q_lower))
        matches.append(SearchMatch(offset_in_chapter=pos, snippet=snippet))
        start = pos + max(1, len(q_lower))
    return matches


def _make_snippet(segment: str, pos: int, length: int) -> str:
    left = max(0, pos - _SEARCH_SNIPPET_RADIUS)
    right = min(len(segment), pos + length + _SEARCH_SNIPPET_RADIUS)
    prefix = "…" if left > 0 else ""
    suffix = "…" if right < len(segment) else ""
    before = segment[left:pos]
    middle = segment[pos : pos + length]
    after = segment[pos + length : right]
    return f"{prefix}{before}<mark>{middle}</mark>{after}{suffix}"


__all__: Iterable[str] = (
    "NovelNotFound",
    "ChapterNotFound",
    "NovelConflict",
    "NovelImportDisabled",
    "NovelInvalidFile",
    "NovelTooLarge",
    "list_novels",
    "get_novel",
    "list_chapters",
    "get_novel_detail",
    "create_novel_from_bytes",
    "create_novel_from_path",
    "update_novel",
    "delete_novel",
    "parse_novel_task",
    "reparse_novel",
    "get_chapter_content",
    "save_chapter_content",
    "search_novel",
)
