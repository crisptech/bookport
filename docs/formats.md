# Formats

What is read and written is tabled in the [README](../README.md#what-it-reads-and-writes).

## The model

Every book goes through one model, `bookport.Book`: metadata (title, authors, language, identifiers, publisher, date, description, subjects, series), a cover, a spine of XHTML documents, resources (images, stylesheets, fonts), a nested table of contents, landmarks and a page list. Anything read can be written to any writable format.

## DRM

bookport never removes DRM. Protected books raise `bookport.DRMError` with a plain explanation: EPUB with Adobe ADEPT, Readium LCP or Apple FairPlay, encrypted Kindle and eReader books, LIT with encrypted content, PDFs that need a password, password-protected comic archives. EPUB font obfuscation (IDPF and Adobe) isn't DRM and is undone. Kindle KFX and Topaz books are refused with a clear message too.

## EPUB

Written as EPUB 3.3 with an NCX as well, so EPUB 2 readers get a table of contents, or as pure EPUB 2 with `version=2`. Every document is cleaned into valid XHTML5 first (obsolete tags and attributes become CSS, broken links and fragments are fixed, nesting is repaired), so the result passes epubcheck with zero errors whatever the source. A cover page is added when the book has a cover.

## Kindle

`.mobi` and `.azw` are joint files: a MOBI 6 part for old Kindles (simple HTML made from the book's styled text, with filepos links and an NCX index) and a KF8 part that keeps the book's XHTML and CSS (skeletons and fragments, kindle:pos links, NCX, skeleton, fragment and guide indexes). `.azw3` is KF8 alone. Text is PalmDOC compressed. Reading handles MOBI 6, KF8 and joint files from any tool, HUFF/CDIC compression included.

## PDF writing

PDF writing is bookport's own typesetter. Text is justified where the book's CSS says so (a line is left ragged rather than stretched past 2.5 times its normal word spacing), lines also break after hyphens and dashes, headings stay with the lines after them, lists hang their markers, tables get measured columns and rows that continue across pages, images are scaled to the page, chapters start on new pages, and the cover gets a page of its own. Letter pairs are kerned as the font's own kerning table says (AV, To, Wa, r. and the rest).

Fonts are embedded as TrueType subsets (Noto Serif and Noto Sans Mono, OFL) with ToUnicode maps, so the text is searchable and copyable; characters the bundled fonts don't have come from a system font (on Windows, Microsoft YaHei, SimSun, MS Gothic or Malgun Gothic; on Linux, Droid Sans Fallback, WenQuanYi Zen Hei or DejaVu Sans; on macOS, Arial Unicode). Fonts named in the `BOOKPORT_FALLBACK_FONTS` environment variable are tried first: TrueType files (`.ttf` or `.ttc`), separated by `;` on Windows and `:` elsewhere, which is how to give CJK text a font on a system without one of those.

A character no font has is drawn as an empty box and reads back as U+FFFD. Links, a bookmark outline from the TOC, page numbers and the metadata are included.

Arabic, Persian, Urdu and Hebrew run from the right with their letters joined, and paragraphs, lists and tables follow the document's direction (`dir` or CSS `direction`, else the first letter). Hindi, Bengali, Tamil, Thai, Khmer, Burmese and other scripts whose letters join, stack or change places need the optional [typeport](https://github.com/crisptech/typeport) (the `scripts` extra, see the [README](../README.md#install)), which asks the system's own shaping engine; without it their letters are drawn one after the other. Their fonts come from the system (Nirmala UI, Leelawadee UI and others on Windows, Noto on Linux).

| `page_size` | Size | `text_size` small / normal / large |
|---|---|---|
| `phone` | 252 × 448 pt (3.5 × 6.2 in) | 8.5 / 10 / 12 pt |
| `ereader` | 259 × 346 pt (a 6-inch e-reader screen) | 8.5 / 10 / 12 pt |
| `a5` (default) | 148 × 210 mm | 9.5 / 11 / 13 pt |
| `a4` | 210 × 297 mm | 10 / 12 / 14 pt |
| `letter` | 8.5 × 11 in | 10 / 12 / 14 pt |

## PDF reading

PDF reading is bookport's own parser: cross-reference tables and streams, object streams, incremental updates, damaged-file repair, Flate, LZW, ASCII85, ASCIIHex and run-length filters with predictors, RC4 and AES (128 and 256-bit, its own AES) with an empty user password.

Page content is interpreted into positioned text (ToUnicode maps, standard encodings with Differences, CID fonts, and for CID fonts without a ToUnicode map the embedded TrueType font's own character map), then reflowed: pages set in columns read a column at a time, lines into paragraphs by spacing and indents, larger text into headings, bold and italic kept, running headers, footers and page numbers dropped. A hyphen at the end of a line joins the two halves only if the joined word appears elsewhere in the book, so real compounds like "waistcoat-pocket" keep their hyphen.

Images (JPEG as is, CCITT Group 3 and 4 scans (one-dimensional and mixed Group 3 included), JPEG 2000 with Pillow installed, and others as PNG), web links around their words, and the outline (as the TOC) are kept; JBIG2 pictures are not read yet.

## Word, RTF, CHM, LIT and the rest

DOCX reading follows styles (headings from style names and outline levels), numbered and bulleted lists, tables, images, hyperlinks, bookmarks, fields, footnotes and endnotes; writing makes real heading styles, lists, tables, images and internal links, with the publisher, ISBN and series in the document's custom properties (ODT: user-defined fields), which bookport reads back.

RTF reading handles code pages per font, Unicode escapes, heading styles, lists (Word's, nested), tables with merged cells, pictures, HYPERLINK fields, bookmarks and footnotes; writing makes real lists (also inside table cells), footnotes and cells merged down.

CHM and LIT are decompressed with bookport's own LZX decoder (CHM text in the Windows code page of the file's language); LIT's tokenized HTML and package are decoded into XHTML, metadata and TOC; LIT writing tokenizes them back, with the documents LZX-framed, a chapter tour from the TOC, the cover and images, and a directory that grows past one chunk for long books. LRF reading and writing cover pages, text blocks, italic and bold, images, the TOC object and the info block. eReader PDB and PMLZ carry the TOC (chapter index and PML headings), links, images and metadata.

CBZ writing puts each page's pictures in reading order, with a ComicInfo.xml (title, series, writers, summary, publisher, genres, language, date, right-to-left reading, and the chapters as page bookmarks, which bookport reads back) and the same metadata as ComicBookInfo in the ZIP comment, where Calibre's library looks for it; a book whose pages are text is refused, since a comic archive holds only pictures. `bookport.unpack` gives the files inside a CHM or LIT as they are stored (LIT pages in their tokenized form), for tools that extract them: for Python's 9 MB documentation CHM, the same 555 files as 7-Zip, byte for byte.

## Markup languages

LaTeX (sections, lists, tables with merged cells, figures, footnotes, theorems, the document's own macros, `\input` from its folder, cross-references numbered as LaTeX numbers them), reStructuredText with Sphinx's roles, Org, AsciiDoc with its includes and conditionals, MediaWiki, Typst, DocBook, man pages and Textile are read into the same `Book`, so each converts to every other format.

Equations travel as MathML and are written as TeX, Typst, MathML or Word's own equations, whichever the format holds; BibTeX and BibLaTeX bibliographies turn `\cite`, `[@key]` and Org's citations into a reference list. These markup formats (Markdown aside) can write the pictures they refer to beside themselves (`pictures=True`). LaTeX figures in EPS or PostScript (`\includegraphics`, `\epsfig`) go into the book as SVG drawn by `ps.to_svg`, so EPUB, HTML and the other formats carry them; PDF figures keep their place and caption only. What a reader can't turn into structure stays as text, and `Book.lost` says what was left out. Typst's `#set` and `#show` rules are dropped (`#set document(title:, author:)` gives the book its title and authors) and listed in `Book.lost`.

## Markdown

Books and conversions use bookport's original reader: CommonMark-style, with GitHub's tables and strikethrough and Pandoc's footnotes, definition lists, simple and grid tables, fenced divs, sub- and superscripts, `$`-TeX math, implicit figures and smart punctuation (`markdown.to_html(text)`, `flavour="pandoc"`).

For showing Markdown as GitHub does, `bookport.fmt.gfm` is a strict reader written from the CommonMark 0.31.2 and GFM 0.29 specs: it passes all 652 CommonMark examples and all 670 binding GFM examples. `flavour="gfm"` (the default there) adds the GFM extensions (tables, task lists, strikethrough with one or two tildes, bare `www.`, `https://` and email links, and the filter that turns `<script>`, `<iframe>`, `<style>` and six more into text) and github.com's own additions: alerts (`> [!NOTE]`, `TIP`, `IMPORTANT`, `WARNING`, `CAUTION`), footnotes numbered by first use and listed at the end with links back, heading ids by GitHub's rules (lower case, punctuation dropped, spaces to `-`, repeats `-1`, `-2`) and task boxes that carry their source line (`data-source-line`).

Like github.com, it writes no `<strong>` straight inside another. `flavour="commonmark"` is the core alone. `:emoji:` codes are left as text: GitHub's list of names isn't in its public docs.

Raw HTML is passed on, not run or cleaned; `gfm.render` lists every piece with its line beside the page, the headings and the task boxes, so a viewer can clean what it shows. Nothing in it recurses, and the inputs that make naive readers slow (thousands of `*`, `_`, `[` or backticks, unclosed `<!--`, deep `>` and lists, floods of link definitions) take linear time; block nesting stops at 128 levels (deeper markers are text). A 1 MB document takes 0.34 s (the `markdown` package: 1.54 s).

## DjVu

Black-and-white (JB2), photo (IW44) and compound pages, the OCR text layer, outlines and links are decoded by bookport. `bookport.djvu.to_pdf` keeps the scan's layers apart (black and white as JBIG2 or G4, backgrounds as JPEG) and lays the OCR text over them invisibly, so the PDF is searchable and about 15 times smaller than DjVuLibre's. The optional `bookport-native` package (built from `native/`) decodes pages many times faster; without it, the same pages come out of pure Python.

## PostScript and EPS

`bookport.ps.to_pdf` runs the program in bookport's own PostScript Level 3 interpreter, written from Adobe's PostScript Language Reference: paths, clipping, colour spaces (Indexed and Separation included), pictures through every standard filter (a JPEG goes into the PDF as it is), shadings, patterns, forms, and fonts: Type 1 and CFF fonts in the file embedded (only the glyphs used, for Type 1), TrueType (Type 42) as TrueType, Type 3 as Type 3, and fonts not in the file drawn as the PDF standard 14 with Adobe's metrics, so each letter lands where PostScript put it and the text can be searched and copied.

Each `showpage` is a page; an EPS page is its drawing's bounding box. Against Ghostscript's PDF of the same 25 files (matplotlib, LibreOffice, Pillow, Ghostscript's own ps2write output, a 60-page document), drawn by the same renderer, every page scores an SSIM of 0.99 or more and the 60 pages and all of Ghostscript's own files come out pixel for pixel the same.

`bookport.ps.from_pdf` goes the other way: every page as Level 3 PostScript, or one as EPS, with the PDF's fonts embedded (Type 1 as it is, TrueType as Type 42, CFF as Type 1, Type 3 as Type 3) and each string shown with the PDF's own widths; a page with transparency, which PostScript doesn't have, is drawn as a picture when the caller passes `flatten` (a function that draws a page), else opaque with a note. A PDF taken to PostScript and back by bookport keeps every word, and its pages draw the same (SSIM 0.995 or more). Anything that couldn't be kept as it was is added to `notes`.

`bookport.read` takes PostScript and EPS too (recognised by their `%!` header, a DOS EPS preview or a printer job around them): the program is run into a PDF, which is read as a book, so it converts to EPUB and the rest. `bookport.convert` and the command line send PostScript to `.pdf` straight through `ps.to_pdf`, every page as it was drawn. `save` and `restore` undo what changed in local VM in between (an EPS figure's own `showpage`, say), as the reference has it.

## PostScript to SVG

`bookport.ps.to_svg` draws one page (an EPS figure, say) as SVG 1.1, for books, which can't hold a PDF. Text is drawn as glyph outlines read from the fonts in the file (Type 1 charstrings with flex and accents, CFF, TrueType and Type 3), so it looks right without them; the standard fonts, named but not in the file, become SVG text in a similar family, each letter where PostScript put it (36 letters in three fonts, all within 0.001 pt).

Clips are clip paths, axial and radial shadings gradients (the other shading types pictures), tiling patterns SVG patterns, and pictures PNG or, for JPEGs, the JPEG itself. Gradients and patterns also carry a plain colour for readers without them (MuPDF's SVG reader, which has no clip paths either, draws that rather than black). CMYK colours use the simple conversion PostScript defines, with no colour profile, so they come out brighter than in readers that use one.

Drawn next to the same program's PDF (SSIM, the worst quarter of each page): 0.988 to 1.0 in PyMuPDF for paths, strokes, pictures and text in each kind of font, and 0.977 to 0.997 in Edge for clips, shadings, meshes, patterns and enlarged pictures.

## Pictures

bookport decodes PNG, GIF and BMP itself and writes PNG, so formats that only take some image types get what they need. With Pillow installed it also converts WebP and TIFF.

## Books from anywhere

bookport treats every book as hostile:

- Pictures, stylesheets, covers and other pages that a book links to on disk (HTML, Markdown, PML, the metadata of HTMLZ and TXTZ, and the includes and bibliographies of LaTeX, reStructuredText, AsciiDoc, Org and Typst) are read only from the book's own folder and one level up, such as sibling `Text/` and `Images/` folders. Absolute paths, network (UNC) paths, `file:` links and anything further out are ignored. Inside an archive, links stay inside the archive.
- Everything one book unpacks to (ZIP members, zlib, bz2, LZX, HUFF/CDIC and PDF streams) is limited to 512 MB per part and 2 GB in all, pictures to 100 million pixels, elements to 128 levels of nesting, tables of contents to 32 levels and 100,000 entries, and PDF pages to a million content tokens. Real books are far below all of these.
- XML with its own entity declarations (a DOCTYPE internal subset) is refused, so entities are never expanded.
- PostScript can't open, run, rename or delete files (`file`, `run`, `deletefile` refuse), and a program stops after 200 million steps, 64 nested calls back into PostScript, or once what it allocates passes the 2 GB budget.
