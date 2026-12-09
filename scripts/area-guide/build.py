#!/usr/bin/env python3
"""
Put real photos into the Sugar Tree Vista area guide.

WHY THIS EXISTS. The guide PDF was produced with ReportLab in June 2026 and
the generator was never committed, so the three "[ PHOTO ]" boxes on page 1
sat empty with no way to fill them — the caption underneath literally asked
someone to send photos. Rather than guess at rebuilding the whole three-page
document from scratch (and risk the rest of the layout), this edits the page-1
content stream to drop the placeholder text, then merges an overlay carrying
the real images and their captions.

Re-run it any time the photos change:

    python3 scripts/area-guide/build.py

It reads base.pdf plus the photos in scripts/area-guide/photos/ (ordered by
filename), writes public/guides/sugar-tree-vista-area-guide.pdf, and refuses
to write anything if base.pdf is not the shape it expects. Safe to re-run.
"""
import io
import re
import sys
from pathlib import Path

import pypdf
from PIL import Image
from pypdf.generic import DecodedStreamObject
from reportlab.lib.colors import Color, HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).parent

# base.pdf is the untouched three-page document: Ponderosa already removed,
# photo placeholders still in. It is the INPUT and is never written to, so this
# script is re-runnable — building from the published file instead would fail
# the second time, because the placeholders it looks for would already be gone.
BASE = HERE / "base.pdf"
PDF = ROOT / "public/guides/sugar-tree-vista-area-guide.pdf"
PHOTOS = HERE / "photos"

PAGE = (612, 792)

# Geometry read out of the existing page-1 content stream. The photo strip is
# one block at (STRIP_X, STRIP_Y) holding three equal cells side by side.
STRIP_X, STRIP_Y = 65.16, 335.6
CELL_W, CELL_H = 160.56, 87.0
CELLS = 3

# Land, then water, then town — and the water shot sits directly above the
# "ON THE WATER" section it introduces. Beech Bend is a Decatur County
# riverfront park with public ramps, which is the point: every water image in
# this guide has to be somewhere a buyer can actually go.
CAPTIONS = [
    "Your ridgeline view",
    "The Tennessee River at Beech Bend",
    "Downtown Parsons",
]

# The placeholder note that sat under the strip, asking for these very photos.
PLACEHOLDER_NOTE = (
    "Photo placeholders — send your lot & drone shots and we’ll drop them in."
)


BLOCK_START = re.compile(r"q\s*\n1 0 0 1 [\d.]+ [\d.]+ cm\s*\n")
BLOCK_END = re.compile(r"ET\s*\nQ\s*\nQ\s*\n")


def drop_block(stream: str, needle: str) -> str:
    """Delete the one positioned `q … Q` block that draws `needle`.

    Deliberately NOT a regex over the whole stream. A pattern like
    `q\\n1 0 0 1 .. cm .*? <needle>` with DOTALL anchors on the FIRST matching
    block start in the file, not the nearest one, so it silently swallows
    everything in between — which is exactly what happened here: the first
    attempt ate the page header, logo and intro paragraph along with the note.
    Instead: find the text, walk back to the block that encloses it, and walk
    forward to that block's own end.
    """
    i = stream.find(needle)
    if i < 0:
        sys.exit(f"not found in page stream: {needle[:50]!r}")

    starts = [m for m in BLOCK_START.finditer(stream, 0, i)]
    if not starts:
        sys.exit(f"no enclosing block for {needle[:50]!r}")
    start = starts[-1].start()

    end_match = BLOCK_END.search(stream, i)
    if not end_match:
        sys.exit(f"no block end after {needle[:50]!r}")

    # Guard: nothing between the block start and the text may open another
    # positioned block, or we would be deleting more than we mean to.
    if BLOCK_START.search(stream, starts[-1].end(), i):
        sys.exit(f"nested block near {needle[:50]!r} — refusing to guess")

    return stream[:start] + stream[end_match.end():]


def strip_placeholder_text(stream: str) -> str:
    """Remove the three '[ PHOTO ]' labels, the three old captions, and the note.

    The captions go because the overlay redraws them in white over the images;
    leaving them would double them up.
    """
    before = stream
    for _ in range(CELLS):
        stream = drop_block(stream, "([ PHOTO ])")
    for old in ("Your ridgeline view", "The Tennessee River", "Room to roam"):
        stream = drop_block(stream, f"({old})")
    stream = drop_block(
        stream, "(" + PLACEHOLDER_NOTE.replace("—", r"\227").replace("’", r"\222")
    )

    if "[ PHOTO ]" in stream or stream == before:
        sys.exit("placeholder text survived — the PDF is not the shape this script expects")
    return stream


def cover(path: Path, w: float, h: float) -> ImageReader:
    """Centre-crop to the cell's aspect ratio, so photos fill without squashing."""
    im = Image.open(path).convert("RGB")
    want = w / h
    have = im.width / im.height
    if have > want:  # too wide — trim the sides
        new = int(im.height * want)
        box = ((im.width - new) // 2, 0, (im.width + new) // 2, im.height)
    else:  # too tall — trim top and bottom
        new = int(im.width / want)
        box = (0, (im.height - new) // 2, im.width, (im.height + new) // 2)
    im = im.crop(box).resize((int(w * 4), int(h * 4)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=86, optimize=True)
    buf.seek(0)
    return ImageReader(buf)


def build_overlay(photos: list[Path]) -> pypdf.PageObject:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=PAGE)
    for i, photo in enumerate(photos):
        x = STRIP_X + i * CELL_W
        c.drawImage(
            cover(photo, CELL_W, CELL_H), x, STRIP_Y, CELL_W, CELL_H, mask=None
        )
        # A caption band, so white text stays readable over any photo.
        c.setFillColor(Color(0.039, 0.086, 0.157, alpha=0.72))
        c.rect(x, STRIP_Y, CELL_W, 17, stroke=0, fill=1)
        c.setFillColor(HexColor("#FFFFFF"))
        c.setFont("Helvetica-Bold", 8)
        c.drawCentredString(x + CELL_W / 2, STRIP_Y + 5.5, CAPTIONS[i])
    c.save()
    buf.seek(0)
    return pypdf.PdfReader(buf).pages[0]


def main() -> None:
    photos = sorted(p for p in PHOTOS.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"})
    if len(photos) != CELLS:
        sys.exit(f"expected {CELLS} photos in {PHOTOS}, found {len(photos)}")
    if len(CAPTIONS) != CELLS:
        sys.exit("CAPTIONS must have one entry per cell")

    writer = pypdf.PdfWriter(clone_from=str(BASE))
    page = writer.pages[0]

    stream = page._get_contents_as_bytes().decode("latin-1")
    stream = strip_placeholder_text(stream)
    replacement = DecodedStreamObject()
    replacement.set_data(stream.encode("latin-1"))
    page.replace_contents(replacement)

    page.merge_page(build_overlay(photos))

    out = io.BytesIO()
    writer.write(out)
    PDF.write_bytes(out.getvalue())

    # Prove it, with a real extractor rather than a grep over the raw bytes:
    # the text lives in Tj/TJ operators a naive stream search never sees.
    text = "".join(p.extract_text() or "" for p in pypdf.PdfReader(str(PDF)).pages)
    for gone in ("[ PHOTO ]", "Photo placeholders", "Ponderosa"):
        if gone.lower() in text.lower():
            sys.exit(f"FAILED: {gone!r} still present")

    # And prove we did not take anything else with it. The first version of
    # this script deleted the page header and intro along with the note, and
    # nothing caught it until the page was rendered and looked at.
    for keep in (
        "SUGAR TREE VISTA",
        "Your Area Guide",
        "When you buy land here",
        "The Tennessee River & Kentucky Lake",
        "Cherokee Marina & Grill",
    ):
        if keep.lower() not in text.lower():
            sys.exit(f"FAILED: {keep!r} was removed — the edit took too much")
    print(f"✓ wrote {PDF.relative_to(ROOT)} ({PDF.stat().st_size // 1024} KB)")
    for p, cap in zip(photos, CAPTIONS):
        print(f"    {p.name}  →  {cap}")


if __name__ == "__main__":
    main()
