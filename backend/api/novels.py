"""小说模块的 HTTP 路由。"""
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

from schemas import (
    ChapterContent,
    ChapterEdit,
    ChapterOut,
    NovelDetail,
    NovelImportPath,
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
    get_novel,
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
# 列表 / 详情
# ---------------------------------------------------------------------------
@router.get("", response_model=list[NovelOut], summary="列出书架")
def list_novels_route(
    q: str | None = Query(default=None, max_length=128, description="按书名/作者模糊搜索"),
) -> list[NovelOut]:
    return list_novels(q=q)


@router.get("/{novel_id}", response_model=NovelDetail, summary="小说详情（含章节目录）")
def get_novel_route(novel_id: int) -> NovelDetail:
    try:
        return get_novel_detail(novel_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 创建：上传 / 路径导入
# ---------------------------------------------------------------------------
@router.post(
    "/upload",
    response_model=NovelOut,
    status_code=status.HTTP_201_CREATED,
    summary="上传 txt 小说文件",
)
async def upload_novel_route(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="txt 小说文件"),
    title: str | None = Form(default=None),
    author: str | None = Form(default=None),
) -> NovelOut:
    if not file.filename or not file.filename.lower().endswith(".txt"):
        raise HTTPException(status_code=400, detail="仅支持 .txt 文件")

    raw = await file.read()
    try:
        novel = create_novel_from_bytes(
            raw=raw,
            source_filename=file.filename,
            title=title,
            author=author,
        )
    except NovelTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NovelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    background_tasks.add_task(parse_novel_task, novel.id, None)
    return novel


@router.post(
    "/import-path",
    response_model=NovelOut,
    status_code=status.HTTP_201_CREATED,
    summary="通过服务器本地绝对路径导入 txt",
)
def import_novel_route(
    payload: NovelImportPath, background_tasks: BackgroundTasks
) -> NovelOut:
    try:
        novel = create_novel_from_path(
            src_path=payload.path,
            title=payload.title,
            author=payload.author,
        )
    except NovelImportDisabled as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NovelTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NovelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    background_tasks.add_task(parse_novel_task, novel.id, None)
    return novel


# ---------------------------------------------------------------------------
# 元信息维护
# ---------------------------------------------------------------------------
@router.put("/{novel_id}", response_model=NovelOut, summary="更新小说元信息")
def update_novel_route(novel_id: int, payload: NovelUpdate) -> NovelOut:
    try:
        return update_novel(novel_id, payload)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete(
    "/{novel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="删除小说及其文件",
)
def delete_novel_route(novel_id: int) -> Response:
    try:
        delete_novel(novel_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# 章节读取 / 编辑 / 重新解析
# ---------------------------------------------------------------------------
@router.get(
    "/{novel_id}/chapters",
    response_model=list[ChapterOut],
    summary="获取章节目录",
)
def list_chapters_route(novel_id: int) -> list[ChapterOut]:
    try:
        return list_chapters(novel_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/{novel_id}/chapters/{chapter_id}",
    response_model=ChapterContent,
    summary="读取单章正文（含上下章导航）",
)
def get_chapter_route(novel_id: int, chapter_id: int) -> ChapterContent:
    try:
        return get_chapter_content(novel_id, chapter_id)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ChapterNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put(
    "/{novel_id}/chapters/{chapter_id}/content",
    response_model=NovelDetail,
    summary="保存编辑后的章节正文",
)
def save_chapter_route(
    novel_id: int, chapter_id: int, payload: ChapterEdit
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
    "/{novel_id}/reparse",
    response_model=NovelDetail,
    summary="按可选自定义正则重新解析章节",
)
def reparse_novel_route(novel_id: int, payload: ReparseRequest) -> NovelDetail:
    try:
        return reparse_novel(novel_id, payload.pattern)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 全文搜索
# ---------------------------------------------------------------------------
@router.get(
    "/{novel_id}/search",
    response_model=list[SearchHit],
    summary="在本书中全文搜索关键词",
)
def search_novel_route(
    novel_id: int,
    q: str = Query(..., min_length=1, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[SearchHit]:
    try:
        return search_novel(novel_id, q, limit=limit)
    except NovelNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NovelInvalidFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
