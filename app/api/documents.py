from collections.abc import AsyncGenerator
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import UUID4
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.dependencies import Cipher
from app.database import Database
from app.schemas import DocumentView
from app.security.sessions import CurrentUser
from app.services import documents
from app.services.file_validation import MAX_FILE_BYTES, DocumentTooLarge, InvalidDocument
from app.storage.local import LocalStorage

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])
MAX_REQUEST_BYTES = MAX_FILE_BYTES + 16 * 1024


def get_store(request: Request) -> LocalStorage:
    store = request.app.state.document_store
    if store is None:
        raise HTTPException(status_code=503, detail="Document storage is unavailable")
    return store


Store = Annotated[LocalStorage, Depends(get_store)]


async def _bounded_stream(request: Request) -> AsyncGenerator[bytes, None]:
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_REQUEST_BYTES:
            raise DocumentTooLarge
        yield chunk


async def _read_upload(request: Request) -> tuple[str, str, bytes]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise HTTPException(status_code=415, detail="Expected a multipart file upload")
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isdecimal() or len(length) > 10:
            raise HTTPException(status_code=400, detail="Invalid content length")
        if int(length) > MAX_REQUEST_BYTES:
            raise DocumentTooLarge

    # Parse only after authentication. Never let the bounded request spool plaintext to disk.
    parser = MultiPartParser(request.headers, _bounded_stream(request), max_files=1, max_fields=0)
    parser.spool_max_size = MAX_REQUEST_BYTES
    try:
        form = await parser.parse()
    except MultiPartException:
        raise HTTPException(status_code=400, detail="Invalid multipart upload") from None
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(status_code=400, detail="Provide one file field")
        data = await file.read(MAX_FILE_BYTES + 1)
        return file.filename or "", file.content_type or "", data
    finally:
        await form.close()


@router.post(
    "",
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def upload(
    request: Request,
    db: Database,
    user: CurrentUser,
    cipher: Cipher,
    store: Store,
    upload_key: Annotated[UUID4 | None, Header(alias="Idempotency-Key")] = None,
) -> DocumentView:
    """Upload one JPEG, PNG or PDF document of at most 5 MiB."""
    try:
        owner_id = user.id
        # Avoid holding the account lookup's read lock during a slow upload.
        db.rollback()
        filename, content_type, data = await _read_upload(request)
        return await run_in_threadpool(
            documents.create_document,
            db,
            cipher,
            store,
            owner_id,
            filename,
            content_type,
            data,
            upload_key,
        )
    except DocumentTooLarge:
        raise HTTPException(status_code=413, detail="Document exceeds the upload limit") from None
    except InvalidDocument:
        raise HTTPException(status_code=422, detail="Invalid or unsupported document") from None
    except OSError:
        raise HTTPException(status_code=503, detail="Document storage is unavailable") from None


@router.get("")
def listing(
    db: Database,
    user: CurrentUser,
    cipher: Cipher,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
) -> list[DocumentView]:
    """List only the signed-in owner's completed documents."""
    return documents.list_documents(db, cipher, user.id, limit, offset)


@router.get(
    "/{document_id}/download",
    response_class=Response,
    responses={
        200: {
            "content": {
                media: {"schema": {"type": "string", "format": "binary"}}
                for media in ("image/jpeg", "image/png", "application/pdf")
            }
        }
    },
)
def download(
    document_id: UUID, db: Database, user: CurrentUser, cipher: Cipher, store: Store
) -> Response:
    """Authenticate the complete document before returning an attachment."""
    try:
        result = documents.download_document(db, cipher, store, user.id, document_id)
    except OSError:
        raise HTTPException(status_code=503, detail="Document storage is unavailable") from None
    if result is None:
        raise HTTPException(status_code=404, detail="Document not found")
    metadata, data = result
    name = quote(metadata.filename, safe="")
    extension = metadata.filename.rsplit(".", 1)[-1]
    return Response(
        content=data,
        media_type=metadata.content_type,
        headers={
            "Content-Disposition": f"attachment; filename=\"document.{extension}\"; filename*=UTF-8''{name}"
        },
    )


@router.delete("/{document_id}", status_code=204)
def remove(document_id: UUID, db: Database, user: CurrentUser, store: Store) -> Response:
    """Remove the owner's document or retry an interrupted deletion."""
    try:
        deleted = documents.delete_document(db, store, user.id, document_id)
    except OSError:
        raise HTTPException(status_code=503, detail="Document storage is unavailable") from None
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
    return Response(status_code=204)
