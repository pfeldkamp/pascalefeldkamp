"""Check that a PDF is the right paper, and cut out its first figure."""

import io
import re
import unicodedata

import pymupdf
from PIL import Image, ImageChops

MAX_WIDTH = 1000  # pixels
MAX_ZOOM = 200 / 72  # 200 dpi
MAX_PAGES = 100  # anything longer is a whole volume, not a paper
TITLE_WITHIN = 500  # letters from the top of the page; real papers stay under 250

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


def words(text):
    text = re.sub(r"-\s*\n\s*", "", text)  # words split over two lines
    return re.findall(r"\w+", unicodedata.normalize("NFKD", text).lower())


def is_contents_page(text):
    """Whether the page lists several titles with page numbers, as in a proceedings volume."""
    return len(re.findall(r"(?:\.\s?){4,}\s*\d+\s*$", text, flags=re.M)) >= 2


def is_paper(pdf, title):
    """Whether this is the paper itself: its title is printed at the top of one of the first pages."""
    doc = open_pdf(pdf)
    wanted = squash(title)
    if doc is None or not wanted or len(doc) > MAX_PAGES:
        return False
    title_words = words(title)
    for page in list(doc)[:3]:
        text = page.get_text()
        if is_contents_page(text):
            continue
        if 0 <= squash(text).find(wanted) <= TITLE_WITHIN:
            return True
        # ORCID and the PDF can order the words differently.
        top = words(text[:2 * TITLE_WITHIN])
        span = len(title_words) + 2
        if len(title_words) >= 4 and any(set(title_words) <= set(top[i:i + span]) for i in range(len(top))):
            return True
    return False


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


def add_labels(figure, caption, blocks, column):
    """Include axis labels and the like: short text in the column that touches the figure."""
    for rect, text in blocks:
        if (rect != caption and len(text) < 80 and not PART_LABEL.match(text)
                and rect.x0 >= column.x0 - 5 and rect.x1 <= column.x1 + 5
                and rect.intersects(figure + (-12, -12, 12, 12))):
            figure |= rect
    return figure


def cut_at_caption(caption, graphics, blocks, column):
    """For graphics such as maps, whose hidden part runs on under the caption: the part above it."""
    if not any(g.y0 < caption.y0 - 40 and g.y1 > caption.y0 for g in graphics):
        return None
    parts = [pymupdf.Rect(g.x0, g.y0, g.x1, min(g.y1, caption.y0)) for g in graphics if g.y0 < caption.y0]
    figure = grow(max(parts, key=lambda g: g.y1), parts, blocks)
    # A frame around running text is not a figure.
    if any(len(text) > 200 and rect != caption and rect.intersects(figure) for rect, text in blocks):
        return None
    figure = add_labels(figure, caption, blocks, column)
    figure.y1 = min(figure.y1, caption.y0)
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
            figure = add_labels(figure, caption, blocks, column)
            if is_above:
                figure.y1 = min(figure.y1, caption.y0)
                figure += (-3, -3, 3, 0)
            else:
                figure.y0 = max(figure.y0, caption.y1)
                figure += (-3, 0, 3, 3)
            if figure.width > 60 and figure.height > 40:
                return True, figure & page.rect
        return True, cut_at_caption(caption, graphics, blocks, column)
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
