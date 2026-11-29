from io import BytesIO
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from PIL import Image, UnidentifiedImageError
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from pydantic import BaseModel, Field

from alt_text import describe_image
from api_errors import error_response
from media_storage import media_response, store_media
from portfolio_entry import Database, Owner
from portrait_check import PortraitRejected, check_portrait
from project_editor import owner_portfolio

router = APIRouter(prefix="/api/portfolio")
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000
FORMATS = {"image/jpeg": ("JPEG", "jpg"), "image/png": ("PNG", "png"), "image/webp": ("WEBP", "webp")}


def validated_image(data, expected_format):
    try:
        with Image.open(BytesIO(data), formats=[expected_format]) as image:
            if image.width * image.height > MAX_PIXELS or getattr(image, "is_animated", False):
                raise HTTPException(422)
            image.verify()
        with Image.open(BytesIO(data), formats=[expected_format]) as image:
            image.load()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(422) from None


async def store_image(request, prefix, check=None):
    content_type = request.headers.get("content-type", "")
    image_format = FORMATS.get(content_type)
    if image_format is None:
        raise HTTPException(415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413)
        data.extend(chunk)
    await run_in_threadpool(validated_image, data, image_format[0])
    if check:
        await run_in_threadpool(check, bytes(data))  # before storing: a rejected image is never kept
    key = f"{prefix}/{uuid4()}.{image_format[1]}"
    await run_in_threadpool(store_media, key, data, content_type, "PORTFOLIO_MEDIA")
    return key, bytes(data)


def image_response(key, response):
    if not key:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    content_type = next(kind for kind, (_, ext) in FORMATS.items() if key.endswith(f".{ext}"))
    return media_response(key, content_type, "PORTFOLIO_MEDIA")


@router.put("/portrait", status_code=204, response_class=Response)
async def put_portrait(identity: Owner, db: Database, request: Request):
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)
    try:
        key, _ = await store_image(request, f"portfolio-images/{portfolio_id}/portrait", check_portrait)
    except PortraitRejected as rejected:
        return error_response(rejected.status, rejected.code, rejected.message)
    await run_in_threadpool(
        db.execute, "UPDATE portfolios SET draft = jsonb_set(draft, '{portraitKey}', %s) WHERE id = %s",
        (Jsonb(key), portfolio_id),
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/portrait")
def get_portrait(identity: Owner, db: Database, response: Response):
    row = db.execute("SELECT draft->>'portraitKey' FROM portfolios WHERE id = %s",
                     (owner_portfolio(db, identity),)).fetchone()
    return image_response(row[0] if row else None, response)


@router.delete("/portrait", status_code=204, response_class=Response)
def delete_portrait(identity: Owner, db: Database):
    db.execute("UPDATE portfolios SET draft = draft - 'portraitKey' WHERE id = %s",
               (owner_portfolio(db, identity),))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


def project_image(db, portfolio_id, project_id):
    row = db.execute("""
        SELECT details->>'imageKey' FROM projects
        WHERE id = %s AND portfolio_id = %s AND NOT retired
    """, (project_id, portfolio_id)).fetchone()
    if row is None:
        raise HTTPException(404)
    return row[0]


@router.put("/projects/{project_id}/image", status_code=204, response_class=Response)
async def put_project_image(project_id: UUID, identity: Owner, db: Database, request: Request):
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)
    await run_in_threadpool(project_image, db, portfolio_id, project_id)
    key, data = await store_image(request, f"portfolio-images/{portfolio_id}/projects/{project_id}")
    name = await run_in_threadpool(lambda: db.execute(
        "SELECT details->>'name' FROM projects WHERE id = %s", (project_id,)).fetchone()[0])
    # Suggested alt text for screen readers (Nova Lite); None when off or unavailable.
    alt = await run_in_threadpool(describe_image, data, name)
    updated = await run_in_threadpool(db.execute, """
        UPDATE projects SET details = jsonb_set(details - 'imageAlt', '{imageKey}', %s)
            || CASE WHEN %s::text IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('imageAlt', %s::text) END
        WHERE id = %s AND portfolio_id = %s AND NOT retired
    """, (Jsonb(key), alt, alt, project_id, portfolio_id))
    if not updated.rowcount:
        raise HTTPException(404)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/projects/{project_id}/image")
def get_project_image(project_id: UUID, identity: Owner, db: Database, response: Response):
    return image_response(project_image(db, owner_portfolio(db, identity), project_id), response)


@router.delete("/projects/{project_id}/image", status_code=204, response_class=Response)
def delete_project_image(project_id: UUID, identity: Owner, db: Database):
    updated = db.execute("""
        UPDATE projects SET details = details - 'imageKey' - 'imageAlt'
        WHERE id = %s AND portfolio_id = %s AND NOT retired
    """, (project_id, owner_portfolio(db, identity)))
    if not updated.rowcount:
        raise HTTPException(404)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


class ImageAlt(BaseModel):
    alt: str = Field(default="", max_length=250)


@router.put("/projects/{project_id}/image/alt", status_code=204, response_class=Response)
def put_project_image_alt(project_id: UUID, body: ImageAlt, identity: Owner, db: Database):
    """The owner's own wording; an empty text removes it."""
    alt = " ".join(body.alt.split())
    portfolio_id = owner_portfolio(db, identity)
    if not project_image(db, portfolio_id, project_id):
        raise HTTPException(404)
    db.execute("""
        UPDATE projects SET details = CASE WHEN %s = '' THEN details - 'imageAlt'
            ELSE jsonb_set(details, '{imageAlt}', to_jsonb(%s::text)) END
        WHERE id = %s AND portfolio_id = %s AND NOT retired
    """, (alt, alt, project_id, portfolio_id))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
