"""Reads the text of a trainer's PDF plan (#30, spec D4). Pure: bytes in, text out.

The text is taken out here instead of sending the file to the model, so every
number the coach uses can be checked against what the plan says.
"""

import io

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 20
# About a dozen dense pages. Longer is refused rather than cut: half a plan
# would import as if it were the whole one.
MAX_CHARS = 30_000


class PlanError(ValueError):
    """The message is shown to the user as it is."""


UNREADABLE = "That file couldn't be opened as a PDF. The board is unchanged."
LOCKED = "That PDF has a password. Save a copy without one and try again."
NO_TEXT = "That PDF has no text in it; it looks like a scan or a photo, which the app can't read yet. The board is unchanged."
TOO_LONG = "That plan is too long to read at once. Send only the pages for the weeks you want."


def _page_text(page):
    try:
        # Keeps columns apart, so in a week laid out as a table each exercise stays under its day.
        return page.extract_text(extraction_mode="layout")
    except Exception:
        return page.extract_text()


def read(data):
    # Imported here: only an import needs it, and it slows the app's start.
    from pypdf import PdfReader

    if len(data) > MAX_BYTES:
        raise PlanError(TOO_LONG)
    try:
        reader = PdfReader(io.BytesIO(data))
        # Many PDFs are "encrypted" with an empty password, which only limits printing.
        locked = reader.is_encrypted and not reader.decrypt("")
        pages = None if locked else list(reader.pages[: MAX_PAGES + 1])
        text = None if locked or len(pages) > MAX_PAGES else "\n\n".join(_page_text(p) for p in pages)
    except Exception:
        # A damaged file can fail anywhere inside the reader, in many ways.
        raise PlanError(UNREADABLE) from None
    if locked:
        raise PlanError(LOCKED)
    if text is None:
        raise PlanError(TOO_LONG)
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")
    if not text.strip():
        raise PlanError(NO_TEXT)
    if len(text) > MAX_CHARS:
        raise PlanError(TOO_LONG)
    return text
