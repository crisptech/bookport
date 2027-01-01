"""Group 3 scans, made here from invented pixels; no external documents or decoder code.

Framing cases follow ITU-T T.4 sections 4.1/4.2 and ISO 32000-1 section 7.4.6.
Pillow/libtiff writes independent compressed samples and reads the extracted PNG.
"""

import io

import pytest

import bookport
from bookport.djvu.mmr import decode_group3

from .test_pdf import BASE, make_pdf, stream

EOL = "000000000001"
WHITE8 = "10011"
BLACK8 = "00110101" "000101"  # initial white run of zero, then eight black pels


def packed(bits):
    bits += "0" * (-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits) // 8, "big") if bits else b""


def fax_pdf(tmp_path, data, width=16, height=8, parms=b"", filters=b"/CCITTFaxDecode", invert=False):
    objs = dict(BASE)
    objs[3] = BASE[3].replace(b"/Font << /F1 5 0 R >>", b"/Font << /F1 5 0 R >> /XObject << /Im 6 0 R >>")
    objs[4] = stream(b"q 200 0 0 200 10 10 cm /Im Do Q")
    decode = b"/Decode [1 0] " if invert else b""
    objs[6] = stream(data, decode + b"/Type /XObject /Subtype /Image /Width %d /Height %d /BitsPerComponent 1 "
                     b"/ColorSpace /DeviceGray /Filter %s /DecodeParms << /Columns %d %s >>"
                     % (width, height, filters, width, parms))
    path = tmp_path / "group3.pdf"
    path.write_bytes(make_pdf(objs))
    return path


def images(path):
    return [r for r in bookport.read(path).resources.values() if r.is_image]


def tiff_strip(options, width=31, height=12, group="group3"):
    Image = pytest.importorskip("PIL.Image")
    features = pytest.importorskip("PIL.features")
    if not features.check("libtiff"):
        pytest.skip("Pillow has no libtiff")
    Tiff = pytest.importorskip("PIL.TiffImagePlugin")
    original = Image.new("1", (width, height), 255)
    for y in range(height):
        for x in range(width):
            if (x // 3 + y // 2) % 3 == 0 or (x == y):
                original.putpixel((x, y), 0)
    tags = Tiff.ImageFileDirectory_v2()
    tags[292] = options
    buffer = io.BytesIO()
    original.save(buffer, format="TIFF", compression=group, tiffinfo=tags)
    raw = buffer.getvalue()
    saved = Image.open(io.BytesIO(raw))
    assert saved.tobytes() == original.tobytes()
    offset, count = saved.tag_v2[273][0], saved.tag_v2[279][0]
    return original, raw[offset:offset + count]


@pytest.mark.parametrize("options", [0, 1, 4, 5])
@pytest.mark.parametrize("black_is_one,invert", [(False, False), (True, False), (False, True), (True, True)])
def test_libtiff_scans_keep_every_pixel(tmp_path, options, black_is_one, invert):
    Image = pytest.importorskip("PIL.Image")
    original, data = tiff_strip(options)
    parms = b"/K %d /EndOfLine true /BlackIs1 %s" % (
        4 if options & 1 else 0, b"true" if black_is_one else b"false")
    path = fax_pdf(tmp_path, data, *original.size, parms, invert=invert)
    [picture] = images(path)
    actual = Image.open(io.BytesIO(picture.data)).convert("L")
    expected = original.convert("L").tobytes()
    # TIFF's BlackIsZero samples become the usual PDF white-is-zero samples.
    if not (black_is_one ^ invert):
        expected = bytes(255 - v for v in expected)
    assert actual.size == original.size
    assert actual.tobytes() == expected


def test_group4_control_is_unchanged(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    original, data = tiff_strip(0, group="group4")
    [picture] = images(fax_pdf(tmp_path, data, *original.size, b"/K -1 /BlackIs1 true"))
    assert Image.open(io.BytesIO(picture.data)).convert("L").tobytes() == original.convert("L").tobytes()


@pytest.mark.parametrize("eol", [False, True])
def test_one_dimensional_rows_and_optional_eol(eol):
    bits = (EOL if eol else "") + WHITE8 + (EOL if eol else "") + BLACK8
    assert decode_group3(packed(bits), 8, 2, end_of_line=eol) == [0, 255]


@pytest.mark.parametrize("k", [1, 2, 4, 100])
def test_positive_k_values_are_equivalent(k):
    # Two black rows: a 1D row, then two V(0) codes for its changing elements.
    bits = EOL + "1" + BLACK8 + EOL + "0" + "11" + (EOL + "1") * 6
    assert decode_group3(packed(bits), 8, 2, k=k, end_of_line=True) == [255, 255]


@pytest.mark.parametrize("mixed", [False, True])
def test_rtc_overrides_rows(mixed):
    tag = "1" if mixed else ""
    bits = (EOL + tag + WHITE8) * 2 + (EOL + tag) * 6
    assert decode_group3(packed(bits), 8, 2, k=int(mixed), rows=1) == [0, 0]
    assert decode_group3(packed(bits), 8, 2, k=int(mixed), rows=1, end_of_block=False) == [0]


def test_no_eol_mixed_rows_align_before_the_tag():
    first = "1" + BLACK8
    bits = first + "0" * (-len(first) % 8) + "0" + "11"
    assert decode_group3(packed(bits), 8, 2, k=4, byte_align=True) == [255, 255]


def test_aligned_eol_places_mixed_tag_on_byte_boundary():
    bits = "0000" + EOL + "1" + BLACK8
    bits += "0" * (-(len(bits) + 12) % 8) + EOL + "0" + "11"
    assert decode_group3(packed(bits), 8, 2, k=4, byte_align=True, end_of_line=True) == [255, 255]


def aligned_scan(codes, tags, framing):
    """Align synchronization, always inserting T.4 fill before EOL."""
    bits = ""
    for code, tag in zip(codes, tags):
        prefix = {"eol-start": 0, "tag-start": 12, "data-start": 12 + len(tag)}[framing]
        bits += "0" * (-(len(bits) + prefix) % 8) + EOL + tag + code
    return packed(bits)


def assert_scan_pixels(path, row, width=13, height=8):
    Image = pytest.importorskip("PIL.Image")
    [picture] = images(path)
    actual = Image.open(io.BytesIO(picture.data)).convert("L")
    expected = bytes(0 if (row >> x) & 1 else 255 for _ in range(height) for x in range(width))
    assert actual.size == (width, height)
    assert actual.tobytes() == expected


@pytest.mark.parametrize("end_of_line", [False, True])
@pytest.mark.parametrize("code,row", [("1011111000110111", 1584), ("100011110011000111", 3096),
                                     ("101111100010000111", 3632)])


def test_aligned_eol_keeps_immediately_following_one_dimensional_codes(tmp_path, code, row, end_of_line):
    # Rounding the position after EOL skips four genuine code bits here. Each
    # wrong row still decodes to 13 pels and ends at exactly the correct bit,
    # so falling back only when decoding fails cannot detect the lost pixels.
    data = aligned_scan([code] * 8, [""] * 8, "eol-start")
    assert decode_group3(data, 13, 8, rows=8, end_of_block=False,
                         end_of_line=end_of_line, byte_align=True) == [row] * 8
    parms = b"/Rows 8 /EndOfBlock false /EncodedByteAlign true /EndOfLine %s" % (
        b"true" if end_of_line else b"false")
    assert_scan_pixels(fax_pdf(tmp_path, data, 13, 8, parms), row)


@pytest.mark.parametrize("end_of_line", [False, True])
@pytest.mark.parametrize("framing", ["eol-start", "tag-start", "data-start"])
@pytest.mark.parametrize("two_dimensional", [False, True])
def test_aligned_mixed_sync_never_treats_the_tag_or_data_as_fill(tmp_path, framing, two_dimensional, end_of_line):
    tags = ["0" if two_dimensional and y % 2 else "1" for y in range(8)]
    codes = ["11111" if tag == "0" else "1011111000110111" for tag in tags]
    data = aligned_scan(codes, tags, framing)
    assert decode_group3(data, 13, 8, k=4, rows=8, end_of_block=False,
                         end_of_line=end_of_line, byte_align=True) == [1584] * 8
    parms = b"/K 4 /Rows 8 /EndOfBlock false /EncodedByteAlign true /EndOfLine %s" % (
        b"true" if end_of_line else b"false")
    assert_scan_pixels(fax_pdf(tmp_path, data, 13, 8, parms), 1584)


def test_alignment_skips_only_zero_fill():
    first = "1" + BLACK8
    assert len(first) % 8 == 7
    with pytest.raises(bookport.BookportError, match="nonzero CCITT alignment fill"):
        decode_group3(packed(first + "1" + "0" + "11"), 8, 2, k=4, byte_align=True)


def test_alignment_padding_and_a_vertical_code_are_not_mistaken_for_eol():
    # 1D: five white, eight black. At the next byte boundary, tag 0 +
    # VL(3) + V(0) moves the black run three pels left. The five padding
    # zeros before that tag/code spell eleven zeros and a one: a false EOL.
    first = "1" + "1100" + "000101"
    bits = first + "0" * (-len(first) % 8) + "0" + "0000010" + "1"
    assert decode_group3(packed(bits), 13, 2, k=4, byte_align=True) == [0b1111111100000, 0b1111111111100]


@pytest.mark.parametrize("mixed", [False, True])
@pytest.mark.parametrize("align_rtc", [False, True])
@pytest.mark.parametrize("end_of_line", [False, True])
def test_rtc_units_are_not_byte_aligned_like_rows(mixed, align_rtc, end_of_line):
    tag = "1" if mixed else ""
    bits = "0000" + EOL + tag + WHITE8
    if align_rtc:
        bits += "0" * (-len(bits) % 8)
    bits += (EOL + tag) * 6
    assert decode_group3(packed(bits), 8, 1, k=int(mixed), end_of_line=end_of_line, byte_align=True) == [0]


def test_makeup_and_terminating_codes_form_one_run():
    white72 = "11011" + WHITE8
    black72 = "00110101" + "0000001111" + "000101"
    assert decode_group3(packed(white72 + black72), 72, 2) == [0, (1 << 72) - 1]


def test_recovery_repeats_a_good_row_then_uses_white_for_consecutive_damage():
    bits = EOL + BLACK8 + EOL + "00000000" + EOL + "00000000" + EOL + WHITE8 + EOL * 6
    assert decode_group3(packed(bits), 8, 4, end_of_line=True, damaged_rows=2) == [255, 255, 0, 0]
    with pytest.raises(bookport.BookportError):
        decode_group3(packed(bits), 8, 4, end_of_line=True, damaged_rows=1)
    with pytest.raises(bookport.BookportError):
        decode_group3(packed(bits), 8, 4, damaged_rows=2)  # recovery requires EndOfLine


@pytest.mark.parametrize("bits", ["", "001", EOL, EOL + "00000000", EOL + "11011" + WHITE8])
def test_truncated_or_invalid_rows_raise_only_bookport_error(bits):
    with pytest.raises(bookport.BookportError):
        decode_group3(packed(bits), 8, 2, end_of_line=True)


def test_picture_pixel_budget_is_checked_before_decoding(monkeypatch):
    from bookport import limits
    monkeypatch.setattr(limits, "MAX_PIXELS", 15)
    with pytest.raises(bookport.BookportError, match="more than bookport reads"):
        decode_group3(b"", 8, 2)


@pytest.mark.parametrize("name,value", [("k", -1), ("rows", -1), ("damaged_rows", -1), ("rows", True)])
def test_invalid_parameters_raise_bookport_error(name, value):
    with pytest.raises(bookport.BookportError):
        decode_group3(b"", 8, 2, **{name: value})


@pytest.mark.parametrize("options", [0, 1])
def test_synthetic_scan_survives_pdf_to_epub(tmp_path, options):
    Image = pytest.importorskip("PIL.Image")
    original, data = tiff_strip(options)
    source = fax_pdf(tmp_path, data, *original.size, b"/K %d /BlackIs1 true" % (4 if options else 0))
    target = tmp_path / "scan.epub"
    bookport.convert(source, target)
    [picture] = images(target)
    assert Image.open(io.BytesIO(picture.data)).convert("L").tobytes() == original.convert("L").tobytes()


def test_bounded_damaged_copies_have_only_the_documented_decoder_outcome():
    # Deterministic conformance variants of two invented scan lines, not a
    # corpus or a fuzzing target. Complete lines may still form valid pictures.
    original = packed(EOL + BLACK8 + EOL + WHITE8 + EOL * 6)
    copies = [original[:n] for n in (0, 1, 3, 5, len(original) - 1)]
    for offset in (0, 2, 4, 6):
        copy = bytearray(original)
        copy[offset] ^= 1
        copies.append(bytes(copy))
    for data in copies:
        try:
            result = decode_group3(data, 8, 2, end_of_line=True)
        except bookport.BookportError:
            continue
        assert len(result) <= 2
        assert all(0 <= row <= 255 for row in result)
