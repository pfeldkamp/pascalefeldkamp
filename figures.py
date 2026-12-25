"""Check that a PDF is the right paper, and cut out its first figure."""

import io
import re
import unicodedata

import pymupdf
from PIL import Image, ImageChops

MAX_WIDTH = 1000  # pixels
MAX_ZOOM = 200 / 72  # 200 dpi

CAPTION = re.compile(r"\s*(figure|fig\.?|abbildung|abb\.?)\s*1(?!\.?\d)", re.I)
# A sentence such as "Figure 1 shows ..." is running text, not a caption.
SENTENCE = re.compile(r"\s*(figure|fig\.?)\s*1\s+(shows|presents|illustrates|displays|depicts|gives)", re.I)
PART_LABEL = re.compile(r"\s*\([a-z]\)", re.I)


def open_pdf(pdf):
    """The document, or None if it is damaged or needs a password."""
    try:
        doc = pymupdf.open(stream=pdf, filetype="pdf")
    except (pymupdf.FileDataError, pymupdf.EmptyFileError):
        return None
    return None if doc.needs_pass else doc


# --- the right paper ---

def squash(text):
    """Lowercase letters and digits only, so line breaks and hyphens do not matter."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKD", text).lower())


def is_paper(pdf, title):
    """Whether the title is printed on the first pages."""
    doc = open_pdf(pdf)
    wanted = squash(title)
    if doc is None or not wanted:
        return False
    pages = [doc[i].get_text() for i in range(min(3, len(doc)))]
    if wanted in squash("".join(pages)):
        return True
    # ORCID and the PDF can order the words differently.
    words = [squash(word) for word in title.split()]
    words = [word for word in words if word]
    tops = [squash(page)[:1500] for page in pages]
    return len(words) >= 4 and any(all(word in top for word in words) for top in tops)


# --- the first figure ---

def caption_column(caption, blocks, page):
    """The part of the page that belongs to the caption: its text column, or everything."""
    middle = page.width / 2
    prose = [rect for rect, text in blocks if len(text) > 200]
    two_columns = (any(rect.width < middle for rect in prose)
                   and not any(rect.x0 < middle - 40 and rect.x1 > middle + 40 for rect in prose))
    left, right = 0, page.width
    if two_columns and caption.x1 < middle + 10:
        right = middle + 5
    elif two_columns and caption.x0 > middle - 10:
        left = middle - 5
    return pymupdf.Rect(left, 0, right, page.height)


def graphics_in(page, column):
    """Images and drawings in the column. Overhanging ones are clipped, page-wide ones kept whole."""
    area = page.rect
    rects = [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]
    rects += [pymupdf.Rect(rect) for rect in page.cluster_drawings()]
    graphics = []
    for rect in rects:
        rect &= area
        if rect.width <= 15 or rect.height <= 15:
            continue
        if rect.width * rect.height >= 0.9 * area.width * area.height:  # page background
            continue
        if rect.width > 0.6 * area.width:
            graphics.append(rect)
        elif column.x0 <= (rect.x0 + rect.x1) / 2 <= column.x1:
            graphics.append(rect & column)
    return graphics


def grow(figure, graphics, blocks):
    """Add the figure's other parts: close by, or separated only by a label such as "(a)"."""
    figure = pymupdf.Rect(figure)
    growing = True
    while growing:
        growing = False
        for part in graphics:
            if figure.contains(part):
                continue
            gap = max(figure.y0 - part.y1, part.y0 - figure.y1, 0)
            top, bottom = min(figure.y1, part.y1), max(figure.y0, part.y0)
            labelled = any(PART_LABEL.match(text) and rect.y0 >= top - 5 and rect.y1 <= bottom + 5
                           for rect, text in blocks)
            if gap <= 25 or (gap <= 60 and labelled):
                figure |= part
                growing = True
    return figure


def cut_at_caption(caption, graphics, blocks):
    """For graphics such as maps, whose hidden part runs on under the caption: the part above it."""
    if not any(g.y0 < caption.y0 - 40 and g.y1 > caption.y0 for g in graphics):
        return None
    parts = [pymupdf.Rect(g.x0, g.y0, g.x1, min(g.y1, caption.y0)) for g in graphics if g.y0 < caption.y0]
    figure = grow(max(parts, key=lambda g: g.y1), parts, blocks)
    # A frame around running text is not a figure.
    if any(len(text) > 200 and rect != caption and rect.intersects(figure) for rect, text in blocks):
        return None
    return figure if figure.width > 60 and figure.height > 40 else None


def figure_area(page):
    """(whether Figure 1's caption is on this page, the figure's rectangle or None)"""
    blocks = [(pymupdf.Rect(b[:4]), b[4]) for b in page.get_text("blocks") if b[6] == 0]
    for caption, text in blocks:
        if not CAPTION.match(text) or SENTENCE.match(text):
            continue
        column = caption_column(caption, blocks, page.rect)
        graphics = graphics_in(page, column)
        above = [g for g in graphics if g.y1 <= caption.y0 + 12]
        below = [g for g in graphics if g.y0 >= caption.y1 - 12]
        for side, is_above in ((above, True), (below, False)):
            if not side:
                continue
            nearest = max(side, key=lambda g: g.y1) if is_above else min(side, key=lambda g: g.y0)
            distance = caption.y0 - nearest.y1 if is_above else nearest.y0 - caption.y1
            if distance > 70:
                continue
            figure = grow(nearest, side, blocks)
            # Axis labels and the like are text that touches the figure.
            for rect, label in blocks:
                if (rect != caption and len(label) < 80 and not PART_LABEL.match(label)
                        and rect.x0 >= column.x0 - 5 and rect.x1 <= column.x1 + 5
                        and rect.intersects(figure + (-12, -12, 12, 12))):
                    figure |= rect
            if is_above:
                figure.y1 = min(figure.y1, caption.y0)
                figure += (-3, -3, 3, 0)
            else:
                figure.y0 = max(figure.y0, caption.y1)
                figure += (-3, 0, 3, 3)
            if figure.width > 60 and figure.height > 40:
                return True, figure & page.rect
        return True, cut_at_caption(caption, graphics, blocks)
    return False, None


def trim(picture, margin=8):
    """Cut off blank white borders. None if nothing is left."""
    difference = ImageChops.difference(picture, Image.new("RGB", picture.size, "white"))
    box = difference.convert("L").point(lambda value: 255 * (value > 12)).getbbox()
    if box is None:
        return None
    left, top, right, bottom = box
    return picture.crop((max(left - margin, 0), max(top - margin, 0),
                         min(right + margin, picture.width), min(bottom + margin, picture.height)))


def extract_figure(pdf):
    """Figure 1 as PNG bytes, or None if the PDF has no usable one."""
    doc = open_pdf(pdf)
    for page in doc or []:
        found, area = figure_area(page)
        if not found:
            continue
        if area is None:
            return None
        zoom = min(MAX_WIDTH / area.width, MAX_ZOOM)
        pixels = page.get_pixmap(clip=area, matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        picture = Image.open(io.BytesIO(pixels.tobytes("png"))).convert("RGB")
        picture.thumbnail((MAX_WIDTH, picture.height))  # rounding can add a pixel
        picture = trim(picture)
        if picture is None:
            return None
        out = io.BytesIO()
        picture.save(out, "PNG", optimize=True)
        return out.getvalue()
    return None
