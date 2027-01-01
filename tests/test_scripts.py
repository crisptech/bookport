"""Right-to-left text and scripts whose letters join or change places, in PDFs: the order of a line, joined letters, lists and
tables that read from the right, and what a PDF reader gives back."""

import itertools
import re

import pytest

import bookport
from bookport.metafile import shape
from bookport.pdf import scripts, typeset

pdfium = pytest.importorskip("pypdfium2")
typeport = scripts._typeport()
shaping = pytest.mark.skipif(typeport is None or not typeport.find_font("Nirmala UI") or not typeport.find_font("Leelawadee UI"),
                             reason="needs typeport and Windows' fonts for Hindi and Thai")
arabic = pytest.mark.skipif(not any(typeset.Fonts().opened(p) for p in scripts.fonts_for("م")), reason="no font with Arabic letters")


def line(text: str, rtl: bool) -> str:
    return "".join(text[i] for i in shape.visual_order(text, rtl))


@pytest.mark.parametrize("text,rtl,want", [  # Qt's order for each of them
    ("السعر 12.5 ريال", True, "لاير 12.5 رعسلا"), ("الساعة 10:30", True, "10:30 ةعاسلا"), ("מחיר 50% הנחה", True, "החנה 50% ריחמ"),
    ("סך $12 נטו", True, "וטנ $12 ךס"), ("abc שלום 12, def", False, "abc 12 םולש, def"), ("שלום (abc) אב", True, "בא )abc( םולש"),
    ("אב-12+3", True, "12+3-בא"), ("مرحبا 12-3", True, "3-12 ابحرم"), ("a ב 1/2 c", False, "a 1/2 ב c"), ("12 - 13 אב", True, "בא 13 - 12"),
    ("abc (אב) d", False, "abc (בא) d"), ("(אב) abc", False, "(בא) abc"), ("a (b אב) c", True, "c )בא b( a"), ("plain text, 1.5", False, "plain text, 1.5")])
def test_a_lines_order(text, rtl, want):
    assert line(text, rtl) == want


def test_a_metafiles_brackets_are_turned_round():
    assert shape.displayed("שלום (abc) 5", True) == ("שלום )abc( 5", shape.visual_order("שלום (abc) 5", True))
    assert shape.displayed("a (b) שלום", False)[0] == "a (b) שלום"


def test_persian_and_urdu_letters_join_like_arabic_ones():
    def forms(text):
        return shape.shape(text, [1.0] * len(text))[0]
    assert forms("پارسی") == "\ufb58\ufe8e\ufead\ufeb3\ufbfd"
    assert forms("گفتگو") == "\ufb94\ufed4\ufe98\ufb95\ufeee"
    assert forms("می\u200cخ")[:2] == "\ufee3\ufbfd"  # what follows a non-joiner starts a new joining
    assert forms("سلام") == "\ufeb3\ufefc\ufee1" and forms("على") == "\ufecb\ufee0\ufef0"
    assert forms("ىب") == "\ufeef\ufe8f"  # alef maksura ends its word, whatever follows
    assert len(shape._FORMS) == 77 and shape._FORMS["ب"] == [0xFE8F, 0xFE90, 0xFE91, 0xFE92] and shape._FORMS["ا"] == [0xFE8D, 0xFE8E]


def pdf(tmp_path, html: str, **options):
    src, dst = tmp_path / "a.html", tmp_path / f"{len(list(tmp_path.iterdir()))}.pdf"  # the reader keeps the one before open
    src.write_text(f"<html><head><title>t</title></head><body>{html}</body></html>", encoding="utf-8")
    bookport.convert(src, dst, page_size="a5", **options)
    return pdfium.PdfDocument(dst)[0]


def said(page) -> str:
    return page.get_textpage().get_text_bounded().replace("\r\n", "\n").replace("\r", "")


def body(text) -> list[int]:
    """The characters above the page's number."""
    return [i for i in range(text.count_chars()) if text.get_charbox(i)[1] > typeset.MARGINS["a5"][2]]


def box_top(page, word: str) -> float:
    text = page.get_textpage()
    return text.get_charbox(text.search(word).get_next()[0])[1]


def box(page, word: str) -> tuple[float, float]:
    """The left and right end of a word on the page."""
    text = page.get_textpage()
    found = text.search(word).get_next()
    assert found, word
    boxes = [text.get_charbox(i) for i in range(found[0], found[0] + found[1])]
    return min(b[0] for b in boxes), max(b[2] for b in boxes)


@arabic
def test_an_arabic_paragraph_stands_at_the_right_and_reads_back_as_typed(tmp_path):
    page = pdf(tmp_path, "<p>العملاء الأول لا إله</p><p>English</p><p dir='ltr'>مرحبا</p><p align='left' style='text-align:left'>سلام</p>")
    text = said(page)
    assert "العملاء الأول لا إله" in text
    right = page.get_width() - typeset.MARGINS["a5"][1]
    left = typeset.MARGINS["a5"][3]
    assert box(page, "العملاء")[1] == pytest.approx(right, abs=1.5)
    assert box(page, "إله")[0] < box(page, "الأول")[0] < box(page, "العملاء")[0]
    for word in ("English", "مرحبا", "سلام"):
        assert box(page, word)[0] == pytest.approx(left, abs=1.5), word


@arabic
def test_the_letters_are_drawn_joined_and_a_ligature_reads_as_its_two_letters():
    font = typeset.Fonts().for_char("م", "regular").font
    word = scripts.joined(font, "سلام")
    lam_alef = font.glyph("\ufefc")
    drawn = {code: glyph for (glyph, _advance), code in font.extra.items()}
    assert [drawn.get(g, g) for g in word.glyphs] == [font.glyph("\ufee1"), lam_alef, font.glyph(" "), font.glyph("\ufeb3")]
    assert word.chars == ["م", "ا", "ل", "س"] and word.width == sum(map(font.advance, map(font.glyph, "\ufee1\ufefc\ufeb3")))
    assert not {font.glyph("\u200c"), 0} & set(scripts.joined(font, "می\u200cخواهم").glyphs)


@arabic
def test_numbers_brackets_and_latin_words_in_arabic(tmp_path):
    page = pdf(tmp_path, "<p>السعر 12.5 (خصم) Office</p>")
    x = [box(page, w)[0] for w in ("Office", "خصم", "12.5", "السعر")]
    assert x == sorted(x)
    text = page.get_textpage()
    order = sorted((text.get_charbox(i)[0], text.get_text_range(i, 1)) for i in body(text) if text.get_text_range(i, 1) in "12.5")
    assert "".join(c for _x, c in order).strip() == "12.5"


@arabic
def test_lists_and_tables_read_from_the_right(tmp_path):
    page = pdf(tmp_path, "<ol><li>الأول</li></ol><ol><li>First</li></ol><table><tr><td>أحمد</td><td>25</td></tr></table>"
                         "<table><tr><td>Tom</td><td>77</td></tr></table>")
    text = page.get_textpage()
    ones = sorted(text.get_charbox(i)[0] for i in body(text) if text.get_text_range(i, 1) == "1")
    assert ones[0] < box(page, "First")[0] and ones[1] > box(page, "الأول")[1]
    assert box(page, "25")[1] < box(page, "أحمد")[0] and box(page, "Tom")[1] < box(page, "77")[0]
    assert box(page, "أحمد")[1] == pytest.approx(page.get_width() - typeset.MARGINS["a5"][1] - 3, abs=1.5)


@arabic
def test_justified_arabic_fills_its_lines_and_ends_at_the_left(tmp_path):
    page = pdf(tmp_path, "<p style='text-align:justify'>" + "والعرض متاح لجميع العملاء في المتجر الكبير " * 4 + "</p>")
    text = page.get_textpage()
    ends = []
    height = 1e9
    for a, b, c, d in sorted((text.get_rect(i) for i in range(text.count_rects())), key=lambda r: -(r[1] + r[3])):
        if (b + d) / 2 < typeset.MARGINS["a5"][2]:
            continue  # the page's number
        if height - (b + d) / 2 > 8:
            ends.append([a, c])
            height = (b + d) / 2
        ends[-1] = [min(ends[-1][0], a), max(ends[-1][1], c)]
    left, right = typeset.MARGINS["a5"][3], page.get_width() - typeset.MARGINS["a5"][1]
    assert len(ends) >= 2 and all(r == pytest.approx(right, abs=2) for _l, r in ends)
    assert all(a == pytest.approx(left, abs=2) for a, _r in ends[:-1]) and ends[-1][0] > left + 5


HINDI = "हिन्दी में क्षिप्र भाषा है।"
THAI = "ภาษาไทยเขียนติดกันโดยไม่มีการเว้นวรรคระหว่างคำทำให้การตัดบรรทัดต้องใช้พจนานุกรมช่วยในการแบ่งคำให้ถูกต้อง"


@shaping
def test_hindi_and_thai_are_shaped_and_read_back_as_typed(tmp_path):
    page = pdf(tmp_path, f"<h1>{HINDI}</h1><p>a <b>{HINDI}</b> b</p><p>{THAI}</p>")
    text = said(page)
    assert text.count(HINDI) == 2 and f"a {HINDI} b" in text
    assert THAI in text.replace("\n", "")
    parts = [p for p in text.split("\n") if p and p in THAI]
    assert len(parts) >= 2
    cuts = [i for i, b in enumerate(typeport.line_breaks(THAI, words=True), 1) if b]
    if len(cuts) > 1:
        assert all(end in cuts for end in itertools.accumulate(map(len, parts)))  # lines end between words


@shaping
def test_a_shaped_words_glyphs_stand_where_the_engine_puts_them():
    font = typeset.Fonts().for_char("क", "regular").font
    font.shaper = None
    word = scripts.shaped(font, "कि")
    assert word.chars[-1] == "क" and "".join(word.syllables) == "कि" and len(word.glyphs) == 2  # the vowel sign is drawn first
    assert word.places == [(g[1], g[2], g[3]) for g in typeport.Font(data=font.data).shape_script("कि")]
    setter = typeset.Typesetter.__new__(typeset.Typesetter)
    slot = typeset.Slot("F1", font)
    mark = scripts.shaped(slot.font, "ก่") if font.has("ก") else None
    assert mark is None
    ops = b"".join(setter.placed(typeset.Item("text", "कि", slot, 10.0, word=word), 50.0, 60.0, 2)).decode()
    assert "<FEFF0915093F00200020>" in ops and "1 0 0 1 50 60 Tm" in ops and re.search(r"<(....)\1>\] TJ\nEMC", ops)


@shaping
def test_a_raised_mark_is_an_object_of_its_own_that_starts_with_the_word():
    font = typeset.Fonts().for_char("ก", "regular").font
    word = scripts.Word([10, 11, 12], ["a", "b", "c"], 1500, [(500, 0, 0), (0, -100, 200), (1000, 0, 0)])
    setter = typeset.Typesetter.__new__(typeset.Typesetter)
    ops = b"".join(setter.placed(typeset.Item("text", "abc", typeset.Slot("F1", font), 10.0, word=word), 50.0, 60.0)).decode()
    unit = 1000 / font.units
    starts = [tuple(map(float, m)) for m in re.findall(r"1 0 0 1 (\S+) (\S+) Tm", ops)]
    assert starts == [(50, 60), (50, pytest.approx(60 + 2 * unit, abs=0.01)), (50, 60)]
    space, room = font.glyph(" "), round(font.advance(font.glyph(" ")) * unit)
    backs = re.findall(rf"<{space:04X}> (\S+?)<00(0B|0C)>", ops)
    assert [round(room - float(b)) for b, _g in backs] == [round(400 * unit), round(500 * unit)]  # where each glyph begins


@shaping
def test_a_word_too_long_for_its_line_is_cut_between_syllables(tmp_path):
    page = pdf(tmp_path, "<table><tr>" + f"<td>{'क्षिप्र' * 14}</td>" * 3 + "</tr></table>")
    lines = [w for w in re.split(r"\s", said(page)) if "क्ष" in w]
    assert len(lines) > 3 and "".join(lines) == "क्षिप्र" * 42 and all(re.fullmatch("(क्षि|प्र)+", w) for w in lines)
    for size in range(17, 25):
        lines = [w for w in re.split(r"\s", said(pdf(tmp_path, f"<p style='font-size:{size}px'>{'क्षिप्र' * 40}</p>"))) if "क्ष" in w]
        assert len(lines) > 2 and all(re.fullmatch("(क्षि|प्र)+", w) for w in lines), size


def ink(page) -> list[tuple]:
    """What the paragraph draws: its picture, cut to its ink."""
    picture = page.render(scale=4).to_pil().convert("L").point(lambda v: 255 - v)
    picture = picture.crop((0, 0, picture.width, int(picture.height - 4 * typeset.MARGINS["a5"][2])))
    found = picture.crop(picture.getbbox())
    return [found.size, found.tobytes()]


@arabic
def test_what_is_drawn_is_the_joined_form(tmp_path):
    """The letters against the same forms asked for by their own characters."""
    for letters, forms in (("لا", "\ufefb"), ("سلام", "\ufeb3\ufefc\ufee1"), ("ه\u200d", "\ufeeb")):
        assert ink(pdf(tmp_path, f"<p>{letters}</p>")) == ink(pdf(tmp_path, f"<p>{forms}</p>")), forms
    assert ink(pdf(tmp_path, "<p>لا</p>")) != ink(pdf(tmp_path, "<p>\ufee1</p>"))


def test_a_paragraph_reads_as_it_says_else_as_its_first_letter_does(tmp_path):
    left, right = typeset.MARGINS["a5"][3], typeset.MARGINS["a5"][1]
    page = pdf(tmp_path, "<p dir='rtl'>Alpha</p><p>Beta שלום</p><p dir='auto'>12 Gamma</p>")
    assert box(page, "Alpha")[1] == pytest.approx(page.get_width() - right, abs=1.5)
    assert box(page, "Beta")[0] == pytest.approx(left, abs=1.5) and box(page, "12 Gamma")[0] == pytest.approx(left, abs=1.5)
    assert box(page, "Beta")[1] < box(page, "שלום")[0]


def test_start_and_end_an_indent_and_a_list_from_the_right(tmp_path):
    left, right = typeset.MARGINS["a5"][3], typeset.MARGINS["a5"][1]
    long = "word " * 40
    page = pdf(tmp_path, f"<div dir='rtl'><p style='text-align:start'>Start</p><p style='text-align:end'>End</p>"
                         f"<p style='text-indent:3em;text-align:justify'>First {long}</p></div>")
    edge = page.get_width() - right
    assert box(page, "Start")[1] == pytest.approx(edge, abs=1.5) and box(page, "End")[0] == pytest.approx(left, abs=1.5)
    text = page.get_textpage()
    top = box_top(page, "First")
    row = [text.get_charbox(i) for i in body(text) if abs(text.get_charbox(i)[1] - top) < 6]
    assert min(b[0] for b in row) == pytest.approx(left, abs=1.5) and 25 < edge - max(b[2] for b in row) < 45
    page = pdf(tmp_path, f"<ul dir='rtl'><li style='text-align:left'>Item {long}</li></ul>")
    text = page.get_textpage()
    assert min(text.get_charbox(i)[0] for i in body(text)) == pytest.approx(left, abs=1.5)


def test_a_cell_of_digits_reads_as_its_table_does(tmp_path):
    page = pdf(tmp_path, "<table><tr><td>שם</td><td>גיל מאוד ארוך</td></tr><tr><td>דן</td><td>25</td></tr></table>")
    assert box(page, "25")[1] == pytest.approx(box(page, "גיל")[1], abs=1.5)


def test_signs_and_brackets_drawn_letter_by_letter_are_turned_round():
    assert scripts.arrange(["אב", " (x)?! "], [True, False], True) == [
        (1, " !?(", False), (1, "x) ", False), (0, "אב", True)]
    assert scripts.arrange(["a", " <", "אב"], [False, False, True], False) == [(0, "a", True), (1, " <", True), (2, "אב", True)]
    setter = typeset.Typesetter.__new__(typeset.Typesetter)
    slot = typeset.Fonts().for_char("x", "regular")
    line = typeset.Line([typeset.Item("text", "(x)", slot, 10.0, 99.0)], 99.0, 0, 10, 3, True)
    line.rtl = True
    assert "".join(it.text for it in setter.arranged(line)) == "(x)" and line.width == pytest.approx(slot.font.width("(x)", 10.0), abs=0.2)


def test_without_typeport_the_letters_still_come(tmp_path, monkeypatch):
    monkeypatch.setattr(scripts, "_typeport", lambda: None)
    if not any(typeset.Fonts().opened(p) for p in scripts.fonts_for("क")):
        pytest.skip("no font with Hindi letters")
    assert "भाषा" in said(pdf(tmp_path, "<p>भाषा</p>")).replace(" ", "")
    assert scripts.letters("कि\u200dab") == ["कि\u200d", "a", "b"]


def test_plain_text_is_drawn_as_before(tmp_path, monkeypatch):
    """Text of no such script never reaches this code."""
    def never(*_a):
        raise AssertionError
    for name in ("split", "arrange", "joined", "shaped"):
        monkeypatch.setattr(scripts, name, never)
    assert "Plain text, naïve café 売上" in said(pdf(tmp_path, "<p>Plain text, naïve café 売上</p><ul><li>one</li></ul>"))
