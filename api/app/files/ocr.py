"""Reads the words in a picture with Google Document AI. See docs/files.md."""

import base64
import hashlib
import io
from typing import Any

import google.auth
import requests
from google.api_core.exceptions import NotFound
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from PIL import Image

from app.db import connect
from app.files.page import PageContent, SavedPage, Word
from app.files.pictures import plain, webp
from app.jobs import Job, JobError
from app.jobs.limits import month, reserve
from app.jobs.queue import FRESH_SINCE
from app.schema.result import Box
from app.settings import get_settings
from app.storage import bucket, folder

NAME = "document_ai"
# Kept with every result. A new version means that saved results aren't used again.
VERSION = "pretrained-ocr-v2.1-2024-08-07"
TIMEOUT = 60
FIELDS = "text,pages.dimension,pages.tokens,pages.image,pages.transforms,pages.imageQualityScores"


def read(job: Job, page: PageContent) -> PageContent:
    """The page with its words. A picture this person already had read is not sent again."""
    fingerprint = hashlib.sha256(VERSION.encode() + page.image).hexdigest()
    if saved := _saved(job, fingerprint):
        return saved
    settings = get_settings()
    if not settings.ocr_processor:
        raise JobError("Reading scans and pictures isn't set up here", retry=False)
    # Counted before it is sent, so two workers can't both take the last place.
    if not reserve(NAME, month(), settings.ocr_pages_a_month):
        raise JobError(
            "This month's limit for reading scans is reached. Check this page yourself, "
            "or upload it again next month",
            retry=False,
        )
    found = understand(ask(page.image), page)
    key = _key(job.document_id, fingerprint)
    data = SavedPage.model_construct(**dict(found)).model_dump_json()
    bucket().blob(key).upload_from_string(data, content_type="application/json", timeout=30)
    # Saved at once, whatever happens next, because this page has used up its place.
    with connect() as db:
        db.execute(
            "INSERT INTO ocr_results (owner_id, document_id, content_hash) "
            "SELECT owner_id, id, %s FROM documents WHERE id = %s FOR KEY SHARE "
            "ON CONFLICT (document_id, content_hash) DO UPDATE SET created_at = now()",
            [fingerprint, job.document_id],
        )
    return found


def ask(image: bytes) -> dict[str, Any]:
    """Send one picture. Google doesn't count a request that failed, but we do, to be safe."""
    processor = get_settings().ocr_processor
    area = processor.split("/")[3]
    try:
        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        response = AuthorizedSession(credentials).post(
            f"https://{area}-documentai.googleapis.com/v1/{processor}"
            f"/processorVersions/{VERSION}:process",
            json={
                "rawDocument": {
                    "content": base64.b64encode(image).decode(),
                    "mimeType": "image/webp",
                },
                "fieldMask": FIELDS,
                "processOptions": {"ocrConfig": {"enableImageQualityScores": True}},
            },
            timeout=TIMEOUT,
        )
        body: dict[str, Any] = response.json()
    except (requests.RequestException, GoogleAuthError, ValueError) as error:
        raise JobError("The service that reads scans didn't answer", retry=True) from error
    if response.status_code != 200:
        again = response.status_code == 429 or response.status_code >= 500
        raise JobError("The service that reads scans couldn't read this page", retry=again)
    return body


def understand(body: dict[str, Any], sent: PageContent) -> PageContent:
    """Turn the reply into the same shape as a digital page."""
    document = body.get("document", {})
    text: str = document.get("text", "")
    pages = document.get("pages", [])
    if len(pages) != 1:
        raise JobError("The service that reads scans gave no page back", retry=True)
    page = pages[0]
    image, width, height = sent.image, sent.width, sent.height
    if page.get("transforms"):
        # Google straightened the page. The positions fit its picture, and no longer ours.
        image, stretch = _straightened(page, sent)
        width, height = stretch
    return PageContent(
        # Postgres can't store a NUL.
        text="\n".join(
            line.strip() for line in text.replace("\0", "").splitlines() if line.strip()
        ),
        words=_words(text, page.get("tokens", [])),
        width=width,
        height=height,
        image=image,
        source="ocr",
        quality=page.get("imageQualityScores", {}).get("qualityScore"),
    )


def _straightened(page: dict[str, Any], sent: PageContent) -> tuple[bytes, tuple[float, float]]:
    picture = Image.open(io.BytesIO(base64.b64decode(page["image"]["content"])))
    before = Image.open(io.BytesIO(sent.image))
    # Turning keeps the size of a dot, so the page grows by as much as its picture did.
    points = sent.width / before.width
    return webp(plain(picture)), (picture.width * points, picture.height * points)


def _words(text: str, tokens: list[dict[str, Any]]) -> tuple[Word, ...]:
    """Join pieces with no space between them: `INV`, `-` and `1042` are one word on paper."""
    words = []
    piece, boxes, sure = "", list[Box](), 1.0
    for token in tokens:
        layout = token["layout"]
        shown = "".join(
            text[int(part.get("startIndex", 0)) : int(part["endIndex"])]
            for part in layout.get("textAnchor", {}).get("textSegments", [])
        ).replace("\0", "")
        box = _box(layout.get("boundingPoly", {}).get("normalizedVertices", []))
        if box and shown.strip():
            piece += shown.strip()
            boxes.append(box)
            # Google leaves out a zero, so a missing confidence is none at all.
            sure = min(sure, layout.get("confidence", 0.0))
        if boxes and (shown != shown.rstrip() or token is tokens[-1]):
            words.append(Word(text=piece, box=_around(boxes), confidence=round(sure, 4)))
            piece, boxes, sure = "", [], 1.0
    return tuple(words)


def _box(corners: list[dict[str, float]]) -> Box | None:
    across = [min(max(corner.get("x", 0.0), 0.0), 1.0) for corner in corners]
    down = [min(max(corner.get("y", 0.0), 0.0), 1.0) for corner in corners]
    if not corners or min(across) >= max(across) or min(down) >= max(down):
        return None
    return Box(left=min(across), top=min(down), right=max(across), bottom=max(down))


def _around(boxes: list[Box]) -> Box:
    return Box(
        left=min(box.left for box in boxes),
        top=min(box.top for box in boxes),
        right=max(box.right for box in boxes),
        bottom=max(box.bottom for box in boxes),
    )


def _saved(job: Job, fingerprint: str) -> PageContent | None:
    with connect() as db:
        rows = db.execute(
            "SELECT document_id FROM ocr_results "  # noqa: S608 - only a fixed text is put in
            "WHERE owner_id = %s AND content_hash = %s "
            f"AND created_at >= {FRESH_SINCE} ORDER BY created_at",
            [job.owner_id, fingerprint, job.document_id],
        ).fetchall()
    for row in rows:
        try:
            data = (
                bucket().blob(_key(row["document_id"], fingerprint)).download_as_bytes(timeout=30)
            )
        except NotFound:
            continue
        return PageContent(**dict(SavedPage.model_validate_json(data)))
    return None


def _key(document: object, fingerprint: str) -> str:
    return f"{folder(document)}ocr/{fingerprint}.json"
