# Command line and Python

## Command line

For text formats such as reStructuredText and Org, `--pictures` saves linked pictures in an `images/` folder beside the output file. Without it, the command writes only the text and warns once on stderr if it includes local picture links. The conversion still succeeds.

`--to` picks the output format when the file name's extension doesn't, and `--epub-version 2` writes EPUB 2 instead of EPUB 3. `--page-size` takes phone, ereader, a5, a4 or letter and `--text-size` small, normal or large; anything else is refused before the book is read.

`--source-encoding cp1251` (or `utf-16-le`, any Python codec name) names a TXT source's character encoding when nothing inside the file says (a UTF-8 byte-order mark still wins, and so does a UTF-16 or UTF-32 one unless you name a single-byte code page such as cp1251, where those bytes are ordinary letters), and is refused for a format whose reader has no such option.

`--info` prints the book's metadata and contents as JSON (as UTF-8 when it goes to a pipe or a file); given an output file too, it converts as well.

## Python

```python
bookport.read(path, fmt=None) -> Book                 # format from the content, then the extension
bookport.convert(src, dst, fmt=None, **options) -> Path
bookport.detect(path) -> str                          # "epub", "azw3", "pdf", ...
bookport.formats() -> dict
bookport.unpack(path, fmt=None) -> list[(name, bytes)]  # the files inside a CHM or LIT
bookport.djvu.to_pdf(src, dst=None) -> Path | bytes   # a searchable PDF of a DjVu book
bookport.djvu.to_text(src) -> str                     # its OCR text, as djvutxt gives it
from bookport.pdf import rewrite                      # import it: `import bookport` alone doesn't load it
rewrite.edit([data, ...], pages=None, split=None, dpi=None, quality=75) -> [bytes]  # see below
rewrite.compress(data, dpi=150, quality=75) -> bytes  # pictures at most 150 dpi of the page, and smaller
rewrite.edit([data], text={0: lines})                 # an invisible text layer over page 1 (OCR), see below
bookport.ps.to_pdf(src, dst=None, eps=None, notes=None) -> Path | bytes  # PostScript or EPS (path or bytes)
bookport.ps.from_pdf(src, dst=None, eps=False, page=0, flatten=None, notes=None) -> Path | bytes
bookport.ps.to_svg(src, dst=None, notes=None, eps=None, page=0) -> Path | bytes  # one page as SVG
bookport.metafile.to_pdf(src, dst=None, notes=None) -> Path | bytes  # EMF, EMF+ or WMF (.emz/.wmz too) as PDF
bookport.metafile.to_svg(src, dst=None, notes=None) -> Path | bytes  # and as SVG, text as SVG text
from bookport.fmt import markdown, gfm
markdown.to_html(text, flavour="pandoc") -> str      # "pandoc" (books, conversions), "gfm" or "commonmark"
gfm.render(text, flavour="gfm", tagfilter=True) -> Rendered  # .html, .headings, .tasks, .raw_html (line, html), .footnotes

Book.write(path, fmt=None, **options) -> Path
Book.metadata, Book.cover, Book.spine, Book.resources, Book.toc, Book.landmarks, Book.page_list
Book.text(), Book.word_count(), Book.copy(), Book.lost  # what a reader left out
```

## Writer options

| Option | Applies to |
|---|---|
| `page_size`, `text_size` | PDF |
| `pictures=True` | LaTeX, reStructuredText, Org, AsciiDoc, MediaWiki, Typst, DocBook, man and Textile: writes the pictures beside the file, in `images/`. A different file already there is never overwritten; the picture takes a name of its own. |
| `version=2` | EPUB 2 |
| `cover_page=False` | EPUB, no cover page |
| `compress=False`, `fonts=False` | Kindle: uncompressed text, no embedded fonts |
| `format="doc"` or `"ztxt"` | PDB (default eReader) |
| `newline`, `wrap`, `toc` | TXT |
| `encoding` | TXT and TCR: what the file is written in (default UTF-8 with a byte-order mark) |

`convert(..., source_encoding="cp1251")` names what a TXT source is read in, when nothing in the file says.

Other formats take no options.

## Errors

Damaged or unsupported files raise `bookport.BookportError`, and nothing else; DRM raises `bookport.DRMError` (a subclass). An option a format doesn't take raises `BookportError` too, naming the options it does take. A failed write leaves no half-written file behind, and a finished one gets the permissions any new file would.

## Rewriting PDFs

`rewrite.edit` makes new PDFs from PDFs without drawing anything again (text stays text): `pages` is the pages wanted, as `(index, quarter turns clockwise)` counted across all the PDFs given (they're joined, in order); `split=n` gives PDFs of n pages each, each with only the objects its own pages use (only the pictures and fonts a page draws, even where a file's pages share one list of them); `dpi` makes it smaller: pictures saved again as JPEG (at `quality`) at most that many pixels per inch of the largest page (soft masks stay lossless; this needs Pillow, and without it pictures are left as they are), the same picture or font stored once and streams packed tighter. Small objects always go in compressed object streams.

Bookmarks follow their pages (those for pages taken out go; those to a web page stay, and open ones stay open), and the document's details, links and form fields stay; links and bookmarks to a named place jump to its page, as names repeat across joined files. Page labels (i, ii, 1, 2...) follow their pages. The tag tree (accessibility structure) is kept when every page is kept in its order, and left out otherwise, as it would describe the old order.

A PDF locked only by permissions (it opens with no password but may not be edited) is rewritten too, and the result is locked again: an empty user password, a random owner password nobody is told, the same permission bits (the fewest of them when several are joined) and AES-256. A PDF that needs a password is refused with a BookportError, never unlocked.

## A text layer over scanned pages

`text` lays invisible text over pages (render mode 3), what OCR read on scanned pages, so the PDF can be searched and its text copied: page index (as in `pages`) -> lines, each a list of `(word, x0, y0, x1, y1)` in points on the page as it shows (turned as the page itself says, from the bottom left of its visible area).

Each word is stretched over its own box in Helvetica (not embedded), with a ToUnicode map, so any character can be found; the page is drawn as before, its own drawing kept whole between `q` and `Q`, and the text goes with the page through `pages`, `split` and `dpi`. The same layer as DjVu's hidden text gets in `djvu.topdf` (`bookport.pdf.textlayer`).
