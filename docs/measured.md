# How it was measured

## bookport and Calibre, side by side

Both tools converted the same books on the same Windows 11 machine, one conversion at a time, each in a fresh process (so start-up time counts for both), with Calibre 9.17.0's `ebook-convert` and bookport on Python 3.13. Each pair is **Calibre / bookport**. The CHM row and the PDF, RB, SNB and LRF rows were measured again for bookport 0.2.0 (the two Standard Ebooks books in their current editions); the other rows are from bookport 0.1.0, and the install size is this version's.

| | Calibre | bookport |
|---|---|---|
| Install size | 666.5 MB | **4.3 MB** |
| Python documentation CHM to EPUB | 196.8 s, 7,781 epubcheck errors | **18.0 s**, 0 epubcheck errors (same 4,171 TOC entries, 100% of Calibre's words) |

**From EPUB** (13 books from Project Gutenberg and Standard Ebooks, among them a Chinese novel, poetry, and books with tables, footnotes and pictures):

| Output | converted (Calibre / bookport) | median s | peak MB | words kept %, worst book, read by bookport | words kept %, worst book, read by Calibre | TOC titles kept | images kept | metadata fields kept | cover kept |
|---|---|---|---|---|---|---|---|---|---|
| MOBI | 13/13 / 13/13 | 1.60 / **0.96** | 103 / **30** | 99.95 / 100.00 | 100.00 / 100.00 | 986 / 986 of 986 | 186 / 189 of 189 | 84 / 84 of 84 | 13 / 13 of 13 |
| AZW3 | 13/13 / 13/13 | 0.93 / **0.49** | 102 / **25** | 100.00 / 100.00 | 100.00 / 100.00 | 986 / 986 of 986 | 186 / 189 of 189 | 84 / 84 of 84 | 13 / 13 of 13 |
| FB2 | 13/13 / 13/13 | 1.08 / **0.36** | 106 / **30** | 99.92 / 99.96 | 100.00 / 100.00 | 11 / 983 of 986 | 183 / 183 of 189 | 84 / 84 of 84 | 13 / 13 of 13 |
| TXT | 13/13 / 13/13 | 0.97 / **0.44** | 90 / **26** | 99.92 / 99.96 | 99.83 / 99.84 | 908 / 923 of 986 | 0 / 0 of 189 | 49 / 49 of 84 | 0 / 0 of 13 |
| HTMLZ | 13/13 / 13/13 | 0.93 / **0.31** | 98 / **24** | 100.00 / 100.00 | 100.00 / 100.00 | 980 / 980 of 986 | 183 / 183 of 189 | 84 / 84 of 84 | 13 / 13 of 13 |
| TXTZ | 13/13 / 13/13 | 0.99 / **0.33** | 90 / **23** | 99.92 / 99.99 | 100.00 / 100.00 | 908 / 979 of 986 | 0 / 183 of 189 | 49 / 84 of 84 | 0 / 13 of 13 |
| DOCX | 13/13 / 13/13 | 2.26 / **0.54** | 106 / **30** | 99.98 / 100.00 | 100.00 / 100.00 | 942 / 979 of 986 | 183 / 183 of 189 | 81 / 81 of 84 | 13 / 13 of 13 |
| RTF | 13/13 / 13/13 | 1.00 / **0.51** | 100 / **27** | 99.91 / 99.95 | 99.99 / 100.00 | 967 / 979 of 986 | 174 / 186 of 189 | 52 / 84 of 84 | 3 / 13 of 13 |
| eReader PDB | 13/13 / 13/13 | 0.83 / **0.70** | 92 / **42** | 2.43 / 99.92 | 2.41 / 2.87 | 908 / 982 of 986 | 0 / 183 of 189 | 49 / 55 of 84 | 0 / 13 of 13 |
| PMLZ | 13/13 / 13/13 | 1.63 / **0.77** | 102 / **40** | 2.43 / 99.92 | 2.43 / 2.87 | 975 / 982 of 986 | 183 / 183 of 189 | 26 / 84 of 84 | 13 / 13 of 13 |
| TCR | 13/13 / 13/13 | 16.70 / **0.59** | 112 / **37** | 99.92 / 99.96 | 99.83 / 99.84 | 908 / 923 of 986 | 0 / 0 of 189 | 49 / 49 of 84 | 0 / 0 of 13 |
| RB | 13/13 / 13/13 | 0.96 / **0.56** | 97 / **37** | 0.00 / 99.92 | 0.00 / 100.00 | 821 / 979 of 986 | 181 / 183 of 189 | 39 / 42 of 84 | 11 / 13 of 13 |
| SNB | 13/13 / 13/13 | 1.13 / **0.38** | 105 / **34** | 99.91 / 99.92 | 99.99 / 100.00 | 790 / 985 of 986 | 183 / 183 of 189 | 58 / 68 of 84 | 13 / 13 of 13 |
| LRF | 13/13 / 13/13 | 1.11 / **0.49** | 103 / **27** | 99.53 / 99.92 | 99.50 / 99.53 | 985 / 985 of 986 | 103 / 183 of 189 | 84 / 84 of 84 | 0 / 13 of 13 |
| LIT | 13/13 / 13/13 | 1.71 / **0.27** | 100 / **30** | 100.00 / 100.00 | 100.00 / 100.00 | 986 / 986 of 986 | 183 / 189 of 189 | 84 / 84 of 84 | 13 / 13 of 13 |
| PDF | 13/13 / 13/13 | 5.88 / **1.46** | 1140 / **46** | 98.17 / 98.50 | 81.64 / 85.15 | 986 / 986 of 986 | 183 / 183 of 189 | 65 / 81 of 84 | 13 / 13 of 13 |

**To EPUB** (the Gutenberg and Standard Ebooks Kindle files, and 34 files made from three of the books in the formats that are hard to find on the web: PDF, DOCX, RTF, FB2, eReader, PMLZ, TCR, RB, SNB, LRF, LIT and Plucker):

| Input | converted (Calibre / bookport) | median s | peak MB | epubcheck errors | words kept %, worst book, read by bookport | words kept %, worst book, read by Calibre | TOC titles kept | images kept | metadata fields kept | cover kept |
|---|---|---|---|---|---|---|---|---|---|---|
| MOBI and AZW3 (23 files) | 23/23 / 23/23 | 0.88 / **0.38** | 89 / **28** | 7212 / **0** | 100.00 / 100.00 | 51.66 / 100.00 | 1845 / 1845 of 1845 | 358 / 390 of 390 | 141 / 141 of 141 | 23 / 23 of 23 |
| Other formats (34 files) | 34/34 / 34/34 | 1.09 / **0.30** | 106 / **21** | 2016 / **0** | 99.99 / 100.00 | 99.99 / 100.00 | 650 / 870 of 870 | 39 / 39 of 39 | 147 / 150 of 150 | 24 / 24 of 24 |

How to read the columns:

- **median s** and **peak MB**: the whole process tree's time and peak memory, the median over all the books.
- **words kept**: the share of the source's words found in the output, for the worst book. The text of both is extracted by the same reader: bookport, then Calibre. For "Other formats", the reference is the EPUB those files were made from, so neither tool is scored against its own reading of a lossy file.
- **TOC titles kept**: entries whose titles match the source's, so headings a tool invents don't count.
- **epubcheck errors**: errors that [epubcheck](https://github.com/w3c/epubcheck) 5.3.0 reports, summed over all the books.

Where both columns are low, the format is the limit, not the converter:

- Calibre's eReader and PML readers can't read Chinese, so the Chinese novel scores under 3% in the "read by Calibre" column whichever tool wrote it. bookport reads its own files of that book back at 100%.
- In the first measurement Calibre failed to convert Frankenstein to PDF (exit code 1); in the second it converted all 13.
- Calibre's RB files of two books (the Chinese novel and Les Misérables) gave no text back in either reader.

To run the comparison yourself: `python benchmarks/fetch_corpus.py <folder> --tools` downloads the books and epubcheck, then `python benchmarks/compare_calibre.py <folder>/corpus --from epub --to mobi,pdf --tools <folder>/tools/tools.json --calibre-text` runs it (add `--originals <folder>/corpus` for a folder of files made from those books).

## Other programs

The figures against Pandoc 3.12 and DjVuLibre 3.5 are in the [changelog](../CHANGELOG.md) under 0.3.0, and those against Ghostscript under 0.4.0.

## How it's tested

- **995 tests** (55 more skip without their tools), all passing on Python 3.13 with Calibre and epubcheck installed (the tests that need those skip without them; PyMuPDF and fontTools come with the `dev` extra). Any warning fails a test. A sample book with every feature (two authors, series, cover, nested TOC, bold and italic, a list, a table, a figure, an internal link) is written to every format and read back: word recall, TOC entries, images, cover and metadata are checked per format.
- **Against Calibre 9.17 as an independent reader and writer**, in both directions: Calibre reads bookport's EPUB, MOBI, AZW3, FB2, DOCX, RTF, PDF, PDB, PMLZ, TCR, RB, SNB, LRF and LIT output, and bookport reads Calibre's output in every format Calibre writes, LIT included.
- **Against epubcheck 5.3.0**: zero errors on EPUBs made from the whole corpus, including from Kindle files.
- **Against PyMuPDF** for PDF output (text, outline, links, metadata, where each kerned letter sits), and its encryption (AES-128, AES-256, RC4) for the PDF reader.
- **Against fontTools** for kerning: the pair values bookport reads from the fonts' GPOS tables match fontTools' for all 8,836 pairs of printable ASCII characters in each of the four Noto Serif styles (`test_kerning_matches_fonttools_for_every_ascii_pair`; it skips where fontTools isn't installed, and the `dev` extra installs it).
- **Against 7-Zip** for `bookport.unpack`: the same 555 files from Python's documentation CHM, byte for byte.
- **Against Ghostscript, as a black box** for PostScript (its source is never read): programs drawn by bookport and by Ghostscript are compared page by page (SSIM at 150 dpi, the same renderer for both), and the PostScript bookport writes is drawn by Ghostscript and compared with the PDF it came from; these tests skip without Ghostscript (`BOOKPORT_GS`). `benchmarks/compare_ghostscript.py` runs the comparison on a folder of files. PDFs also go to PostScript and back through bookport alone, every word checked in place.
- **SVG output against the PDF route** (`tests/test_ps_svg.py`): each program's SVG and PDF are drawn and compared (SSIM on the worst quarter of the inked area, and the mean colour difference), by PyMuPDF and, for clips, gradients and patterns, which PyMuPDF's SVG reader doesn't draw, by headless Microsoft Edge (`BOOKPORT_EDGE`; those tests skip without it).
- **Markdown against the specs**: the GFM reader passes all 652 CommonMark 0.31.2 examples and all 670 binding GFM 0.29 examples (the spec leaves its 2 task list examples to the implementation), CommonMark examples with `flavour="commonmark"` and GFM examples with `flavour="gfm"`, its extensions on for the extension examples as the GFM spec has it. The conformance harness and the spec texts are not in this repository.

  `tests/test_markup_markdown_gfm.py` checks each of GitHub's additions and times 21 kinds of hostile input at n, 2n and 4n: twice the input may take at most 2.5 times as long.
- **Hand-made files** for the corners: PDFs with filters (ASCII85 + Flate, LZW from the ISO 32000 example), cross-reference streams and object streams, a broken cross-reference table, RC4 encryption at revisions 2 and 3, a password-protected PDF; a CHM, Plucker files with text and pictures, Palm bitmaps in every version, depth and compression, a stored RAR comic, a CBZ with ComicInfo, an ODT, a DOCX with fields and nested numbering, an RTF with code pages, Unicode, fields, footnotes and tables; DRM'd EPUB, Kindle, eReader and comic files.
- **Codecs**: PalmDOC on random and edge-case data, HUFF/CDIC, Kindle INDX round trips, TCR, LZX, AES against the FIPS-197 test vectors.
- **Hostile files** (`tests/test_hostile.py`): a file built in code for every limit and safety check above, among them ZIP, zlib, bz2, HUFF/CDIC and LZX bombs, links to absolute, network and far-away paths, CHM, LIT, Kindle and PDF headers with impossible counts, PDF forms that draw themselves, 100,000 nested elements, Markdown that used to backtrack, and XML entity bombs. Files that used to hang run in a child process with a time limit.
- **Fuzzing** (`tests/test_fuzz.py`): 50 mutants of each of 26 sample files (flipped bytes, huge header numbers, truncation, repeated and deleted ranges, damage inside ZIP members) must raise only `BookportError`, each within 10 seconds and 256 MB. The same for PostScript (`tests/test_ps_fuzz.py`: 540 damaged programs, with stray braces, huge numbers, endless loops, eexec and restore dropped in) and for PDF to PostScript (300 mutated PDFs).
- **A real corpus**: 13 public-domain books from Project Gutenberg and Standard Ebooks (English, French, Chinese; prose, poetry, illustrated, reference), in EPUB, MOBI and AZW3, plus Python's 9 MB CHM documentation and Calibre-made files in every rare format. With `BOOKPORT_CORPUS` set to the folder `benchmarks/fetch_corpus.py` fills, `tests/test_corpus.py` reads every book, checks each Kindle file against its EPUB, sends every book through every writable format and back, runs epubcheck on EPUBs made from every input, and unpacks the CHM against 7-Zip (about 8 minutes).
