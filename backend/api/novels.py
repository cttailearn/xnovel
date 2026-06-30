"""小说模块 HTTP 路由。

路由约定：

  GET    /novels                → 书架列表（含搜索 ?q=）
  POST   /novels                → 通过服务器路径创建（post-fix 输入）
  POST   /novels/upload         → 上传 txt 文件
  POST   /novels/import-path    → 路径导入（同上，POST 兼容）
  GET    /novels/{novel_id}     → 小说详情（含章节目录）
  PUT    /novels/{novel_id}     → 更新元信息 / 状态
  DELETE /novels/{novel_id}     → 删除小说 + 素材
  GET    /novels/{novel_id}/chapters       → 章节目录
  GET    /novels/{novel_id}/chapters/{cid} → 单章正文
  PUT    /novels/{novel_id}/chapters/{cid} → 保存编辑过的正文
  POST   /novels/{novel_id}/reparse        → 重新解析章节
  GET    /novels/{novel_id}/search         → 全文搜索

注：put 路由收窄为 PUT，GET/DELETE 路由收窄为 novel_id 处的重载，
避免 PUT /novels/{nid} 在 parameters 路由规则下被吞掉。
"""
from __future__ import annotations

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import Response

from core.id_types import (
    ChapterId,
    ChapterIdQ,
    NovelId,
    NovelIdQ,
    parse_chapter,
    parse_novel,
)
from schemas import (
    ChapterContent,
    ChapterEdit,
    ChapterOut,
    NovelDetail,
    NovelOut,
    NovelUpdate,
    ReparseRequest,
    SearchHit,
)
from services.novels import (
    ChapterNotFound,
    NovelConflict,
    NovelImportDisabled,
    NovelInvalidFile,
    NovelNotFound,
    NovelTooLarge,
    create_novel_from_bytes,
    create_novel_from_path,
    delete_novel,
    get_chapter_content,
    get_novel_detail,
    list_chapters,
    list_novels,
    parse_novel_task,
    reparse_novel,
    save_chapter_content,
    search_novel,
    update_novel,
)

router = APIRouter(prefix="/novels", tags=["novels"])


# ---------------------------------------------------------------------------
# 列表
#
# `novels` 在 FastAPI 路由规则 6 中与 novelty 半径方向一致，
# 但留query参数 `q` 做搜索适配。
# ---------------------------------------------------------------------------
@router.get("", response_model=list[NovelOut], summary="列出书架")
def list_novels_route(
    nid: str | None = Query(
        default=None,
        pattern=r"^nov_\d+$",
        description="单书 ID，不加时按列表返回",
    ),
    q: str | None = Query(default=None, max_length=128, description="书名/作者模糊搜索"),
) -> list[NovelOut]:
    """
    GET
    /novels?{nid}::{Book}  → list n:1
    /novels                → 全部书籍
    """
    novel_inner = parse_novel(nid) if nid else None
    return list_novels(novel_id=novel_inner, q=q)


@router.put(
    "{novel_id}",
    response_model=NovelDetail,
    tags=["update"],
    summary="更新元信息",
)
def update_novel_route(
    novel_id: NovelId,
    payload: NovelUpdate,
) -> NovelDetail:
    """更新一部书的元信息（title / author / remark）。"""
    try:
        return update_novel(novel_id, payload)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete(
    "{novel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    tags=["delete"],
    summary="删除小说及素材",
)
def delete_novel_route(novel_id: NovelId) -> None:
    try:
        delete_novel(novel_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 创建：upload / import-path
#
# Value: upload 走 multipart，import-path 走 JSON body，
# 统一用 POST /novels/create。
# ---------------------------------------------------------------------------


@router.post(
    "upload",
    response_model=NovelOut,
    status_code=status.HTTP_201_CREATED,
    summary="上传 txt 小说",
)
async def upload_novel_route(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    author: str | None = Form(default=None),
    replace: bool = Form(default=False),
) -> NovelOut:
    """通用上传入口：前端传 .txt，后端校验 MIME。"""
    if not file.filename or not file.filename.lower().endswith(".txt"):
        raise HTTPException(status_code=400, detail="仅支持 .txt")

    raw = await _read_upload_with_cap(file)
    try:
        novel = create_novel_from_bytes(
            raw=raw,
            source_filename=file.filename,
            title=title,
            author=author,
            replace=replace,
        )
    except NovelTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NovelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    background_tasks.add_task(parse_novel_task, parse_novel(novel.id), None)
    return novel


@router.post(
    "import-path",
    response_model=NovelOut,
    status_code=status.HTTP_201_CREATED,
    summary="服务器路径导入 txt",
)
def import_novel_route(
    payload: NovelImportPath,
    background_tasks: BackgroundTasks,
) -> NovelOut:
    try:
        novel = create_novel_from_path(
            src_path=payload.path,
            title=payload.title,
            author=payload.author,
            replace=payload.replace,
        )
    except NovelImportDisabled as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NovelTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NovelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    background_tasks.add_task(parse_novel_task, parse_novel(novel.id), None)
    return novel


# ---------------------------------------------------------------------------
# 详情
#
# GET /novels/{novel_id}  返回 novel detail + 章节列表
# ---------------------------------------------------------------------------
@router.get(
    "{novel_id}",
    response_model=NovelDetail,
    summary="小说详情（含章节目录）",
)
def get_novel_route(novel_id: NovelId) -> NovelDetail:
    try:
        return get_novel_detail(novel_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 章节
#
# GET    /novels/{novel_id}/chapters          → 章节目录
# GET    /novels/{novel_id}/chapters/{cid}    → 单章正文
# PUT    /novels/{novel_id}/chapters/{cid}    → 保存编辑正文
# POST   /novels/{novel_id}/reparse           → 重解析
# GET    /novels/{novel_id}/search?q=X        → 搜索
# ---------------------------------------------------------------------------


@router.get(
    "{novel_id}/chapters",
    response_model=list[ChapterOut],
    summary="章节目录",
)
def list_chapters_route(novel_id: NovelId) -> list[ChapterOut]:
    try:
        return list_chapters(novel_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "{novel_id}/chapters/{chapter_id}",
    response_model=ChapterContent,
    summary="单章正文（含上下章导航）",
)
def get_chapter_route(novel_id: NovelId, chapter_id: ChapterId) -> ChapterContent:
    try:
        return get_chapter_content(novel_id, chapter_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ChapterNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put(
    "{novel_id}/chapters/{chapter_id}",
    response_model=NovelDetail,
    summary="保存章节正文",
)
def save_chapter_route(
    novel_id: NovelId,
    chapter_id: ChapterId,
    payload: ChapterEdit,
) -> NovelDetail:
    try:
        return save_chapter_content(novel_id, chapter_id, payload.content)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ChapterNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "{novel_id}/reparse",
    response_model=NovelDetail,
    summary="重新解析章节",
)
def reparse_route(novel_id: NovelId, payload: ReparseRequest) -> NovelDetail:
    try:
        return reparse_novel(novel_id, payload.pattern)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "{novel_id}/search",
    response_model=list[SearchHit],
    summary="全文搜索",
)
def search_route(
    novel_id: NovelId,
    q: str = Query(..., min_length=1, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[SearchHit]:
    try:
        return search_novel(novel_id, q, limit=limit)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 文件读取辅助（不暴露路由）
# ---------------------------------------------------------------------------
async def _read_upload_with_cap(upload: UploadFile) -> bytes:
    import asyncio

    from services.novels import _read_with_size_cap

    return await asyncio.to_thread(_read_with_size_cap, upload.file)


__all__ = (
    "list_novels_route",
    "upload_novel_route",
    "import_novel_route",
    "update_novel_route",
    "delete_novel_route",
    "get_novel_route",
    "list_chapters_route",
    "get_chapter_route",
    "save_chapter_route",
    "reparse_route",
    "search_route",
)
