"""MathML as Word's equations and other programs write it, as TeX."""

import xml.etree.ElementTree as ET

import pytest

from bookport import mathml

LIM = "<munder><mi>lim</mi><mrow><mi>x</mi><mo>→</mo><mn>0</mn></mrow></munder>"
CASES = ("<mo fence='true' form='prefix'>{</mo><mtable><mtr><mtd columnalign='left'>%s</mtd><mtd columnalign='left'><mi>x</mi></mtd></mtr>"
         "<mtr><mtd columnalign='left'>%s</mtd><mtd columnalign='left'><mi>y</mi></mtd></mtr></mtable><mo fence='true' form='postfix'></mo>")


@pytest.mark.parametrize(("inner", "tex"), [
    (LIM + "<mo>\u2061</mo><mi>x</mi>", r"\lim_{x \to 0}x"),
    (LIM.replace("lim", "max"), r"\max_{x \to 0}"),
    ("<munder><mi>A</mi><mi>x</mi></munder>", r"\underset{x}{A}"),  # no function: as it was
    ("<mover><mrow><mi>a</mi><mi>b</mi></mrow><mo stretchy='true'>¯</mo></mover>", r"\overline{a b}"),
    ("<munder><mrow><mi>a</mi><mi>b</mi></mrow><mo stretchy='true'>_</mo></munder>", r"\underline{a b}"),
    ("<mover><mi>a</mi><mo>*</mo></mover>", r"\overset{*}{a}"),
    ("<mrow>" + CASES % ("", "") + "</mrow>", r"\begin{cases} x \\ y \end{cases}"),
    ("<mrow>" + CASES % ("", "<mi>z</mi>") + "</mrow>", r"\begin{cases} & x \\ z & y \end{cases}"),
])
def test_equations_from_word_are_tex_as_a_person_writes_it(inner, tex):
    el = ET.fromstring(f'<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">{inner}</math>')
    said = " ".join(mathml.to_tex(el).split())
    assert said.replace(r"\left", "").replace(r"\right", "").replace(" ", "") == tex.replace(" ", "")
