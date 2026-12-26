import io

import pymupdf
import pytest
from PIL import Image, ImageChops

import figures

COLOURS = {"red": (1, 0, 0), "blue": (0, 0, 1), "green": (0, 1, 0)}
PROSE = "This is ordinary running text that fills the column of the paper. " * 6
LEFT, RIGHT = (50, 285), (310, 545)  # columns of a two-column page


class Paper:
    """Builds a small PDF, page by page."""

    def __init__(self):
        self.doc = pymupdf.open()
        self.page()

    def page(self):
        self.current = self.doc.new_page(width=595, height=842)
        return self

    def text(self, x, y, text, height=100, colour=(0, 0, 0)):
        left_over = self.current.insert_textbox((x[0], y, x[1], y + height), text, fontsize=9, color=colour)
        assert left_over >= 0, "the text does not fit, so nothing was written"
        return self

    def box(self, x, y, colour):
        self.current.draw_rect((x[0], y[0], x[1], y[1]), color=COLOURS[colour], fill=COLOURS[colour])
        return self

    def bytes(self):
        return self.doc.tobytes()


def two_columns():
    """A page whose text sits in two columns, with free space from y=100 to 400 on the left."""
    return Paper().text(LEFT, 500, PROSE, 200).text(RIGHT, 500, PROSE, 200)


def image(png):
    return Image.open(io.BytesIO(png)).convert("RGB")


def colours(png):
    pixels = image(png).getcolors(maxcolors=10**7)
    solid = {name: tuple(255 * c for c in rgb) for name, rgb in COLOURS.items()}
    return {name for name, rgb in solid.items() for _, pixel in pixels if pixel == rgb}


def test_figure_above_caption():
    pdf = Paper().box((100, 400), (100, 250), "red").text((100, 500), 260, "Figure 1: A box.").bytes()
    assert colours(figures.extract_figure(pdf)) == {"red"}


def test_figure_below_caption():
    pdf = Paper().text((100, 500), 100, "Figure 1: A box.", 20).box((100, 400), (125, 300), "red").bytes()
    assert colours(figures.extract_figure(pdf)) == {"red"}


def test_neighbouring_column_is_left_out():
    pdf = (two_columns().box((60, 275), (100, 250), "red").box((320, 535), (100, 250), "blue")
           .text(LEFT, 260, "Figure 1: A box.").bytes())
    assert colours(figures.extract_figure(pdf)) == {"red"}


def test_overhanging_graphic_is_clipped():
    pdf = (two_columns().box((60, 340), (100, 250), "red").box((345, 535), (100, 250), "green")
           .text(LEFT, 260, "Figure 1: A box.").bytes())
    png = figures.extract_figure(pdf)
    assert "red" in colours(png) and "green" not in colours(png)


def test_page_wide_figure_stays_whole():
    # One drawing, red on the left and blue on the right, with a caption in the left column only.
    pdf = (two_columns().box((60, 300), (100, 250), "red").box((300, 535), (100, 250), "blue")
           .text(LEFT, 260, "Figure 1: A wide figure.").bytes())
    assert colours(figures.extract_figure(pdf)) == {"red", "blue"}


def test_graphic_that_continues_under_the_caption_is_cut_there():
    # Maps are often drawn larger than the part that shows.
    pdf = Paper().box((100, 400), (100, 450), "red").text((100, 500), 260, "Figure 1: A map.").bytes()
    picture = image(figures.extract_figure(pdf))
    assert picture.height / picture.width == pytest.approx(160 / 300, abs=0.05)


def test_labels_beside_a_cut_graphic_are_kept():
    pdf = (Paper().box((100, 300), (100, 450), "red").text((295, 400), 150, "Bergen", 20, (0, 1, 0))
           .text((100, 500), 260, "Figure 1: A map.").bytes())
    narrow = Paper().box((100, 300), (100, 450), "red").text((100, 500), 260, "Figure 1: A map.").bytes()
    assert image(figures.extract_figure(pdf)).width > image(figures.extract_figure(narrow)).width


def test_frame_around_text_is_not_a_figure():
    pdf = (Paper().box((40, 550), (60, 450), "red").text((100, 500), 80, PROSE, 150)
           .text((100, 500), 260, "Figure 1: Not here.").bytes())
    assert figures.extract_figure(pdf) is None


def test_two_part_figure_is_kept_together():
    pdf = (Paper().box((100, 400), (100, 200), "red").text((200, 400), 212, "(a) first", 20)
           .box((100, 400), (245, 345), "blue").text((200, 400), 357, "(b) second", 20)
           .text((100, 500), 380, "Figure 1: Two parts.").bytes())
    assert colours(figures.extract_figure(pdf)) == {"red", "blue"}


def test_sentence_about_figure_1_is_not_a_caption():
    pdf = (Paper().box((100, 400), (100, 250), "blue").text((100, 500), 260, "Figure 1 shows the red box.")
           .page().box((100, 400), (100, 250), "red").text((100, 500), 260, "Figure 1: The red box.").bytes())
    assert colours(figures.extract_figure(pdf)) == {"red"}


def test_figure_10_is_not_figure_1():
    pdf = Paper().box((100, 400), (100, 250), "red").text((100, 500), 260, "Figure 10: A box.").bytes()
    assert figures.extract_figure(pdf) is None


def test_no_caption():
    assert figures.extract_figure(Paper().box((100, 400), (100, 250), "red").bytes()) is None


def test_caption_without_graphic():
    assert figures.extract_figure(Paper().text((100, 500), 260, "Figure 1: Only words.").bytes()) is None


def test_width_and_margins():
    pdf = Paper().box((60, 540), (100, 250), "red").text((60, 540), 260, "Figure 1: A box.").bytes()
    picture = image(figures.extract_figure(pdf))
    assert 600 < picture.width <= 1000
    left, top, right, bottom = ImageChops.difference(
        picture, Image.new("RGB", picture.size, "white")).getbbox()
    assert max(left, top, picture.width - right, picture.height - bottom) <= 10


def test_damaged_pdf():
    assert figures.extract_figure(b"%PDF-1.7 junk") is None
    assert figures.is_paper(b"%PDF-1.7 junk", "junk") is False


def test_encrypted_pdf():
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "Figure 1: Secret")
    pdf = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
    assert figures.extract_figure(pdf) is None
    assert figures.is_paper(pdf, "Secret") is False


@pytest.mark.parametrize("printed,title,ok", [
    ("Framing the\nCanon", "Framing the Canon", True),
    ("Sentiment Anal-\nysis of Texts", "Sentiment Analysis of Texts", True),
    ("Effects of Complexity and Publicity in Reader Polarization",
     "Effects of Publicity and Complexity in Reader Polarization", True),
    ("Book of abstracts", "Some Nobel Laureates Are More Coherent Than Others", False),
    ("Says something else", "Says Who?", False),
    ("Anything", "?!", False)])
def test_is_paper(printed, title, ok):
    assert figures.is_paper(Paper().text((50, 545), 60, printed).bytes(), title) is ok


CONTENTS = "Contents\nAnother Paper ........ 3\nFraming the Canon ........ 14\nLast One ........ 30"


@pytest.mark.parametrize("pages", [
    [CONTENTS, "Another Paper"],
    [PROSE * 4 + "as shown in Framing the Canon"],
    ["Framing the Canon"] + ["text"] * 100])
def test_volumes_and_mentions_are_not_the_paper(pages):
    paper = Paper()
    for i, text in enumerate(pages):
        (paper if i == 0 else paper.page()).text((50, 545), 60, text, 700)
    assert figures.is_paper(paper.bytes(), "Framing the Canon") is False


def test_cover_page_before_the_paper_is_accepted():
    pdf = Paper().text((50, 545), 60, "Downloaded from a library").page().text((50, 545), 60, "Framing the Canon")
    assert figures.is_paper(pdf.bytes(), "Framing the Canon") is True


def test_scattered_title_words_are_not_a_title():
    text = "We use sentiment models. Our analysis covers many texts. This is good for literary studies."
    assert figures.is_paper(Paper().text((50, 545), 60, text).bytes(), "Sentiment Analysis for Literary Texts") is False
