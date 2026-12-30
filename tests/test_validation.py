import re

E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")


def test_accepts_international_number():
    assert E164_RE.fullmatch("+967712345678")


def test_rejects_missing_plus():
    assert not E164_RE.fullmatch("967712345678")


def test_rejects_letters():
    assert not E164_RE.fullmatch("+9677ABC5678")


def test_rejects_too_short():
    assert not E164_RE.fullmatch("+123")
