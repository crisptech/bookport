"""A JPEG 2000 picture in a PDF (JPXDecode) is read with Pillow, when it is installed."""

import io

import pytest

import bookport
from bookport import images

from .test_pdf import BASE, make_pdf, stream


def pillow():
    """Pillow, or a skip: JPEG 2000 needs a build with OpenJPEG (the PyPI wheels have it)."""
    image = pytest.importorskip("PIL.Image")
    features = pytest.importorskip("PIL.features")
    if not features.check("jpg_2000"):
        pytest.skip("this Pillow has no JPEG 2000 (OpenJPEG)")
    return image


def jpx_page(tmp_path, image_mode="RGB", color=(255, 0, 0), size=(16, 16), cs=b"/DeviceRGB", data=None):
    """A one-page PDF whose only content is a JPEG 2000 picture."""
    if data is None:
        Image = pillow()
        buffer = io.BytesIO()
        Image.new(image_mode, size, color).save(buffer, format="JPEG2000")
        data = buffer.getvalue()
    objs = dict(BASE)
    objs[3] = BASE[3].replace(b"/Font << /F1 5 0 R >>", b"/Font << /F1 5 0 R >> /XObject << /Im 6 0 R >>")
    objs[4] = stream(b"q 200 0 0 200 10 10 cm /Im Do Q")
    objs[6] = stream(
        data,
        b"/Type /XObject /Subtype /Image /Width %d /Height %d /BitsPerComponent 8 /ColorSpace %s /Filter /JPXDecode"
        % (size[0], size[1], cs),
    )
    path = tmp_path / "jpx.pdf"
    path.write_bytes(make_pdf(objs))
    return path


def pictures(path):
    return [resource for resource in bookport.read(path).resources.values() if resource.is_image]


def test_a_colour_jpeg2000_picture_is_kept(tmp_path):
    Image = pillow()
    [picture] = pictures(jpx_page(tmp_path))
    assert picture.media_type == "image/png"
    image = Image.open(io.BytesIO(picture.data))
    assert image.size == (16, 16)
    assert image.convert("RGB").getpixel((8, 8)) == (255, 0, 0)


def test_a_grey_jpeg2000_picture_is_kept(tmp_path):
    Image = pillow()
    [picture] = pictures(jpx_page(tmp_path, "L", 128, cs=b"/DeviceGray"))
    image = Image.open(io.BytesIO(picture.data))
    assert image.mode in ("L", "LA")
    assert 120 <= image.getpixel((8, 8)) <= 136


def test_without_pillow_the_picture_is_dropped_not_the_page(tmp_path, monkeypatch):
    path = jpx_page(tmp_path)  # built while Pillow is importable
    assert pictures(path), "the control: Pillow reads it"
    monkeypatch.setattr(images, "_PIL", None)
    assert pictures(path) == []


def test_a_damaged_codestream_is_dropped_without_failing_the_read(tmp_path):
    path = jpx_page(tmp_path, data=b"\xff\x4f\xff\x51not a codestream")
    book = bookport.read(path)  # anything but a BookportError would come out here
    assert [resource for resource in book.resources.values() if resource.is_image] == []


def test_the_picture_is_not_bigger_than_the_limits_allow(tmp_path, monkeypatch):
    from bookport import limits

    pillow()
    monkeypatch.setattr(limits, "MAX_PIXELS", 100)
    assert pictures(jpx_page(tmp_path)) == []
