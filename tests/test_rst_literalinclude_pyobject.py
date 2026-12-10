"""reStructuredText: ``literalinclude`` with Sphinx's ``:pyobject:`` option includes one object."""

import pytest

import bookport

SOURCE = '''"""A small module."""
import functools

LIMIT = 3


def plain(a, b):
    """Add two numbers."""
    return a + b


@functools.total_ordering
@functools.cache
class Shape:
    """A decorated class."""

    sides = 0

    def area(self):
        return 0

    @property
    def name(self):
        return type(self).__name__


class Square(Shape):
    def area(self):
        side = 2
        return side * side


if LIMIT:
    async def fetch():
        return LIMIT


def plain(a, b):  # noqa: F811
    return a - b
'''
NOT_FOUND = "literalinclude :pyobject: didn't find the object"


def _read(tmp_path, options, source=SOURCE, name="shapes.py"):
    (tmp_path / name).write_text(source, encoding="utf-8")
    doc = tmp_path / "doc.rst"
    doc.write_text(f"Title\n=====\n\n.. literalinclude:: {name}\n{options}\nafter\n", encoding="utf-8")
    book = bookport.read(doc)
    code = [pre for href, _doc in book.documents() for pre in book.tree(href).iter("pre")]
    assert len(code) == 1
    return "".join(code[0].itertext()), book


def test_a_method_is_included_by_its_dotted_name(tmp_path):
    code, book = _read(tmp_path, "   :pyobject: Square.area\n")

    assert code == "    def area(self):\n        side = 2\n        return side * side"
    assert not [note for note in book.lost if "pyobject" in note]


def test_a_decorated_class_starts_at_its_first_decorator(tmp_path):
    code, _book = _read(tmp_path, "   :pyobject: Shape\n")

    assert code == ("@functools.total_ordering\n@functools.cache\nclass Shape:\n"
                    '    """A decorated class."""\n\n    sides = 0\n\n    def area(self):\n        return 0\n\n'
                    "    @property\n    def name(self):\n        return type(self).__name__")


def test_a_decorated_method_keeps_its_decorator(tmp_path):
    code, _book = _read(tmp_path, "   :pyobject: Shape.name\n")

    assert code == "    @property\n    def name(self):\n        return type(self).__name__"


def test_a_function_defined_twice_means_its_last_definition(tmp_path):
    code, _book = _read(tmp_path, "   :pyobject: plain\n")

    assert code == "def plain(a, b):  # noqa: F811\n    return a - b"


def test_a_function_inside_an_if_block_is_found(tmp_path):
    code, _book = _read(tmp_path, "   :pyobject: fetch\n")

    assert code == "    async def fetch():\n        return LIMIT"


def test_lines_and_dedent_count_within_the_object(tmp_path):
    code, _book = _read(tmp_path, "   :pyobject: Square.area\n   :lines: 2-3\n   :dedent: 8\n")

    assert code == "side = 2\nreturn side * side"


@pytest.mark.parametrize("name", ["Missing", "Square.missing", "area", "LIMIT", "plain.a"])
def test_a_name_that_is_not_there_keeps_the_whole_file_and_says_so(tmp_path, name):
    code, book = _read(tmp_path, f"   :pyobject: {name}\n")

    assert code == SOURCE.rstrip("\n")
    assert [note for note in book.lost if NOT_FOUND in note]


def test_a_file_that_is_not_python_keeps_the_whole_file_and_says_so(tmp_path):
    code, book = _read(tmp_path, "   :pyobject: main\n", source="def main(:\n    oops\n", name="broken.py")

    assert code == "def main(:\n    oops"
    assert [note for note in book.lost if NOT_FOUND in note]


def test_control_without_pyobject_the_whole_file_is_included_with_no_note(tmp_path):
    code, book = _read(tmp_path, "")

    assert code == SOURCE.rstrip("\n")
    assert not [note for note in book.lost if "pyobject" in note]
