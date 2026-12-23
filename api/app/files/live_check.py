"""Reads one drawn page with the real service, after a deployment. Uses one page of the limit."""

from PIL import Image, ImageDraw, ImageFont

from app.files import ocr
from app.files.page import PageContent
from app.files.pictures import POINTS_PER_DOT, webp
from app.jobs.limits import month, reserve
from app.settings import get_settings

SHOWN = "Total due 1,042.50"


def main() -> None:
    if not reserve(ocr.NAME, month(), get_settings().ocr_pages_a_month):
        print("Skipped: this month's limit is reached")
        return
    paper = Image.new("RGB", (1000, 600), "white")
    ImageDraw.Draw(paper).text((120, 200), SHOWN, "black", ImageFont.load_default(60))
    page = PageContent(
        text="",
        words=(),
        width=paper.width * POINTS_PER_DOT,
        height=paper.height * POINTS_PER_DOT,
        image=webp(paper),
    )
    words = ocr.understand(ocr.ask(page.image), page).words
    found = " ".join(word.text for word in words)
    if found != SHOWN:
        raise SystemExit(f"Expected {SHOWN!r}, and it read {found!r}")
    print("The service read the page")


if __name__ == "__main__":
    main()
