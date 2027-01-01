"""The strict Markdown reader (``bookport.fmt.gfm``): GitHub's additions, the GFM extensions, the CommonMark
core on a few hand-written cases, and the time it takes on hostile input.

The full conformance runs (CommonMark 0.31.2: 652 examples, GFM 0.29: 670 binding) live outside this
repository with the spec texts; the README gives the counts."""

import gc
import sys
import time

import pytest

from bookport.fmt import gfm, markdown


def html(text: str, flavour: str = "gfm") -> str:
    return gfm.to_html(text, flavour)


# --- flavours ---------------------------------------------------------------------------------------

def test_markdown_to_html_keeps_pandoc_unless_asked():
    text = '"Quotes" -- and\n\n![a figure](f.png)\n'
    assert markdown.to_html(text) == markdown.to_html(text, flavour="pandoc")
    assert "<figure>" in markdown.to_html(text) and "“" in markdown.to_html(text)
    strict = markdown.to_html(text, flavour="gfm")
    assert strict == html(text) == '<p>&quot;Quotes&quot; -- and</p>\n<p><img src="f.png" alt="a figure" /></p>\n'
    assert markdown.to_html(text, flavour="commonmark") == strict
    with pytest.raises(ValueError, match="flavour"):
        markdown.to_html(text, flavour="kramdown")


def test_commonmark_flavour_has_none_of_the_extras():
    text = "# T\n\n| a |\n|---|\n| b |\n\n~~x~~ www.example.com\n\n- [ ] t\n\n> [!NOTE]\n> n\n\nx[^1]\n\n[^1]: n\n"
    out = html(text, "commonmark")
    assert "<h1>T</h1>" in out and "<table>" not in out and "<del>" not in out and "www.example.com</p>" in out
    assert "checkbox" not in out and "markdown-alert" not in out and "footnote" not in out
    assert '<p>x<a href="n">^1</a></p>' in out  # in CommonMark, [^1]: n is a link definition
    full = html(text)
    assert '<h1 id="t">' in full and "<table>" in full and "<del>x</del>" in full
    assert 'href="http://www.example.com"' in full and "checkbox" in full and "markdown-alert-note" in full
    assert "data-footnote-ref" in full


# --- the CommonMark core, a few cases written here --------------------------------------------------

@pytest.mark.parametrize(("text", "want"), [
    ("*foo**bar**baz*\n", "<p><em>foo<strong>bar</strong>baz</em></p>\n"),
    ("***foo***\n", "<p><em><strong>foo</strong></em></p>\n"),
    ("foo*bar*\n", "<p>foo<em>bar</em></p>\n"),
    ("foo__bar__\n", "<p>foo__bar__</p>\n"),
    ("[link](</my uri>)\n", '<p><a href="/my%20uri">link</a></p>\n'),
    ("[a [b](/u)](/v)\n", '<p>[a <a href="/u">b</a>](/v)</p>\n'),
    ("[x]\n\n[X]: /url 'title'\n", '<p><a href="/url" title="title">x</a></p>\n'),
    ("    code\n", "<pre><code>code\n</code></pre>\n"),
    ("\tfoo\tbaz\n", "<pre><code>foo\tbaz\n</code></pre>\n"),
    ("- a\n- b\n\n- c\n", "<ul>\n<li>\n<p>a</p>\n</li>\n<li>\n<p>b</p>\n</li>\n<li>\n<p>c</p>\n</li>\n</ul>\n"),
    ("> foo\n---\n", "<blockquote>\n<p>foo</p>\n</blockquote>\n<hr />\n"),
    ("<div>\n*raw*\n</div>\n", "<div>\n*raw*\n</div>\n"),
    ("`` a`b ``\n", "<p><code>a`b</code></p>\n"),
    ("&#X22; &copy &MadeUp;\n", "<p>&quot; &amp;copy &amp;MadeUp;</p>\n"),
])
def test_commonmark_core(text, want):
    assert html(text, "commonmark") == want


# --- GitHub's additions -----------------------------------------------------------------------------

def test_alerts_of_all_five_kinds():
    for kind in ("NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION"):
        out = html(f"> [!{kind}]\n> Read this.\n")
        assert out == (f'<div class="markdown-alert markdown-alert-{kind.lower()}">\n'
                       f'<p class="markdown-alert-title">{kind.title()}</p>\n<p>Read this.</p>\n</div>\n')
    assert "markdown-alert-tip" in html("> [!tip]\n> lower case works too\n")
    two = html("> [!WARNING]\n> One.\n>\n> Two.\n")
    assert two.count("<p>") == 2 and two.endswith("</div>\n")


def test_what_is_not_an_alert():
    assert html("> [!NOTE]\n") == "<blockquote>\n<p>[!NOTE]</p>\n</blockquote>\n"  # nothing in it
    assert "markdown-alert" not in html("> [!NOTE] text on the marker line\n")
    assert "markdown-alert" not in html("> [!HINT]\n> unknown kind\n")
    assert "markdown-alert" not in html("- > [!NOTE]\n  > inside a list\n")  # alerts cannot be nested


def test_footnotes_numbered_by_first_call_and_listed_at_the_end():
    r = gfm.render("A[^b] and B[^a] and A again[^b]; [^none] stays.\n\n[^a]: Note a.\n[^b]: Note b.\n\n"
                   "    Second paragraph of b.\n[^unused]: Never called.\n")
    out = r.html
    assert r.footnotes == 2
    assert ('A<sup><a href="#fn-b" id="fnref-b" data-footnote-ref="" aria-describedby="footnote-label">1</a></sup>'
            in out)
    assert 'B<sup><a href="#fn-a" id="fnref-a" data-footnote-ref=""' in out and ">2</a></sup>" in out
    assert 'id="fnref-b-2"' in out and "[^none] stays." in out and "Never called" not in out
    notes = out[out.index('<section class="footnotes" data-footnotes="">'):]
    assert notes.index('<li id="fn-b">') < notes.index('<li id="fn-a">')
    assert ('<p>Second paragraph of b. <a href="#fnref-b" class="data-footnote-backref" data-footnote-backref="" '
            'aria-label="Back to reference 1">↩</a> <a href="#fnref-b-2"') in notes
    assert '↩<sup class="footnote-ref">2</sup></a></p>' in notes
    assert '<h2 id="footnote-label" class="sr-only">Footnotes</h2>' in notes


def test_a_footnote_can_call_another():
    out = html("x[^1]\n\n[^1]: one[^2]\n[^2]: two\n")
    assert out.count("<li id=") == 2 and 'id="fn-2"' in out


def test_heading_ids_follow_githubs_rules():
    r = gfm.render("# Hello, World!\n\n## Hello, World!\n\n## Hello, World!\n\n### Café & *em* `code`\n\n"
                   "Setext\n------\n\n# -dash_under-\n")
    ids = [h.id for h in r.headings]
    assert ids == ["hello-world", "hello-world-1", "hello-world-2", "café--em-code", "setext", "-dash_under-"]
    assert '<h1 id="hello-world">Hello, World!</h1>' in r.html
    assert r.headings[3].text == "Café & em code" and r.headings[4].line == 9


def test_task_items_carry_their_source_line():
    text = "Intro\n\n- [ ] first\n- [x] second\n  - [X] nested\n- plain\n1. [ ] numbered\n\n- [ ]no space\n- [ ]\n"
    r = gfm.render(text)
    assert [(t.line, t.checked) for t in r.tasks] == [(3, False), (4, True), (5, True), (7, False)]
    lines = text.split("\n")
    assert all("[" in lines[t.line - 1] for t in r.tasks)
    assert ('<li class="task-list-item"><input type="checkbox" class="task-list-item-checkbox" disabled="" '
            'data-source-line="3" /> first</li>') in r.html
    assert 'checked="" data-source-line="4"' in r.html and '<ul class="contains-task-list">' in r.html
    assert "<li>[ ]no space</li>" in r.html and "<li>[ ]</li>" in r.html


def test_top_level_blocks_carry_their_source_lines_and_html_offsets():
    """For a viewer that scrolls the source and the page together: each top-level block's first and last line,
    and where its HTML starts (a block that writes nothing, like a link definition, shares the next offset)."""
    text = ("# Title\n\nPara one\nlazy two\n\n- a\n- b\n\n  b more\n\n[ref]: /x\n\n> quote\ncontinued\n\n"
            "```py\ncode\n\n```\n\n| a |\n|---|\n| 1 |\n\n<div>\nraw\n</div>\n\nend[^n]\n\n[^n]: note\n")
    r = gfm.render(text)
    assert [(a, b) for a, b, _ in r.blocks] == [(1, 1), (3, 4), (6, 9), (11, 11), (13, 14), (16, 19), (21, 23),
                                                 (25, 27), (29, 29)]
    starts = [r.html[o:o + 4] for _, _, o in r.blocks]
    assert starts == ["<h1 ", "<p>P", "<ul>", "<blo", "<blo", "<pre", "<tab", "<div", "<p>e"]
    assert r.blocks[2][2] < r.blocks[3][2] == r.blocks[4][2]  # the definition writes nothing
    assert "footnotes" in r.html[r.blocks[-1][2]:]  # the footnotes come after the last block
    assert gfm.render("").blocks == ()


def test_a_task_in_a_loose_list_sits_inside_its_paragraph():
    out = html("- [x] a\n\n- [ ] b\n")
    assert '<li class="task-list-item">\n<p><input type="checkbox"' in out


def test_strikethrough_with_one_or_two_tildes():
    assert html("~one~ ~~two~~ ~~~three~~~ ~~mixed~\n") == (
        "<p><del>one</del> <del>two</del> ~~~three~~~ ~~mixed~</p>\n")


def test_strong_inside_strong_is_written_once_as_on_github():
    assert html("****foo****\n") == "<p><strong>foo</strong></p>\n"
    assert html("__foo, __bar__, baz__\n") == "<p><strong>foo, bar, baz</strong></p>\n"
    assert html("****foo****\n", "commonmark") == "<p><strong><strong>foo</strong></strong></p>\n"
    assert html("**a *b **c** d* e**\n") == "<p><strong>a <em>b <strong>c</strong> d</em> e</strong></p>\n"


def test_raw_html_is_passed_on_and_listed_with_its_lines():
    r = gfm.render("Text\n\n<div class=\"x\">\nblock\n</div>\n\nInline <b>bold</b>\nand <script>x()</script>.\n")
    assert r.raw_html == [(3, '<div class="x">\nblock\n</div>'), (7, "<b>"), (7, "</b>"), (8, "<script>"),
                          (8, "</script>")]
    assert "Inline <b>bold</b>" in r.html
    assert "&lt;script>x()&lt;/script>" in r.html  # GFM's filter


def test_tagfilter_covers_its_nine_tags_in_blocks_and_inline():
    for tag in ("title", "textarea", "style", "xmp", "iframe", "noembed", "noframes", "script", "plaintext"):
        assert f"&lt;{tag}>" in html(f"a <{tag}> b\n") and f"&lt;/{tag}>" in html(f"a </{tag}> b\n")
    assert html("<iframe src=x>\n") == "&lt;iframe src=x>\n"
    assert html("<strong> <em>\n") == "<p><strong> <em></p>\n"
    assert html("<script>\n", "commonmark") == "<script>\n"
    # for a caller that cleans the page itself and would rather remove such tags whole
    assert gfm.to_html("a <iframe src=x> b\n", tagfilter=False) == "<p>a <iframe src=x> b</p>\n"


def test_emoji_codes_stay_text():
    assert html(":smile: :+1:\n") == "<p>:smile: :+1:</p>\n"


# --- the GFM extensions -----------------------------------------------------------------------------

def test_tables():
    out = html("| a | b | c |\n|:--|:-:|--:|\n| 1 | `\\|` | **3** |\n| only one |\n")
    assert '<th align="left">a</th>' in out and '<th align="center">b</th>' in out and '<th align="right">c</th>' in out
    assert "<td align=\"center\"><code>|</code></td>" in out and "<strong>3</strong>" in out
    assert out.count("<tr>") == 3 and '<td align="center"></td>' in out
    assert "<tbody>" not in html("| a |\n|---|\n")
    assert "<table>" not in html("| a | b |\n|---|\n")  # cell counts differ
    para_then_table = html("intro text\n| a |\n|---|\n| b |\n")
    assert para_then_table.startswith("<p>intro text</p>\n<table>")


def test_extended_autolinks():
    out = html("See www.example.com/a_(b), https://x.org/q?a=1. or (ftp://f.example.org) and me+x@mail.example.org.\n")
    assert '<a href="http://www.example.com/a_(b)">www.example.com/a_(b)</a>' in out
    assert '<a href="https://x.org/q?a=1">https://x.org/q?a=1</a>.' in out
    assert '(<a href="ftp://f.example.org">ftp://f.example.org</a>)' in out
    assert '<a href="mailto:me+x@mail.example.org">me+x@mail.example.org</a>.' in out
    assert "<a " not in html("`www.example.com` and x_www.example.com\n").replace("<a href", "")
    assert html("[www.example.com](/x)\n") == '<p><a href="/x">www.example.com</a></p>\n'


# --- hostile input ----------------------------------------------------------------------------------

def test_deep_nesting_stays_below_the_recursion_limit():
    deep = sys.getrecursionlimit() * 4
    for text in ("> " * deep + "x\n", "- " * deep + "x\n", "*a " * deep + "b" + " c*" * deep,
                 "[" * deep + "x" + "](/u)" * deep, "![" * deep + "x" + "](/u)" * deep, "_" * deep + "x" + "_" * deep):
        r = gfm.render(text)
        assert r.html
    assert html("> " * 1000 + "x\n").count("<blockquote>") == 128  # deeper > markers are text


def _time(text: str) -> float:
    gc.collect()
    gc.disable()  # the collector's pauses are not the reader's work
    try:
        best = 1e9
        for _ in range(3):
            t0 = time.perf_counter()
            gfm.to_html(text)
            best = min(best, time.perf_counter() - t0)
        return best
    finally:
        gc.enable()


PATHOLOGICAL = {
    "deep >": (lambda n: "> " * n + "a\n", 40_000),
    "deep > on many lines": (lambda n: "".join("> " * (k % 120) + "a\n" for k in range(n)), 400),
    "deep lists": (lambda n: "- " * n + "a\n" + "  " * 20 + "b\n", 40_000),
    "* openers": (lambda n: "*a " * n, 6_000),
    "* run against * run": (lambda n: "*" * n + "a" + "*" * n, 20_000),
    "_ inside words": (lambda n: "a_" * n, 20_000),
    "*_ alternating": (lambda n: "*_" * n + "a" + "_*" * n, 3_000),
    "~ runs": (lambda n: "~~a " * n + "~a " * n, 3_000),
    "[ unclosed": (lambda n: "[" * n + "a", 20_000),
    "[ nested": (lambda n: "[" * n + "a" + "](/u)" * n, 6_000),
    "[a](b repeated": (lambda n: "[a](b" * n, 3_000),
    "![[ nested": (lambda n: "![[" * n + "a" + "]]" * n, 4_000),
    "](": (lambda n: "[" * n + "](" * n, 4_000),
    "` runs": (lambda n: "`a``" * n, 10_000),
    "< tags": (lambda n: "<a " * n, 6_000),
    "<!-- unclosed": (lambda n: "x " + "<!--" * n, 10_000),  # in a paragraph: a line starting <!-- is an HTML block
    "<? <![CDATA[ <!X unclosed": (lambda n: "x " + "<?<![CDATA[<!X" * n, 4_000),
    "<a b=' unclosed": (lambda n: "<a b='" * n, 6_000),
    "link reference flood": (lambda n: "".join(f"[r{k}]: /u{k}\n" for k in range(n)) + "\n" + " ".join(f"[r{k}]" for k in range(n)),
                             2_000),
    "footnote flood": (lambda n: "".join(f"x[^{k}] " for k in range(n)) + "\n\n" + "".join(f"[^{k}]: n\n" for k in range(n)),
                       2_000),
    "autolink in a long word": (lambda n: "a_" * n + "@x.org", 20_000),
}


@pytest.mark.parametrize("kind", list(PATHOLOGICAL))
def test_pathological_input_takes_linear_time(kind):
    """Twice the input may take at most 2.5 times as long (a quadratic rule takes 4 times)."""
    make, n = PATHOLOGICAL[kind]
    for attempt in range(3):  # a busy machine can slow one measurement: measure again before failing
        t1, t2, t4 = (_time(make(n * m)) for m in (1, 2, 4))
        worst = max(t2 / t1, t4 / t2)
        if worst <= 2.5:
            break
    assert worst <= 2.5, f"{kind}: {t1 * 1000:.1f} / {t2 * 1000:.1f} / {t4 * 1000:.1f} ms for n, 2n, 4n"
