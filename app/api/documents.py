from collections.abc import AsyncGenerator

from fastapi import APIRouter, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.dependencies import Cipher
from app.database import Database
from app.schemas import DocumentView
from app.security.sessions import CurrentUser
from app.services import documents
from app.services.file_validation import MAX_FILE_BYTES, DocumentTooLarge, InvalidDocument

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])
MAX_REQUEST_BYTES = MAX_FILE_BYTES + 16 * 1024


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
async def upload(request: Request, db: Database, user: CurrentUser, cipher: Cipher) -> DocumentView:
    """Upload one JPEG, PNG or PDF document of at most 5 MiB."""
    store = request.app.state.document_store
    if store is None:
        raise HTTPException(status_code=503, detail="Document storage is unavailable")
    try:
        filename, content_type, data = await _read_upload(request)
        return await run_in_threadpool(
            documents.create_document, db, cipher, store, user.id, filename, content_type, data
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
