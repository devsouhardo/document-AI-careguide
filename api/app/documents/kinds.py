"""The kinds of file we take, told apart by their first bytes and not by what the browser says."""

from collections.abc import Callable
from pathlib import PurePosixPath

MOST_BYTES = 50 * 1024 * 1024
# Enough to recognise every kind below.
HEAD = 4096


def _starts(*marks: bytes) -> Callable[[bytes], bool]:
    return lambda head: head.startswith(marks)


def _is_text(head: bytes) -> bool:
    # Excel can save CSV as UTF-16, which has NUL bytes but always begins with a mark.
    return head.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\0" not in head


PDF = "application/pdf"
OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# How programs begin on Windows, Linux and a Mac, and scripts anywhere.
PROGRAMS = (
    *(b"MZ", b"\x7fELF", b"#!"),
    *(b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe"),
)

# The type each ending stands for, and how to recognise its first bytes.
KINDS: dict[str, tuple[str, Callable[[bytes], bool]]] = {
    # Some programs put a few bytes before the header, and every reader allows it.
    ".pdf": (PDF, lambda head: b"%PDF-" in head[:1024]),
    ".jpg": ("image/jpeg", _starts(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", _starts(b"\xff\xd8\xff")),
    ".png": ("image/png", _starts(b"\x89PNG\r\n\x1a\n")),
    ".tif": ("image/tiff", _starts(b"II*\0", b"MM\0*")),
    ".tiff": ("image/tiff", _starts(b"II*\0", b"MM\0*")),
    ".xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        # A locked workbook begins like an old one. The worker looks further and says so.
        _starts(b"PK\x03\x04", OLD_OFFICE),
    ),
    ".xls": ("application/vnd.ms-excel", _starts(OLD_OFFICE)),
    ".csv": ("text/csv", _is_text),
}


def ending(filename: str) -> str:
    return PurePosixPath(filename.lower()).suffix


def problem(filename: str, size: int) -> str | None:
    """Why this file can't be uploaded, in words for the person."""
    if ending(filename) not in KINDS:
        return "This kind of file isn't supported. Use PDF, JPG, PNG, TIFF, XLSX, XLS or CSV"
    if size == 0:
        return "This file is empty"
    if size > MOST_BYTES:
        return f"This file is larger than {MOST_BYTES // 1024 // 1024} MB"
    return None


def content_type(filename: str) -> str:
    return KINDS[ending(filename)][0]


def mismatch(filename: str, head: bytes) -> str | None:
    """Why the first bytes don't fit the name, in words for the person."""
    named = ending(filename)
    if head.startswith(PROGRAMS):
        return f"This file is a program, not a {named[1:].upper()} file"
    if not KINDS[named][1](head):
        return f"This file isn't really a {named[1:].upper()} file"
    return None
