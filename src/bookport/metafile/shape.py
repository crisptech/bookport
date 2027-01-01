"""Text as Windows draws a metafile's ExtTextOut: Arabic letters joined (Unicode's joining types and the Arabic
Presentation Forms-B, lam-alef ligatures) and right-to-left runs put in display order (a small form of the Unicode
bidirectional algorithm: strong letters, numbers kept left to right inside right-to-left text, neutrals taking the
direction around them)."""

from __future__ import annotations

from unicodedata import bidirectional, decomposition

_KINDS = ["<isolated>", "<final>", "<initial>", "<medial>"]


def _forms() -> dict[str, list[int]]:
    """Each letter's joined forms (isolated, final and, for one that joins the next letter too, initial and medial), from
    Unicode's own data: Arabic, Persian, Urdu, Pashto, Sindhi, Uyghur, Kurdish."""
    found: dict[str, dict[int, int]] = {}
    for cp in [*range(0xFB50, 0xFBFF + 1), *range(0xFE80, 0xFEF5)]:
        kind, _, letter = decomposition(chr(cp)).partition(" ")
        if kind in _KINDS and letter and " " not in letter:
            found.setdefault(chr(int(letter, 16)), {})[_KINDS.index(kind)] = cp
    del found["\u0649"][2], found["\u0649"][3]  # alef maksura ends its word (its other forms are Uyghur's)
    out = {ch: [forms[k] for k in sorted(forms)] for ch, forms in found.items()}
    out["\u06d5"] = out["\u0647"][:2]  # ae: a heh that joins on its right only
    return out


_FORMS = _forms()
# joining types: R joins on its right only, D on both sides, C causes joining
_R = {ch for ch, forms in _FORMS.items() if len(forms) == 2}
_D = {ch for ch, forms in _FORMS.items() if len(forms) == 4}
_C = {"\u0640", "\u200d"}  # tatweel, zero width joiner
LAM_ALEF = {"آ": 0xFEF5, "أ": 0xFEF7, "إ": 0xFEF9, "ا": 0xFEFB}


def _transparent(ch: str) -> bool:
    o = ord(ch)
    return 0x064B <= o <= 0x065F or o == 0x0670 or 0x06D6 <= o <= 0x06ED


def _joins_left(ch: str | None) -> bool:  # can join the next letter (in reading order)
    return ch is not None and (ch in _D or ch in _C)


def _joins_right(ch: str | None) -> bool:  # can join the letter before it
    return ch is not None and (ch in _D or ch in _R or ch in _C)


def shape(text: str, advances: list[float]) -> tuple[str, list[float], list[str]]:
    """Arabic letters in their joined forms, in logical order: (shaped text, advance of each, the source text each
    shaped character stands for). A lam-alef ligature takes both letters' advances."""
    if not any(0x0600 <= ord(c) <= 0x06FF for c in text):
        return text, list(advances), list(text)
    out, adv, src = [], [], []
    n = len(text)

    def neighbour(i: int, step: int) -> str | None:
        j = i + step
        while 0 <= j < n and _transparent(text[j]):
            j += step
        return text[j] if 0 <= j < n else None

    i = 0
    while i < n:
        ch = text[i]
        if ch not in _FORMS:
            out.append(ch)
            adv.append(advances[i])
            src.append(ch)
            i += 1
            continue
        prev = neighbour(i, -1)
        joined_before = _joins_left(prev) and _joins_right(ch)
        if ch == "ل":
            j = i + 1
            while j < n and _transparent(text[j]):
                j += 1
            if j < n and text[j] in LAM_ALEF:
                lig = LAM_ALEF[text[j]] + (1 if joined_before else 0)
                out.append(chr(lig))
                adv.append(advances[i] + advances[j])
                src.append(text[i:j + 1])
                for k in range(i + 1, j):  # marks between them stay
                    out.append(text[k])
                    adv.append(0.0)
                    src.append("")
                i = j + 1
                continue
        nxt = neighbour(i, 1)
        joined_after = _joins_left(ch) and _joins_right(nxt)
        forms = _FORMS[ch]
        if len(forms) == 4:
            k = 3 if joined_before and joined_after else 1 if joined_before else 2 if joined_after else 0
        elif len(forms) == 2:
            k = 1 if joined_before else 0
        else:
            k = 0
        out.append(chr(forms[k]))
        adv.append(advances[i])
        src.append(ch)
        i += 1
    return "".join(out), adv, src


def char_kind(ch: str) -> str:
    o = ord(ch)
    if 0x0590 <= o <= 0x08FF or 0xFB1D <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
        if 0x0660 <= o <= 0x0669 or 0x06F0 <= o <= 0x06F9:
            return "N"  # Arabic-Indic digits: numbers
        if 0x064B <= o <= 0x065F or o == 0x0670:
            return "M"
        return "R"
    if ch.isdigit():
        return "N"
    if ch.isalpha():
        return "L"
    return "W"  # spaces, punctuation: take the direction around them


def has_rtl(text: str) -> bool:
    return any(char_kind(c) == "R" for c in text)


_PAIRS = {"(": ")", "[": "]", "{": "}", "\u2045": "\u2046", "\u207d": "\u207e", "\u208d": "\u208e", "\u3008": "\u3009",
          "\u300a": "\u300b", "\u300c": "\u300d", "\u300e": "\u300f", "\u3010": "\u3011", "\uff08": "\uff09"}
MIRRORED = {**{b: a for a, b in _PAIRS.items()}, **_PAIRS, "<": ">", ">": "<", "\u00ab": "\u00bb", "\u00bb": "\u00ab",
            "\u2039": "\u203a", "\u203a": "\u2039", "\u2264": "\u2265", "\u2265": "\u2264"}


def levels(chars, rtl: bool = False) -> list[int]:
    """The level of each character of a line (UAX #9, without the explicit embeddings): odd ones read from right to left, higher
    ones lie inside lower ones. ``chars`` is a string or a list of what each place of the line stands for."""
    base = 1 if rtl else 0
    side = "R" if rtl else "L"
    kinds = [bidirectional(ch[0]) or "ON" if ch else "BN" for ch in chars]
    if not rtl and not any(k in ("R", "AL", "AN") for k in kinds):
        return [0] * len(kinds)
    n = len(kinds)
    last = strong = side
    for i, k in enumerate(kinds):  # W1 to W3: marks go with their letter, digits after Arabic letters are Arabic numbers
        if k in ("NSM", "BN"):
            k = last
        last = k
        if k in ("L", "R", "AL"):
            strong = k
        kinds[i] = "AN" if k == "EN" and strong == "AL" else k
    kinds = ["R" if k == "AL" else k for k in kinds]
    for i in range(1, n - 1):  # W4: one separator between two numbers of a kind
        k, before = kinds[i], kinds[i - 1]
        if before == kinds[i + 1] and (k == "CS" and before in ("EN", "AN") or k == "ES" and before == "EN"):
            kinds[i] = before
    i = 0
    while i < n:  # W5: signs such as % and $ beside a number
        j = i
        while j < n and kinds[j] == "ET":
            j += 1
        if j > i and ((i and kinds[i - 1] == "EN") or (j < n and kinds[j] == "EN")):
            kinds[i:j] = ["EN"] * (j - i)
        i = j + 1
    strong = side
    for i, k in enumerate(kinds):  # W6, W7
        if k in ("L", "R"):
            strong = k
        kinds[i] = "L" if k == "EN" and strong == "L" else k if k in ("L", "R", "EN", "AN") else "S" if k in ("S", "B") else "ON"
    ways = {"L": "L", "R": "R", "EN": "R", "AN": "R"}
    opened: list[tuple[int, str]] = []
    pairs = []
    for i, ch in enumerate(chars):
        if kinds[i] != "ON":
            continue
        if ch in _PAIRS:
            opened.append((i, _PAIRS[ch]))
        elif any(ch == closing for _at, closing in opened):
            while opened:
                at, closing = opened.pop()
                if closing == ch:
                    pairs.append((at, i))
                    break
    for a, b in sorted(pairs):  # N0: a pair of brackets reads as what it holds
        inside = {ways[k] for k in kinds[a + 1:b] if k in ways}
        if side in inside:
            kinds[a] = kinds[b] = side
        elif inside:
            before = next((ways[k] for k in reversed(kinds[:a]) if k in ways), side)
            kinds[a] = kinds[b] = before if before in inside else side
    i = 0
    while i < n:  # N1, N2: what has no direction takes that of both its sides, else the line's
        j = i
        while j < n and kinds[j] == "ON":
            j += 1
        if j > i:
            before = ways.get(kinds[i - 1], side) if i else side
            after = ways.get(kinds[j], side) if j < n else side
            kinds[i:j] = [before if before == after else side] * (j - i)
        i = j + 1
    inner = {"L": 2 * base, "R": 1, "EN": 2, "AN": 2, "S": base}
    return [inner[k] for k in kinds]


def display_order(line: list[int]) -> list[int]:
    """The places of a line's characters from left to right, by their levels (UAX #9, L2)."""
    order = list(range(len(line)))
    for level in range(max(line, default=0), 0, -1):
        i = 0
        while i < len(order):
            j = i
            while j < len(order) and line[order[j]] >= level:
                j += 1
            order[i:j] = order[i:j][::-1]
            i = j + 1
    return order


def visual_order(text: str, rtl_base: bool = False) -> list[int]:
    """The indexes of ``text`` in display order, left to right."""
    return display_order(levels(text, rtl_base))


def displayed(text: str, rtl_base: bool = False) -> tuple[str, list[int]]:
    """What is drawn for each character of a line, the brackets and signs of right-to-left text turned round (UAX #9, L4), and
    their indexes in display order."""
    line = levels(text, rtl_base)
    return "".join(MIRRORED.get(ch, ch) if level % 2 else ch for ch, level in zip(text, line, strict=True)), display_order(line)
