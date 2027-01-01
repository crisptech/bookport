"""Markdown as GitHub shows it: CommonMark 0.31.2, the GFM 0.29 extensions and what github.com adds.

``flavour="commonmark"`` is the CommonMark core alone. ``flavour="gfm"`` adds GFM's tables, task list items,
strikethrough (``~~x~~``, and ``~x~`` as github.com takes it), extended autolinks and the disallowed raw HTML
filter, then github.com's alerts (``> [!NOTE]``), footnotes and heading ids. Written from the two spec texts
and GitHub's public writing guides only.

Every step is iterative (nothing recurses, so no input reaches Python's recursion limit), and the rules that
go quadratic in a naive reader (emphasis runs, brackets, backtick runs, unclosed HTML, long link
destinations) keep state so the work grows linearly with the input. Block nesting stops at
``limits.MAX_DEPTH``: deeper ``>`` or list markers are text.

Raw HTML is passed through untouched apart from the GFM filter; ``Rendered.raw_html`` lists each piece
with its source line, so the caller can clean the page. Nothing here runs or fetches anything. ``:emoji:``
codes are left as text: GitHub's table of names is not part of its public docs."""

from __future__ import annotations

import re
import unicodedata
from html.entities import html5
from typing import NamedTuple

from ..limits import MAX_DEPTH

__all__ = ["FLAVOURS", "Heading", "Rendered", "Task", "render", "to_html"]

FLAVOURS = ("commonmark", "gfm")

# --- characters -----------------------------------------------------------------------------------

_PUNCT = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_ALNUM = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
_LETTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")


def _is_space(ch: str) -> bool:
    """Unicode whitespace as CommonMark counts it next to emphasis (the edge of the text counts too)."""
    return not ch or ch in " \t\n\r\f" or unicodedata.category(ch) == "Zs"


def _is_punct(ch: str) -> bool:
    """ASCII punctuation, or a Unicode punctuation or symbol character (CommonMark 0.31)."""
    return bool(ch) and (ch in _PUNCT or unicodedata.category(ch)[0] in "PS")


def _esc(s: str) -> str:
    if "&" in s:
        s = s.replace("&", "&amp;")
    if "<" in s:
        s = s.replace("<", "&lt;")
    if ">" in s:
        s = s.replace(">", "&gt;")
    if '"' in s:
        s = s.replace('"', "&quot;")
    return s


_URL_BAD = re.compile(r"%(?![0-9A-Fa-f]{2})|[^A-Za-z0-9\-_.!~*'();/?:@&=+$,#%]+")


def _url_part(m: re.Match) -> str:
    return "".join(f"%{b:02X}" for b in m.group(0).encode("utf-8", "surrogatepass"))


def _norm_url(url: str) -> str:
    """Percent-encode what may not stand in a URL; %XX already there is kept."""
    return _URL_BAD.sub(_url_part, url)


_ENTITY = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
_ENTITY_RE = re.compile(_ENTITY)
_UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])|" + _ENTITY)


def _entity(ref: str) -> str | None:
    body = ref[1:-1]
    if body[0] == "#":
        cp = int(body[2:], 16) if body[1] in "xX" else int(body[1:])  # noqa: FURB166 (base 0 refuses 0065)
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
            return "\ufffd"
        return chr(cp)
    return html5.get(body + ";")


def _unescape_one(m: re.Match) -> str:
    if m.group(1) is not None:
        return m.group(1)
    ch = _entity(m.group(0))
    return m.group(0) if ch is None else ch


def _unescape(s: str) -> str:
    """Backslash escapes and entity references, as in link destinations, titles and info strings."""
    if "\\" not in s and "&" not in s:
        return s
    return _UNESCAPE_RE.sub(_unescape_one, s)


_WS_RUN = re.compile(r"[ \t\r\n]+")


def _norm_label(s: str) -> str:
    return _WS_RUN.sub(" ", s.strip(" \t\r\n")).casefold()


_TAGFILTER = re.compile(r"<(?=/?(?:title|textarea|style|xmp|iframe|noembed|noframes|script|plaintext)(?:[\s/>]|$))", re.IGNORECASE)


def _tagfilter(html: str) -> str:
    """GFM's disallowed raw HTML: the < of these tags becomes &lt; so they cannot take over the page."""
    return _TAGFILTER.sub("&lt;", html) if "<" in html else html


# --- results --------------------------------------------------------------------------------------

class Heading(NamedTuple):
    level: int
    id: str  # "" in the commonmark flavour
    text: str
    line: int  # 1-based source line


class Task(NamedTuple):
    line: int  # 1-based source line of the task box, so a viewer can tick it in the source
    checked: bool


class Rendered(NamedTuple):
    html: str
    headings: list
    tasks: list
    raw_html: list  # (source line, HTML as written): what a caller must clean before showing the page
    footnotes: int
    # (first source line, last source line, offset in html) of each top-level block, in order: a viewer scrolls
    # the source and the page together by these (a block that writes nothing has the next one's offset)
    blocks: tuple = ()


# --- tree -----------------------------------------------------------------------------------------

class _Node:
    __slots__ = ("first", "last", "next", "parent", "prev", "t")

    def append(self, child) -> None:
        child.parent = self
        child.next = None
        child.prev = self.last
        if self.last is not None:
            self.last.next = child
        else:
            self.first = child
        self.last = child

    def unlink(self) -> None:
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last = self.prev
        self.parent = self.next = self.prev = None

    def insert_after(self, sib) -> None:
        sib.parent = self.parent
        sib.prev = self
        sib.next = self.next
        if self.next is not None:
            self.next.prev = sib
        elif self.parent is not None:
            self.parent.last = sib
        self.next = sib


class _Block(_Node):
    __slots__ = (
        "alert",
        "aligns",
        "bullet",
        "checked",
        "delim",
        "depth",
        "fence",
        "fence_len",
        "fence_offset",
        "html_type",
        "info",
        "label",
        "last_line",
        "level",
        "line",
        "lines",
        "lit",
        "marker_offset",
        "open",
        "padding",
        "removed",
        "start",
        "tight",
    )

    def __init__(self, t: str, line: int):
        self.t = t
        self.first = self.last = self.next = self.prev = self.parent = None
        self.open = True
        self.line = self.last_line = line
        self.depth = 0
        self.lines = []
        self.lit = ""
        self.removed = 0
        self.checked = None
        self.alert = None
        self.fence = ""


class _Inline(_Node):
    __slots__ = ("dest", "lit", "title")

    def __init__(self, t: str, lit: str = ""):
        self.t = t
        self.first = self.last = self.next = self.prev = self.parent = None
        self.lit = lit
        self.dest = self.title = None


# --- blocks ---------------------------------------------------------------------------------------

_MAYBE_SPECIAL = frozenset(">#`~<=-*_+0123456789|:[")
_H1 = re.compile(r"<(?:pre|script|style|textarea)(?:[ \t>]|$)", re.IGNORECASE)
_H6 = re.compile(
    r"</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|"
    r"dt|fieldset|figcaption|figure|footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|legend|li|"
    r"link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|"
    r"thead|title|tr|track|ul)(?:[ \t>]|/>|$)", re.IGNORECASE)
_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTR = r"(?:[ \t\n]+[A-Za-z_:][A-Za-z0-9_.:-]*(?:[ \t\n]*=[ \t\n]*(?:[^ \t\n\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)"
_OPEN_TAG = re.compile("<" + _TAGNAME + _ATTR + r"*[ \t\n]*/?>")
_CLOSE_TAG = re.compile("</" + _TAGNAME + r"[ \t\n]*>")
_H7 = re.compile(r"(?:<(?!(?:pre|script|style|textarea)(?![A-Za-z0-9-]))" + _TAGNAME + _ATTR + r"*[ \t]*/?>|"
                 r"</" + _TAGNAME + r"[ \t]*>)[ \t]*$", re.IGNORECASE)
_HTML_END = {1: re.compile(r"</(?:pre|script|style|textarea)>", re.IGNORECASE), 2: re.compile("-->"), 3: re.compile(r"\?>"),
             4: re.compile(">"), 5: re.compile(r"\]\]>")}
_FOOTDEF = re.compile(r"\[\^([^\[\]\s]+)\]:")
_DELIM_CELL = re.compile(r":?-+:?")


def _html_block_type(line: str, i: int) -> int:
    if _H1.match(line, i):
        return 1
    if line.startswith("<!--", i):
        return 2
    if line.startswith("<?", i):
        return 3
    if line.startswith("<![CDATA[", i):
        return 5
    if line.startswith("<!", i) and i + 2 < len(line) and line[i + 2] in _LETTERS:
        return 4
    if _H6.match(line, i):
        return 6
    if _H7.match(line, i):
        return 7
    return 0


def _atx_content(rest: str) -> str:
    s = rest.strip(" \t")
    bare = s.rstrip("#")
    if not bare:
        return ""
    if len(bare) < len(s) and bare[-1] in " \t":
        s = bare.rstrip(" \t")
    return s


def _delim_row(s: str):
    """A table's delimiter row: the alignment of each column, or None."""
    s = s.strip(" \t")
    s = s.removeprefix("|")
    s = s.removesuffix("|")
    if not s:
        return None
    aligns = []
    for part in s.split("|"):
        p = part.strip(" \t")
        if not _DELIM_CELL.fullmatch(p):
            return None
        left, right = p[0] == ":", p[-1] == ":"
        aligns.append("center" if left and right else "left" if left else "right" if right else None)
    return aligns


def _split_row(line: str) -> list[str]:
    """A table row's cells; ``\\|`` is a pipe in the cell (in code spans too)."""
    s = line.strip(" \t")
    n = len(s)
    i = 1 if s.startswith("|") else 0
    cells, cur = [], []
    trailing = False
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n:
            cur.append("|" if s[i + 1] == "|" else s[i:i + 2])
            i += 2
            continue
        if c == "|":
            cells.append("".join(cur))
            cur = []
            trailing = i == n - 1
        else:
            cur.append(c)
        i += 1
    if cur or not trailing:
        cells.append("".join(cur))
    return [c.strip(" \t") for c in cells]


def _can_contain(parent: str, child: str) -> bool:
    if parent == "list":
        return child == "item"
    if parent in ("document", "block_quote", "item", "footnote_def"):
        return child != "item"
    return False


class _BlockParser:
    """Lines into container and leaf blocks (CommonMark's first phase), keeping link and footnote definitions."""

    def __init__(self, gfm: bool, github: bool):
        self.gfm = gfm  # the GFM extensions and github.com's additions
        self.github = github  # github.com's way of writing the HTML
        self.doc = _Block("document", 1)
        self.tip = self.oldtip = self.last_matched = self.doc
        self.refs: dict[str, tuple[str, str | None]] = {}
        self.footdefs: dict[str, _Block] = {}
        self.raw: list[tuple[int, str]] = []
        self.line = ""
        self.lineno = 0
        self.offset = self.column = 0
        self.next_nonspace = self.next_nonspace_column = self.indent = 0
        self.indented = self.blank = self.partial_tab = False
        self.all_closed = True

    def parse(self, text: str) -> _Block:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if "\0" in text:
            text = text.replace("\0", "\ufffd")
        lines = text.split("\n")
        if text.endswith("\n"):
            lines.pop()
        for line in lines:
            self.incorporate(line)
        while self.tip is not None:
            self.finalize(self.tip)
        return self.doc

    # --- the line cursor
    def find_next_nonspace(self) -> None:
        line, i, cols = self.line, self.offset, self.column
        n = len(line)
        while i < n:
            c = line[i]
            if c == " ":
                cols += 1
            elif c == "\t":
                cols += 4 - cols % 4
            else:
                break
            i += 1
        self.blank = i >= n
        self.next_nonspace = i
        self.next_nonspace_column = cols
        self.indent = cols - self.column
        self.indented = self.indent >= 4

    def advance_next_nonspace(self) -> None:
        self.offset = self.next_nonspace
        self.column = self.next_nonspace_column
        self.partial_tab = False

    def advance_offset(self, count: int, columns: bool) -> None:
        line = self.line
        n = len(line)
        while count > 0 and self.offset < n:
            if line[self.offset] == "\t":
                to_tab = 4 - self.column % 4
                if columns:
                    self.partial_tab = to_tab > count
                    step = min(count, to_tab)
                    self.column += step
                    if not self.partial_tab:
                        self.offset += 1
                    count -= step
                else:
                    self.partial_tab = False
                    self.column += to_tab
                    self.offset += 1
                    count -= 1
            else:
                self.partial_tab = False
                self.offset += 1
                self.column += 1
                count -= 1

    def peek(self) -> str:
        return self.line[self.offset] if self.offset < len(self.line) else ""

    def add_line(self, b: _Block) -> None:
        if self.partial_tab:
            self.offset += 1
            text = " " * (4 - self.column % 4) + self.line[self.offset:]
        else:
            text = self.line[self.offset:]
        b.lines.append(text)
        if b.t != "code_block" or b.fence or text.strip(" \t"):
            b.last_line = self.lineno

    # --- tree building
    def add_child(self, t: str) -> _Block:
        while not _can_contain(self.tip.t, t):
            self.finalize(self.tip)
        b = _Block(t, self.lineno)
        b.depth = self.tip.depth + 1
        self.tip.append(b)
        self.tip = b
        return b

    def close_unmatched(self) -> None:
        if not self.all_closed:
            while self.oldtip is not self.last_matched:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    def incorporate(self, line: str) -> None:
        self.lineno += 1
        self.line = line
        self.offset = self.column = 0
        self.blank = self.partial_tab = False
        container = self.doc
        self.oldtip = self.tip
        while True:
            last = container.last
            if last is None or not last.open:
                break
            container = last
            self.find_next_nonspace()
            r = self.cont(container)
            if r == 0:
                continue
            if r == 2:
                return
            container = container.parent
            break
        self.all_closed = container is self.oldtip
        self.last_matched = container
        if container.t not in ("code_block", "html_block"):
            while True:
                self.find_next_nonspace()
                if not self.indented:
                    ch = line[self.next_nonspace] if self.next_nonspace < len(line) else ""
                    if ch not in _MAYBE_SPECIAL:
                        self.advance_next_nonspace()
                        break
                r = self.start(container)
                if r == 0:
                    self.advance_next_nonspace()
                    break
                container = self.tip
                if r == 2:
                    break
        if not self.all_closed and not self.blank and self.tip.t == "paragraph":
            self.tip.lines.append(line[self.offset:])  # a lazy continuation line
            self.tip.last_line = self.lineno
            return
        self.close_unmatched()
        t = container.t
        if t in ("paragraph", "code_block", "html_block"):
            self.add_line(container)
            if t == "html_block" and container.html_type <= 5 and _HTML_END[container.html_type].search(line, self.offset):
                container.last_line = self.lineno
                self.finalize(container)
        elif t == "table":
            if not self.blank and self.offset < len(line):
                container.lines.append(line[self.offset:])
                container.last_line = self.lineno
        elif self.offset < len(line) and not self.blank:
            p = self.add_child("paragraph")
            self.advance_next_nonspace()
            self.add_line(p)

    def cont(self, c: _Block) -> int:
        """Does the line go on in this open block? 0 yes, 1 no, 2 yes and the line is used up."""
        t = c.t
        if t == "block_quote":
            if not self.indented and self.next_nonspace < len(self.line) and self.line[self.next_nonspace] == ">":
                self.advance_next_nonspace()
                self.advance_offset(1, False)
                if self.peek() in (" ", "\t"):
                    self.advance_offset(1, True)
                c.last_line = self.lineno
                return 0
            return 1
        if t == "item":
            if self.blank:
                if c.first is None:
                    return 1
                self.advance_next_nonspace()
                return 0
            if self.indent >= c.marker_offset + c.padding:
                self.advance_offset(c.marker_offset + c.padding, True)
                return 0
            return 1
        if t == "code_block":
            if c.fence:
                nn = self.next_nonspace
                line = self.line
                if not self.indented and nn < len(line) and line[nn] == c.fence:
                    j = nn
                    while j < len(line) and line[j] == c.fence:
                        j += 1
                    if j - nn >= c.fence_len and not line[j:].strip(" \t"):
                        c.last_line = self.lineno
                        self.finalize(c)
                        return 2
                i = c.fence_offset
                while i > 0 and self.peek() in (" ", "\t"):
                    self.advance_offset(1, True)
                    i -= 1
                return 0
            if self.indent >= 4:
                self.advance_offset(4, True)
                return 0
            if self.blank:
                self.advance_next_nonspace()
                return 0
            return 1
        if t == "html_block":
            return 1 if self.blank and c.html_type >= 6 else 0
        if t in ("paragraph", "table"):
            return 1 if self.blank else 0
        if t == "footnote_def":
            if self.blank:
                self.advance_next_nonspace()
                return 0
            if self.indent >= 4:
                self.advance_offset(4, True)
                return 0
            return 1
        if t in ("heading", "thematic_break"):
            return 1
        return 0  # document, list

    def start(self, container: _Block) -> int:
        """A block starting here? 0 no, 1 a container (look for more), 2 a leaf."""
        line, nn = self.line, self.next_nonspace
        if self.indented:
            if self.tip.t not in ("paragraph", "table") and not self.blank:
                self.advance_offset(4, True)
                self.close_unmatched()
                self.add_child("code_block")
                return 2
            return 0
        ch = line[nn]
        if ch == ">":
            if container.depth >= MAX_DEPTH:
                return 0
            self.advance_next_nonspace()
            self.advance_offset(1, False)
            if self.peek() in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote")
            return 1
        if ch == "#":
            j = nn
            while j < len(line) and line[j] == "#" and j - nn < 7:
                j += 1
            level = j - nn
            if level <= 6 and (j == len(line) or line[j] in " \t"):
                self.close_unmatched()
                h = self.add_child("heading")
                h.level = level
                h.lit = _atx_content(line[j:])
                self.offset = len(line)
                return 2
            return 0
        if ch in ("`", "~"):
            j = nn
            while j < len(line) and line[j] == ch:
                j += 1
            if j - nn >= 3 and not (ch == "`" and line.find("`", j) >= 0):
                self.close_unmatched()
                b = self.add_child("code_block")
                b.fence = ch
                b.fence_len = j - nn
                b.fence_offset = self.indent
                self.advance_next_nonspace()
                self.advance_offset(j - nn, False)
                return 2
            return 0
        if ch == "<":
            kind = _html_block_type(line, nn)
            if kind and (kind < 7 or (container.t != "paragraph" and not (not self.all_closed and self.tip.t == "paragraph"))):
                self.close_unmatched()
                b = self.add_child("html_block")
                b.html_type = kind
                return 2
            return 0
        if self.gfm and container.t == "paragraph" and ch in ("|", ":", "-"):
            r = self.table_start(container)
            if r:
                return r
        if ch in ("=", "-") and container.t == "paragraph":
            s = line[nn:].rstrip(" \t")
            if s.count(ch) == len(s) and self.para_content(container):
                self.close_unmatched()
                container.t = "heading"
                container.level = 1 if ch == "=" else 2
                container.lit = self.para_content(container)
                container.last_line = self.lineno
                self.offset = len(line)
                return 2
        if ch in ("*", "-", "_"):
            s = line[nn:]
            k = s.count(ch)
            if k >= 3 and k + s.count(" ") + s.count("\t") == len(s):
                self.close_unmatched()
                self.add_child("thematic_break")
                self.offset = len(line)
                return 2
        if ch in ("*", "+", "-") or "0" <= ch <= "9":
            if container.depth >= MAX_DEPTH - 1:
                return 0
            data = self.list_marker(container)
            if data is None:
                return 0
            self.close_unmatched()
            tip = self.tip
            if tip.t != "list" or tip.bullet != data[0] or tip.delim != data[2]:
                lst = self.add_child("list")
                lst.bullet, lst.start, lst.delim = data[0], data[1], data[2]
            item = self.add_child("item")
            item.marker_offset, item.padding = data[3], data[4]
            return 1
        if self.gfm and ch == "[" and line.startswith("[^", nn) and container.depth < MAX_DEPTH:
            m = _FOOTDEF.match(line, nn)
            if m:
                self.close_unmatched()
                f = self.add_child("footnote_def")
                f.label = m.group(1)
                self.advance_next_nonspace()
                self.advance_offset(m.end() - nn, False)
                self.find_next_nonspace()
                self.advance_next_nonspace()
                return 1
        return 0

    def list_marker(self, container: _Block):
        """(bullet char or "", start number, delimiter, marker offset, padding) for a list item here, or None."""
        line, nn = self.line, self.next_nonspace
        ch = line[nn]
        if ch in "*+-":
            bullet, start, delim, size = ch, 1, "", 1
        else:
            j = nn
            while j < len(line) and "0" <= line[j] <= "9" and j - nn < 10:
                j += 1
            if j - nn > 9 or j >= len(line) or line[j] not in ".)":
                return None
            start = int(line[nn:j])
            if container.t == "paragraph" and start != 1:
                return None
            bullet, delim, size = "", line[j], j - nn + 1
        after = nn + size
        if after < len(line) and line[after] not in " \t":
            return None
        if container.t == "paragraph" and not line[after:].strip(" \t"):
            return None
        marker_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(size, True)
        col0, off0 = self.column, self.offset
        while self.column - col0 < 5 and self.peek() in (" ", "\t"):
            self.advance_offset(1, True)
        blank_item = self.peek() == ""
        spaces = self.column - col0
        if spaces >= 5 or spaces < 1 or blank_item:
            padding = size + 1
            self.column, self.offset, self.partial_tab = col0, off0, False
            if self.peek() in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            padding = size + spaces
        return bullet, start, delim, marker_offset, padding

    def table_start(self, container: _Block) -> int:
        line = self.line
        rest = line[self.next_nonspace:]
        aligns = _delim_row(rest)
        if aligns is None or not container.lines:
            return 0
        header = container.lines[-1]
        cells = _split_row(header)
        if len(cells) != len(aligns) or ("|" not in rest and "|" not in header):
            return 0
        self.close_unmatched()
        container.lines.pop()
        if container.lines:
            container.last_line = self.lineno - 2
            self.finalize(container)
            table = self.add_child("table")
        else:
            table = container
            table.t = "table"
        table.line = self.lineno - 1
        table.last_line = self.lineno
        table.aligns = aligns
        table.lines = [header]
        self.offset = len(line)
        return 2

    # --- definitions and closing
    def para_content(self, b: _Block) -> str:
        """The paragraph's text after the link reference definitions at its start (which are kept)."""
        text = "\n".join(s.lstrip(" \t") for s in b.lines)
        pos = 0
        while pos < len(text) and text[pos] == "[":
            end = self.refdef(text, pos)
            if end is None:
                break
            pos = end
        b.removed = text.count("\n", 0, pos)
        return text[pos:].rstrip(" \t\n")

    def refdef(self, s: str, p: int):
        n = len(s)
        j = p + 1
        while True:
            if j >= n or j - p > 1000:
                return None
            c = s[j]
            if c == "\\":
                j += 2
                continue
            if c == "[":
                return None
            if c == "]":
                break
            j += 1
        raw = s[p + 1:j]
        if len(raw) > 999 or not raw.strip(" \t\n") or j + 1 >= n or s[j + 1] != ":":
            return None
        i = _skip_sp(s, j + 2)
        if i < n and s[i] == "\n":
            i = _skip_sp(s, i + 1)
        if i >= n:
            return None
        if s[i] == "<":
            d = _angle_dest(s, i)
        else:
            d = _plain_dest(s, i)
        if d is None:
            return None
        dest, after = d
        title, end = None, None
        k = _skip_sp(s, after)
        if k < n and s[k] == "\n":
            k = _skip_sp(s, k + 1)
        if after < k < n and s[k] in "\"'(":
            t = _title(s, k)
            if t is not None:
                m = _skip_sp(s, t[1])
                if m >= n or s[m] == "\n":
                    title, end = t[0], m + 1
        if end is None:
            m = _skip_sp(s, after)
            if m < n and s[m] != "\n":
                return None
            end = m + 1
        key = _norm_label(raw)
        if key not in self.refs:
            self.refs[key] = (_unescape(dest), None if title is None else _unescape(title))
        return min(end, n)

    def finalize(self, b: _Block) -> None:
        above = b.parent
        b.open = False
        t = b.t
        if t == "paragraph":
            b.lit = self.para_content(b)
            if not b.lit:
                b.t = "refdefs"  # only link definitions: writes nothing, but still counts as a block for loose lists
        elif t == "code_block":
            lines = b.lines
            if b.fence:
                b.info = _unescape(lines[0].strip(" \t")) if lines else ""
                b.lit = "".join(s + "\n" for s in lines[1:])
            else:
                k = len(lines)
                while k and not lines[k - 1].strip(" \t"):
                    k -= 1
                b.lit = "".join(s + "\n" for s in lines[:k])
        elif t == "html_block":
            b.lit = "\n".join(b.lines)
            self.raw.append((b.line, b.lit))
        elif t == "list":
            b.tight = _tight(b)
        elif t == "table":
            self._table_rows(b)
        elif t == "footnote_def":
            self.footdefs.setdefault(_norm_label(b.label), b)
            b.unlink()
        b.lines = None
        if b.last is not None and b.last.last_line > b.last_line:
            b.last_line = b.last.last_line
        self.tip = above

    @staticmethod
    def _table_rows(b: _Block) -> None:
        ncol = len(b.aligns)
        for k, raw in enumerate(b.lines):
            cells = _split_row(raw)[:ncol]
            cells += [""] * (ncol - len(cells))
            row = _Block("table_head" if k == 0 else "table_row", b.line + (k + 1 if k else 0))
            for text, align in zip(cells, b.aligns):
                cell = _Block("table_cell", row.line)
                cell.lit = text
                cell.level = 1 if k == 0 else 0
                cell.info = align
                row.append(cell)
            b.append(row)


def _tight(lst: _Block) -> bool:
    """A list is loose when a blank line separates two of its items, or two blocks directly inside an item."""
    item = lst.first
    while item is not None:
        if item.next is not None and item.next.line > item.last_line + 1:
            return False
        sub = item.first
        while sub is not None:
            if sub.next is not None and sub.next.line > sub.last_line + 1:
                return False
            sub = sub.next
        item = item.next
    return True


def _skip_sp(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i] in " \t":
        i += 1
    return i


def _skip_ws(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i] in " \t\n":
        i += 1
    return i


def _angle_dest(s: str, i: int):
    j, n = i + 1, len(s)
    while j < n:
        c = s[j]
        if c == ">":
            return s[i + 1:j], j + 1
        if c in "\n<":
            return None
        j += 2 if c == "\\" and j + 1 < n and s[j + 1] in _PUNCT else 1
    return None


def _dest_scan(s: str, i: int) -> tuple[int, int]:
    """Where a destination without <> that starts at i ends, and the parentheses still open there."""
    depth, j, n = 0, i, len(s)
    while j < n:
        c = s[j]
        if c == "\\" and j + 1 < n and s[j + 1] in _PUNCT:
            j += 2
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            if not depth:
                break
            depth -= 1
        elif c <= " " or c == "\x7f":
            break
        j += 1
    return j, depth


def _plain_dest(s: str, i: int):
    j, depth = _dest_scan(s, i)
    return None if depth or j == i else (s[i:j], j)


def _title(s: str, k: int):
    c = s[k]
    close = ")" if c == "(" else c
    j, n = k + 1, len(s)
    while j < n:
        ch = s[j]
        if ch == "\\" and j + 1 < n and s[j + 1] in _PUNCT:
            j += 2
            continue
        if ch == close:
            return s[k + 1:j], j + 1
        if ch == "(" and close == ")":
            return None
        j += 1
    return None


# --- inlines --------------------------------------------------------------------------------------

_SPECIAL = re.compile(r"[\n\\`*_~\[\]!<&]")
_TILDES = (1, 2)  # ~x~ and ~~x~~ strike through (GFM's spec names two; github.com takes one too)
_TICKS = re.compile(r"`+")
_FOOTREF = re.compile(r"\[\^([^\[\]\s]+)\]")
_AUTO_URI = re.compile(r"<([A-Za-z][A-Za-z0-9+.\-]{1,31}:[^\x00-\x20<>\x7f]*)>")
_AUTO_MAIL = re.compile(r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
                        r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")


class _Delim:
    __slots__ = ("c", "can_close", "can_open", "idx", "n", "next", "node", "orig", "prev")


class _Bracket:
    __slots__ = ("bottom", "id", "image", "node", "prev", "start")


class _InlineParser:
    """Inline content of one block (CommonMark's second phase): a delimiter stack for emphasis and a bracket
    stack for links, each kept so that every character is looked at a bounded number of times."""

    def __init__(self, st: _BlockParser):
        self.refs, self.footdefs, self.gfm, self.raw = st.refs, st.footdefs, st.gfm, st.raw

    def parse(self, block: _Block, s: str, line: int) -> None:
        self.s, self.pos, self.block = s, 0, block
        self.delims, self.didx = None, 0
        self.brackets, self.bid, self.barrier = None, 0, 0
        self.runs, self.rptr, self.ends = None, {}, {}
        self.dwork, self.dindex = 0, None
        self.lpos, self.lline = 0, line
        n, gfm = len(s), self.gfm
        while self.pos < n:
            c = s[self.pos]
            if c == "\n":
                self.newline()
            elif c == "\\":
                self.backslash()
            elif c == "`":
                self.backticks()
            elif c == "*" or c == "_" or (c == "~" and gfm):
                self.delim(c)
            elif c == "[":
                self.open_bracket(False)
            elif c == "!" and s.startswith("[", self.pos + 1):
                self.open_bracket(True)
            elif c == "]":
                self.close_bracket()
            elif c == "<":
                self.angle()
            elif c == "&":
                self.entity()
            else:
                m = _SPECIAL.search(s, self.pos + 1)
                end = m.start() if m else n
                block.append(_Inline("text", s[self.pos:end]))
                self.pos = end
        self.process_emphasis(0)
        self.brackets = self.delims = None
        _tidy(block, gfm)

    def text(self, lit: str) -> None:
        self.block.append(_Inline("text", lit))

    def newline(self) -> None:
        self.pos += 1
        last = self.block.last
        hard = False
        if last is not None and last.t == "text" and last.lit.endswith(" "):
            stripped = last.lit.rstrip(" ")
            hard = len(last.lit) - len(stripped) >= 2
            last.lit = stripped
        self.block.append(_Inline("linebreak" if hard else "softbreak"))
        self.pos = _skip_sp(self.s, self.pos)

    def backslash(self) -> None:
        s, p = self.s, self.pos
        nx = s[p + 1] if p + 1 < len(s) else ""
        if nx == "\n":
            self.block.append(_Inline("linebreak"))
            self.pos = _skip_sp(s, p + 2)
        elif nx and nx in _PUNCT:
            self.text(nx)
            self.pos = p + 2
        else:
            self.text("\\")
            self.pos = p + 1

    def backticks(self) -> None:
        s, p = self.s, self.pos
        q, n = p, len(s)
        while q < n and s[q] == "`":
            q += 1
        size = q - p
        close = self.find_ticks(size, q)
        if close < 0:
            self.text(s[p:q])
            self.pos = q
            return
        body = s[q:close].replace("\n", " ")
        if len(body) >= 2 and body[0] == " " and body[-1] == " " and body.strip(" "):
            body = body[1:-1]
        self.block.append(_Inline("code", body))
        self.pos = close + size

    def find_ticks(self, size: int, after: int) -> int:
        """Start of the next run of exactly ``size`` backticks after ``after``, or -1. Each length keeps a
        pointer into its list of runs, so all searches together read each run once."""
        if self.runs is None:
            runs: dict[int, list[int]] = {}
            for m in _TICKS.finditer(self.s):
                runs.setdefault(m.end() - m.start(), []).append(m.start())
            self.runs = runs
        lst = self.runs.get(size)
        if not lst:
            return -1
        i = self.rptr.get(size, 0)
        while i < len(lst) and lst[i] < after:
            i += 1
        self.rptr[size] = i
        return lst[i] if i < len(lst) else -1

    def delim(self, c: str) -> None:
        s, p = self.s, self.pos
        q, n = p, len(s)
        while q < n and s[q] == c:
            q += 1
        count = q - p
        self.block.append(node := _Inline("text", s[p:q]))
        self.pos = q
        if c == "~" and count not in _TILDES:
            return
        before = s[p - 1] if p else "\n"
        after = s[q] if q < n else "\n"
        sb, sa, pb, pa = _is_space(before), _is_space(after), _is_punct(before), _is_punct(after)
        left = not sa and (not pa or sb or pb)
        right = not sb and (not pb or sa or pa)
        if c == "_":
            can_open, can_close = left and (not right or pb), right and (not left or pa)
        else:
            can_open, can_close = left, right
        if not (can_open or can_close):
            return
        d = _Delim()
        d.node, d.c, d.n, d.orig, d.can_open, d.can_close = node, c, count, count, can_open, can_close
        d.prev, d.next = self.delims, None
        if self.delims is not None:
            self.delims.next = d
        self.delims = d
        self.didx += 1
        d.idx = self.didx

    def remove_delim(self, d: _Delim) -> None:
        if d.n != d.orig:
            d.node.lit = d.c * d.n  # what is left of the run stays as text
        if d.prev is not None:
            d.prev.next = d.next
        if d.next is not None:
            d.next.prev = d.prev
        else:
            self.delims = d.prev

    def process_emphasis(self, bottom: int) -> None:
        """CommonMark's emphasis algorithm over the delimiters above ``bottom`` (an index). The lowest place an
        opener can be for each kind of closer is remembered, so runs of thousands of * stay linear."""
        closer = self.delims
        if closer is None or closer.idx <= bottom:
            return
        while closer.prev is not None and closer.prev.idx > bottom:
            closer = closer.prev
        lowest: dict[tuple, int] = {}
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            c = closer.c
            key = (c, closer.n, False) if c == "~" else (c, closer.can_open, closer.orig % 3)
            lim = max(lowest.get(key, bottom), bottom)
            op = closer.prev
            found = None
            while op is not None and op.idx > lim:
                if op.c == c and op.can_open:
                    if c == "~":
                        if op.n == closer.n:
                            found = op
                            break
                    elif not ((op.can_close or closer.can_open) and (op.orig + closer.orig) % 3 == 0
                              and not (op.orig % 3 == 0 and closer.orig % 3 == 0)):
                        found = op
                        break
                op = op.prev
            if found is None:
                lowest[key] = closer.prev.idx if closer.prev is not None else bottom
                nxt = closer.next
                if not closer.can_open:
                    self.remove_delim(closer)
                closer = nxt
                continue
            op = found
            if c == "~":
                use, kind = closer.n, "del"
            else:
                use = 2 if op.n >= 2 and closer.n >= 2 else 1
                kind = "strong" if use == 2 else "emph"
            op.n -= use
            closer.n -= use
            em = _Inline(kind)
            x = op.node.next
            while x is not None and x is not closer.node:
                nx = x.next
                x.unlink()
                em.append(x)
                x = nx
            op.node.insert_after(em)
            x = op.next
            while x is not closer:  # the delimiters inside leave the stack (each only once)
                if x.n != x.orig:
                    x.node.lit = x.c * x.n
                x = x.next
            op.next, closer.prev = closer, op
            if not op.n:
                op.node.unlink()
                self.remove_delim(op)
            if not closer.n:
                closer.node.unlink()
                nxt = closer.next
                self.remove_delim(closer)
                closer = nxt
        while self.delims is not None and self.delims.idx > bottom:
            self.remove_delim(self.delims)

    def open_bracket(self, image: bool) -> None:
        s, p = self.s, self.pos
        if not image and self.footdefs and s.startswith("^", p + 1):
            m = _FOOTREF.match(s, p)
            if m:
                key = _norm_label(m.group(1))
                if key in self.footdefs:
                    self.block.append(_Inline("footnote_ref", key))
                    self.pos = m.end()
                    return
        size = 2 if image else 1
        node = _Inline("text", s[p:p + size])
        self.block.append(node)
        b = _Bracket()
        b.node, b.image, b.start, b.prev, b.bottom = node, image, p + size, self.brackets, self.didx
        self.bid += 1
        b.id = self.bid
        self.brackets = b
        self.pos = p + size

    def close_bracket(self) -> None:
        s, p = self.s, self.pos
        after = p + 1
        op = self.brackets
        if op is None:
            self.text("]")
            self.pos = after
            return
        if not op.image and op.id <= self.barrier:  # no links inside links
            self.brackets = op.prev
            self.text("]")
            self.pos = after
            return
        dest = title = None
        end = -1
        if after < len(s) and s[after] == "(":
            r = self.link_tail(after)
            if r is not None:
                dest, title, end = r
        if end < 0:
            lab = self.label(after)
            if lab is not None and lab[0]:
                ref, e = lab
            else:
                ref = s[op.start:p] if p - op.start <= 999 else None
                e = lab[1] if lab is not None else after
            if ref is not None:
                hit = self.refs.get(_norm_label(ref))
                if hit is not None:
                    (dest, title), end = hit, e
        if end < 0:
            self.brackets = op.prev
            self.text("]")
            self.pos = after
            return
        node = _Inline("image" if op.image else "link")
        node.dest, node.title = dest, title
        x = op.node.next
        while x is not None:
            nx = x.next
            x.unlink()
            node.append(x)
            x = nx
        self.block.append(node)
        self.process_emphasis(op.bottom)
        op.node.unlink()
        self.brackets = op.prev
        if not op.image:
            self.barrier = self.bid
        self.pos = end

    def label(self, p: int):
        """A link label at p: (raw text, end); ("", end) for []; None if there is none."""
        s, n = self.s, len(self.s)
        if p >= n or s[p] != "[":
            return None
        if s.startswith("]", p + 1):
            return "", p + 2
        j = p + 1
        lim = min(n, p + 1001)
        while j < lim:
            c = s[j]
            if c == "\\":
                j += 2
                continue
            if c == "[":
                return None
            if c == "]":
                raw = s[p + 1:j]
                if j - p - 1 > 999 or not raw.strip(" \t\n"):
                    return None
                return raw, j + 1
            j += 1
        return None

    def link_tail(self, p: int):
        """``(destination "title")`` after a ]: (destination, title, end) or None."""
        s, n = self.s, len(self.s)
        i = _skip_ws(s, p + 1)
        if i >= n:
            return None
        if s[i] == ")":
            return "", None, i + 1
        d = _angle_dest(s, i) if s[i] == "<" else self.raw_dest(i)
        if d is None:
            return None
        raw, j = d
        k = _skip_ws(s, j)
        if k < n and s[k] == ")":
            return _unescape(raw), None, k + 1
        if k == j or k >= n or s[k] not in "\"'(":
            return None
        t = _title(s, k)
        if t is None:
            return None
        m = _skip_ws(s, t[1])
        if m < n and s[m] == ")":
            return _unescape(raw), _unescape(t[0]), m + 1
        return None

    def raw_dest(self, i: int):
        s, n = self.s, len(self.s)
        if self.dindex is None and self.dwork > 4 * n + 4096:
            self.build_dest_index()
        if self.dindex is not None:
            depth, stop, nse = self.dindex
            e1 = stop[i]
            k = nse[i]
            if k - 1 < e1:  # an unmatched ) ends it first
                e = k - 1
            else:
                e = e1
                if depth[e] != depth[i]:
                    return None
            return (s[i:e], e) if e > i else None
        j, depth = _dest_scan(s, i)
        self.dwork += j - i
        return (s[i:j], j) if not depth and j > i else None

    def build_dest_index(self) -> None:
        """For pathological text (thousands of ``](`` with long runs after them): paren depth before each
        character, the next space or control character, and where depth first drops below its value, so a
        destination is found in constant time instead of a scan."""
        s = self.s
        n = len(s)
        depth = [0] * (n + 1)
        d, j = 0, 0
        while j < n:
            c = s[j]
            depth[j] = d
            if c == "\\" and j + 1 < n and s[j + 1] in _PUNCT:
                depth[j + 1] = d
                j += 2
                continue
            if c == "(":
                d += 1
            elif c == ")":
                d -= 1
            j += 1
        depth[n] = d
        stop = [n] * (n + 1)
        nxt = n
        for k in range(n - 1, -1, -1):
            c = s[k]
            if c <= " " or c == "\x7f":
                nxt = k
            stop[k] = nxt
        nse = [n + 2] * (n + 1)
        st: list[int] = []
        for k in range(n, -1, -1):
            v = depth[k]
            while st and depth[st[-1]] >= v:
                st.pop()
            if st:
                nse[k] = st[-1]
            st.append(k)
        self.dindex = (depth, stop, nse)

    def find(self, marker: str, frm: int) -> int:
        """str.find, remembering the answer: searches only move forward, so an end marker that is missing
        is looked for once (thousands of unclosed ``<!--`` stay linear)."""
        q = self.ends.get(marker)
        if q is not None and (q < 0 or q >= frm):
            return q
        q = self.s.find(marker, frm)
        self.ends[marker] = q
        return q

    def raw_html_end(self, p: int) -> int:
        s, n = self.s, len(self.s)
        if p + 1 >= n:
            return -1
        c = s[p + 1]
        if c == "!":
            if s.startswith("<!--", p):
                if s.startswith(">", p + 4):
                    return p + 5
                if s.startswith("->", p + 4):
                    return p + 6
                q = self.find("-->", p + 4)
                return q + 3 if q >= 0 else -1
            if s.startswith("<![CDATA[", p):
                q = self.find("]]>", p + 9)
                return q + 3 if q >= 0 else -1
            if p + 2 < n and s[p + 2] in _LETTERS:
                q = self.find(">", p + 2)
                return q + 1 if q >= 0 else -1
            return -1
        if c == "?":
            q = self.find("?>", p + 2)
            return q + 2 if q >= 0 else -1
        if c == "/":
            m = _CLOSE_TAG.match(s, p)
        elif c in _LETTERS:
            m = _OPEN_TAG.match(s, p)
        else:
            return -1
        return m.end() if m else -1

    def angle(self) -> None:
        s, p = self.s, self.pos
        m = _AUTO_URI.match(s, p)
        dest = None
        if m:
            dest = m.group(1)
        else:
            m = _AUTO_MAIL.match(s, p)
            if m:
                dest = "mailto:" + m.group(1)
        if m:
            node = _Inline("link")
            node.dest = dest
            node.append(_Inline("text", m.group(1)))
            self.block.append(node)
            self.pos = m.end()
            return
        end = self.raw_html_end(p)
        if end > 0:
            lit = s[p:end]
            self.block.append(_Inline("html_inline", lit))
            self.lline += s.count("\n", self.lpos, p)
            self.lpos = p
            self.raw.append((self.lline, lit))
            self.pos = end
            return
        self.text("<")
        self.pos = p + 1

    def entity(self) -> None:
        m = _ENTITY_RE.match(self.s, self.pos)
        if m:
            ch = _entity(m.group(0))
            if ch is not None:
                self.text(ch)
                self.pos = m.end()
                return
        self.text("&")
        self.pos += 1


# GFM's extended autolinks, found in finished text (never inside links, code or raw HTML)
_EXT_START = re.compile(r"(?<![^\s*_~(])(?:www\.|https?://|ftp://)|@")
_LOCAL = frozenset(_ALNUM | set("._+-"))
_DOMAIN = re.compile(r"[\w-]+(?:\.[\w-]+)*")
_MAIL_DOMAIN = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+")
_PATH_END = re.compile(r"[\s<]")


def _trim_autolink(t: str) -> str:
    opens, closes = t.count("("), t.count(")")
    end = len(t)
    while end:
        c = t[end - 1]
        if c in "?!.,:*_~":
            end -= 1
        elif c == ")" and closes > opens:
            end -= 1
            closes -= 1
        elif c == ";":
            k = end - 2
            while k >= 0 and t[k] in _ALNUM:
                k -= 1
            if k >= 0 and t[k] == "&" and k < end - 2:
                end = k
            else:
                break
        else:
            break
    return t[:end]


def _ext_autolink(s: str, st: int, head: str):
    """(end, href) of the extended autolink starting at st (for an email: whose @ is at ``head``), or None."""
    if head == "@":
        return None
    m = _DOMAIN.match(s, st if head == "www." else st + len(head))
    if not m or "." not in m.group(0):
        return None
    segs = m.group(0).split(".")
    if "_" in segs[-1] or "_" in segs[-2]:
        return None
    e = _PATH_END.search(s, m.end())
    link = _trim_autolink(s[st:e.start() if e else len(s)])
    if len(link) <= len(head):
        return None
    return st + len(link), ("http://" + link if head == "www." else link)


def _autolink_text(node: _Inline, allow_start: bool) -> None:
    s = node.lit
    pos, last = 0, 0
    pieces: list[_Inline] = []
    while True:
        m = _EXT_START.search(s, pos)
        if m is None:
            break
        st = m.start()
        if m.group(0) == "@":
            # an email: its local part runs back from the @ (each stretch of text is read back once)
            at = st
            while st > last and s[st - 1] in _LOCAL:
                st -= 1
            r = None
            if st < at and (s[st - 1].isspace() or s[st - 1] in "*_~(" if st else allow_start):
                d = _MAIL_DOMAIN.match(s, at + 1)
                if d and d.group(0)[-1] not in "-_":
                    r = d.end(), "mailto:" + s[st:d.end()]
            if r is None:
                pos = at + 1
                continue
        else:
            r = None if (st == 0 and not allow_start) else _ext_autolink(s, st, m.group(0))
            if r is None:
                pos = st + 1
                continue
        end, href = r
        if st > last:
            pieces.append(_Inline("text", s[last:st]))
        link = _Inline("link")
        link.dest = href
        link.append(_Inline("text", s[st:end]))
        pieces.append(link)
        last = pos = end
    if not pieces:
        return
    if last < len(s):
        pieces.append(_Inline("text", s[last:]))
    node.lit = ""
    at = node
    for piece in pieces:
        at.insert_after(piece)
        at = piece
    node.unlink()


_AUTO_AFTER = frozenset(("softbreak", "linebreak", "emph", "strong", "del"))


def _tidy(root: _Node, gfm: bool) -> None:
    """Join neighbouring text nodes; in GFM, then find the extended autolinks in them."""
    stack = [(root, False)]
    while stack:
        parent, in_link = stack.pop()
        ch = parent.first
        while ch is not None:
            if ch.t == "text":
                nx = ch.next
                if nx is not None and nx.t == "text":
                    parts = [ch.lit]
                    while nx is not None and nx.t == "text":
                        parts.append(nx.lit)
                        after = nx.next
                        nx.unlink()
                        nx = after
                    ch.lit = "".join(parts)
                if gfm and not in_link and ch.lit:
                    prev, nxt = ch.prev, ch.next
                    _autolink_text(ch, prev is None or prev.t in _AUTO_AFTER)
                    ch = nxt
                    continue
            elif ch.first is not None:
                stack.append((ch, in_link or ch.t in ("link", "image")))
            ch = ch.next


_TASK = re.compile(r"\[([ \txX])\](?=[ \t\n])")
_ALERT = re.compile(r"\[!(note|tip|important|warning|caution)\][ \t]*(?:\n|$)", re.IGNORECASE)


def _inline_pass(doc: _Block, st: _BlockParser) -> None:
    ip = _InlineParser(st)
    gfm = st.gfm
    stack: list[_Block] = [doc, *st.footdefs.values()]
    while stack:
        b = stack.pop()
        t = b.t
        if t in ("paragraph", "heading", "table_cell"):
            if gfm and t == "paragraph":
                item = b.parent
                if item is not None and item.t == "item" and item.first is b:
                    m = _TASK.match(b.lit)
                    if m:
                        item.checked = m.group(1) in "xX"
                        item.label = b.line + b.removed  # the task box's source line
                        rest = b.lit[m.end():].lstrip(" \t\n")
                        b.removed += b.lit.count("\n", 0, len(b.lit) - len(rest))
                        b.lit = rest
            ip.parse(b, b.lit, b.line + b.removed)
            continue
        if gfm and t == "block_quote" and b.parent is doc:
            p = b.first
            if p is not None and p.t == "paragraph":
                m = _ALERT.match(p.lit)
                if m and (m.end() < len(p.lit) or p.next is not None):
                    b.alert = m.group(1).lower()
                    if m.end() < len(p.lit):
                        p.lit = p.lit[m.end():]
                        p.removed += 1
                    else:
                        p.unlink()
        ch = b.first
        while ch is not None:
            stack.append(ch)
            ch = ch.next


# --- HTML -----------------------------------------------------------------------------------------

def _plain(root: _Node) -> str:
    """The text of an inline subtree (image descriptions, heading anchors)."""
    out: list[str] = []
    n = root.first
    if n is None:
        return ""
    while True:
        t = n.t
        if t in ("text", "code"):
            out.append(n.lit)
        elif t in ("softbreak", "linebreak"):
            out.append(" ")
        if n.first is not None:
            n = n.first
            continue
        while n.next is None:
            n = n.parent
            if n is root:
                return "".join(out)
        n = n.next


def _slug(text: str) -> str:
    """GitHub's anchor rule: lower case, spaces to hyphens, other punctuation and whitespace dropped."""
    out = []
    for ch in text.strip().lower():
        if ch == " ":
            out.append("-")
        elif ch in "-_" or ch.isalnum() or unicodedata.category(ch)[0] == "M":
            out.append(ch)
    return "".join(out)


_MARK = re.compile("\x00[0-9]+\x00")
_ALERT_TITLES = {"note": "Note", "tip": "Tip", "important": "Important", "warning": "Warning", "caution": "Caution"}


class _Renderer:
    def __init__(self, st: _BlockParser, tagfilter: bool = True):
        self.gfm = st.gfm
        self.flat_strong = st.github
        self.footdefs = st.footdefs
        self.filter = _tagfilter if st.gfm and tagfilter else (lambda h: h)
        self.out: list[str] = []
        self.headings: list[Heading] = []
        self.tasks: list[Task] = []
        self.slugs: set[str] = set()
        self.fn_order: list[str] = []
        self.fn_num: dict[str, int] = {}
        self.fn_count: dict[str, int] = {}
        self.backref_para = None
        self.blocks: list[tuple[int, int, int]] = []

    def run(self, doc: _Block) -> str:
        top: list[tuple[int, int, int]] = []  # (first line, last line, index into out)
        node = doc.first
        while node is not None:
            top.append((node.line, node.last_line, len(self.out)))
            if self.enter(node):
                self.walk(node)
                self.exit(node)
            node = node.next
        if self.fn_order:
            self.footnotes()
        offsets = [0]
        for piece in self.out:
            offsets.append(offsets[-1] + len(piece))
        self.blocks = [(a, b, offsets[k]) for a, b, k in top]
        return "".join(self.out)

    def walk(self, root: _Node) -> None:
        node = root.first
        if node is None:
            return
        entering = True
        while True:
            if entering:
                if self.enter(node):
                    if node.first is not None:
                        node = node.first
                        continue
                    self.exit(node)
            else:
                self.exit(node)
            if node.next is not None:
                node = node.next
                entering = True
            else:
                node = node.parent
                if node is root:
                    return
                entering = False

    def _tight_para(self, n: _Node) -> bool:
        item = n.parent
        return item.t == "item" and item.parent.tight

    def _checkbox(self, item: _Block) -> str:
        self.tasks.append(Task(item.label, item.checked))
        return ('<input type="checkbox" class="task-list-item-checkbox" disabled=""'
                + (' checked=""' if item.checked else "") + f' data-source-line="{item.label}" /> ')

    def enter(self, n) -> bool:
        """Write the start of a node; True for a node whose children come next (and then exit)."""
        t = n.t
        out = self.out
        if t == "text":
            out.append(_esc(n.lit))
            return False
        if t == "softbreak":
            out.append("\n")
            return False
        if t == "linebreak":
            out.append("<br />\n")
            return False
        if t == "emph":
            out.append("<em>")
            return True
        if t == "strong":
            # github.com writes no <strong> straight inside a <strong> (the GFM spec's ****foo**** is
            # <strong>foo</strong>, though its text says strong inside strong is possible)
            if not (self.flat_strong and n.parent.t == "strong"):
                out.append("<strong>")
            return True
        if t == "code":
            out.append("<code>" + _esc(n.lit) + "</code>")
            return False
        if t == "link":
            title = "" if n.title is None else f' title="{_esc(n.title)}"'
            out.append(f'<a href="{_esc(_norm_url(n.dest))}"{title}>')
            return True
        if t == "image":
            title = "" if n.title is None else f' title="{_esc(n.title)}"'
            out.append(f'<img src="{_esc(_norm_url(n.dest))}" alt="{_esc(_plain(n))}"{title} />')
            return False
        if t == "del":
            out.append("<del>")
            return True
        if t == "html_inline":
            out.append(self.filter(n.lit))
            return False
        if t == "footnote_ref":
            self.footnote_ref(n.lit)
            return False
        if t == "paragraph":
            item = n.parent
            task = item.t == "item" and item.checked is not None and item.first is n
            if not self._tight_para(n):
                out.append("<p>")
            if task:
                out.append(self._checkbox(item))
            return True
        if t == "heading":
            if self.gfm:
                text = _plain(n)
                base = _slug(text)
                slug, k = base, 0
                while slug in self.slugs:
                    k += 1
                    slug = f"{base}-{k}"
                self.slugs.add(slug)
                self.headings.append(Heading(n.level, slug, text, n.line))
                out.append(f'<h{n.level} id="{_esc(slug)}">' if slug else f"<h{n.level}>")
            else:
                self.headings.append(Heading(n.level, "", _plain(n), n.line))
                out.append(f"<h{n.level}>")
            return True
        if t == "item":
            if n.checked is not None:
                out.append('<li class="task-list-item">')
            else:
                out.append("<li>")
            first = n.first
            if first is not None and not (first.t == "paragraph" and n.parent.tight):
                out.append("\n")
            return True
        if t == "list":
            tag = "ol" if not n.bullet else "ul"
            attrs = f' start="{n.start}"' if tag == "ol" and n.start != 1 else ""
            if self.gfm:
                item = n.first
                while item is not None and item.checked is None:
                    item = item.next
                if item is not None:
                    attrs += ' class="contains-task-list"'
            out.append(f"<{tag}{attrs}>\n")
            return True
        if t == "block_quote":
            if n.alert:
                out.append(f'<div class="markdown-alert markdown-alert-{n.alert}">\n'
                           f'<p class="markdown-alert-title">{_ALERT_TITLES[n.alert]}</p>\n')
            else:
                out.append("<blockquote>\n")
            return True
        if t == "code_block":
            info = n.info.split(None, 1)[0] if n.fence and n.info.strip() else ""
            cls = f' class="language-{_esc(info)}"' if info else ""
            out.append(f"<pre><code{cls}>{_esc(n.lit)}</code></pre>\n")
            return False
        if t == "html_block":
            out.append(self.filter(n.lit) + "\n")
            return False
        if t == "thematic_break":
            out.append("<hr />\n")
            return False
        if t == "refdefs":
            return False
        if t == "table":
            out.append("<table>\n")
            return True
        if t == "table_head":
            out.append("<thead>\n<tr>\n")
            return True
        if t == "table_row":
            if n.prev is not None and n.prev.t == "table_head":
                out.append("<tbody>\n")
            out.append("<tr>\n")
            return True
        if t == "table_cell":
            tag = "th" if n.level else "td"
            out.append(f'<{tag} align="{n.info}">' if n.info else f"<{tag}>")
            return True
        return True

    def exit(self, n) -> None:
        t = n.t
        out = self.out
        if t == "emph":
            out.append("</em>")
        elif t == "strong":
            if not (self.flat_strong and n.parent.t == "strong"):
                out.append("</strong>")
        elif t == "link":
            out.append("</a>")
        elif t == "del":
            out.append("</del>")
        elif t == "paragraph":
            if self._tight_para(n):
                if n.next is not None:
                    out.append("\n")
            else:
                if n is self.backref_para:
                    out.append(self.backref_mark)
                out.append("</p>\n")
        elif t == "heading":
            out.append(f"</h{n.level}>\n")
        elif t == "item":
            out.append("</li>\n")
        elif t == "list":
            out.append("</ol>\n" if not n.bullet else "</ul>\n")
        elif t == "block_quote":
            out.append("</div>\n" if n.alert else "</blockquote>\n")
        elif t == "table":
            if n.last is not None and n.last.t == "table_row":
                out.append("</tbody>\n")
            out.append("</table>\n")
        elif t == "table_head":
            out.append("</tr>\n</thead>\n")
        elif t == "table_row":
            out.append("</tr>\n")
        elif t == "table_cell":
            out.append("</th>\n" if n.level else "</td>\n")

    # --- footnotes, as github.com numbers and lists them
    def _fn_id(self, key: str) -> str:
        return _esc(_norm_url(key))

    def footnote_ref(self, key: str) -> None:
        num = self.fn_num.get(key)
        if num is None:
            self.fn_order.append(key)
            num = self.fn_num[key] = len(self.fn_order)
            self.fn_count[key] = 0
        self.fn_count[key] += 1
        k = self.fn_count[key]
        ident = self._fn_id(key)
        ref_id = f"fnref-{ident}" + (f"-{k}" if k > 1 else "")
        self.out.append(f'<sup><a href="#fn-{ident}" id="{ref_id}" data-footnote-ref="" '
                        f'aria-describedby="footnote-label">{num}</a></sup>')

    def footnotes(self) -> None:
        out = self.out
        out.append('<section class="footnotes" data-footnotes="">\n'
                   '<h2 id="footnote-label" class="sr-only">Footnotes</h2>\n<ol>\n')
        i = 0
        marks = []
        while i < len(self.fn_order):  # a note may call another note: the list grows as it is written
            key = self.fn_order[i]
            i += 1
            d = self.footdefs[key]
            self.backref_mark = f"\x00{i}\x00"
            marks.append((self.backref_mark, key))
            out.append(f'<li id="fn-{self._fn_id(key)}">\n')
            self.backref_para = d.last if d.last is not None and d.last.t == "paragraph" else None
            self.walk(d)
            if self.backref_para is None:
                out.append(f"<p>{self.backref_mark}</p>\n")
            out.append("</li>\n")
        out.append("</ol>\n</section>\n")
        html_marks: dict[str, str] = {}
        for mark, key in marks:
            ident, num = self._fn_id(key), self.fn_num[key]
            links = []
            for k in range(1, self.fn_count[key] + 1):
                suffix = "" if k == 1 else f"-{k}"
                sup = "" if k == 1 else f'<sup class="footnote-ref">{k}</sup>'
                links.append(f'<a href="#fnref-{ident}{suffix}" class="data-footnote-backref" data-footnote-backref="" '
                             f'aria-label="Back to reference {num}{suffix}">\u21a9{sup}</a>')
            html_marks[mark] = " " + " ".join(links)
        for k, piece in enumerate(out):
            if "\x00" in piece:
                out[k] = _MARK.sub(lambda m: html_marks[m.group(0)], piece)


def render(text: str, flavour: str = "gfm", *, extensions: bool = True, tagfilter: bool = True) -> Rendered:
    """Markdown to an HTML fragment, with what a viewer needs beside it: the headings (with their ids in
    GFM), the task boxes and their source lines, and every piece of raw HTML with its line.

    ``extensions=False`` with ``flavour="gfm"`` is GitHub's reader with the extensions and github.com's
    additions off, the way the GFM spec's untagged examples are written. ``tagfilter=False`` leaves out
    GFM's filter of ``<script>``, ``<iframe>`` and the like, for a caller that cleans the HTML itself and
    would rather remove those tags whole than show them as text."""
    if flavour not in FLAVOURS:
        raise ValueError(f"unknown Markdown flavour {flavour!r}: choose from {', '.join(FLAVOURS)}")
    st = _BlockParser(flavour == "gfm" and extensions, flavour == "gfm")
    doc = st.parse(text)
    _inline_pass(doc, st)
    r = _Renderer(st, tagfilter)
    html = r.run(doc)
    st.raw.sort(key=lambda x: x[0])
    return Rendered(html, r.headings, r.tasks, st.raw, len(r.fn_order), tuple(r.blocks))


def to_html(text: str, flavour: str = "gfm", *, extensions: bool = True, tagfilter: bool = True) -> str:
    return render(text, flavour, extensions=extensions, tagfilter=tagfilter).html
