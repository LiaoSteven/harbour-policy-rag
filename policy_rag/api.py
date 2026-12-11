from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
import logging
import os

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints
from typing_extensions import Annotated

from .answers import Answers, abstention
from .auth import Auth
from .parsing import ALLOWED_EXTENSIONS, MAX_FILE_BYTES, ParseError
from .search import retrieve, supported_hits
from .store import Index


WEB = Path(__file__).parent / "web"
log = logging.getLogger(__name__)


class Credentials(BaseModel):
    user: Annotated[str, StringConstraints(max_length=32)]
    password: Annotated[str, StringConstraints(max_length=256)]


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=500)]
    mode: Literal["keyword", "vector", "hybrid", "reranked"] = "reranked"


def create_app():
    auth = Auth("POLICY", {"staff": "staff", "analyst": "analyst"})
    answers = Answers()

    @asynccontextmanager
    async def lifespan(app):
        app.state.index = await run_in_threadpool(
            Index, Path(os.getenv("POLICY_DATA_DIR", "data")),
            os.getenv("POLICY_OCR", "0") == "1",
            os.getenv("POLICY_OCR_LANGUAGE", "eng"),
        )
        yield

    app = FastAPI(title="Harbour Policy RAG", lifespan=lifespan)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "index.html")

    @app.get("/api/config")
    def config():
        return {"demo": auth.demo, "ocr": os.getenv("POLICY_OCR", "0") == "1"}

    @app.post("/api/login")
    def login(body: Credentials):
        return auth.login(body.user, body.password)

    @app.get("/api/documents")
    def documents(request: Request, role: str = Depends(auth.require)):
        return request.app.state.index.documents(role)

    @app.get("/api/chunks/{chunk_id}")
    def chunk(chunk_id: str, request: Request, role: str = Depends(auth.require)):
        hits = request.app.state.index.chunks(role, chunk_id)
        if not hits:
            raise HTTPException(404, "Source not found.")
        item = hits[0]
        return {"id": item.id, "document": item.document, "section": item.section,
                "location": item.location, "text": item.text}

    @app.post("/api/documents")
    async def upload(request: Request, filename: str = Query(min_length=1, max_length=150),
                     access: Literal["staff", "restricted"] = "staff", role: str = Depends(auth.require)):
        if role != "analyst":
            raise HTTPException(403, "An analyst account is required to ingest documents.")
        if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS or any(
            char in "/\\:" or ord(char) < 32 for char in filename
        ):
            raise HTTPException(415, "Choose a PDF, DOCX, Markdown or TXT file with a plain filename.")
        data = bytearray()
        async for block in request.stream():
            if len(data) + len(block) > MAX_FILE_BYTES:
                raise HTTPException(413, "Files are limited to 8 MiB.")
            data.extend(block)
        try:
            return await run_in_threadpool(request.app.state.index.ingest, filename, access, bytes(data))
        except ParseError as exc:
            raise HTTPException(422, str(exc)) from exc
        except (OSError, ValueError, KeyError, SyntaxError) as exc:
            log.warning("Document ingest failed with %s", type(exc).__name__)
            raise HTTPException(422, "The document could not be parsed.") from exc
        except Exception as exc:
            # PDF and DOCX parsers use several format-specific exception types.
            from zipfile import BadZipFile
            from docx.opc.exceptions import PackageNotFoundError
            from pdfminer.pdfexceptions import PDFException
            from pdfplumber.utils.exceptions import PdfminerException

            if isinstance(exc, (BadZipFile, PackageNotFoundError, PDFException, PdfminerException)):
                raise HTTPException(422, "Re-export the document as a readable, unencrypted file and retry.") from exc
            raise

    @app.post("/api/ask")
    def ask(body: Question, request: Request, role: str = Depends(auth.require)):
        hits = retrieve(body.question, request.app.state.index.chunks(role), body.mode)
        supported = supported_hits(body.question, hits)
        answer = answers.answer(body.question, supported) if supported else abstention()
        return {**answer, "mode": body.mode, "hits": hits}

    app.mount("/static", StaticFiles(directory=WEB, check_dir=False), name="static")
    return app
