"""Committed Facebook fixtures must not carry account ids — plain or base64-encoded."""
import base64
import re
from pathlib import Path

import pytest

FIXTURES = sorted((Path(__file__).parent / "fixtures" / "facebook").glob("*.html"))
_B64 = re.compile(r'"([A-Za-z0-9+/]{16,}={0,2})"')


def _decoded_ids(s: str) -> set[str]:
    out = set()
    for b in _B64.findall(s):
        if not re.search(r"[A-Za-z]", b):
            continue
        try:
            d = base64.b64decode(b + "=" * (-len(b) % 4), validate=True).decode("utf-8")
        except Exception:
            continue
        if re.search(r"\d{9,}", d):
            out.add(d)
    return out


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_no_base64_encoded_account_ids(path):
    assert _decoded_ids(path.read_text()) == set()


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_actor_ids_scrubbed(path):
    s = path.read_text()
    ids = re.findall(r'"__typename": "(?:User|Page|Actor)"[^{}]*?"(?:id|user_id)": "(\d+)"', s)
    assert set(ids) <= {"1"}


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_no_session_tokens(path):
    s = path.read_text()
    for marker in ("fb_dtsg", "DTSGInitialData", '"lsd"', "c_user", "jazoest", "access_token"):
        assert marker not in s
