"""Committed fixtures must not carry personal data: Facebook account ids (plain or base64) and phone numbers."""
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


# ---------------------------------------------------------------- phone numbers (all fixtures)
# Moroccan mobile/landline numbers: 0[5-7] + 8 digits, or +212 / 00212 without the leading 0,
# with optional space/dot/dash separators; Arabic-Indic digits are folded to ASCII first.

ALL_FIXTURES = sorted(p for p in (Path(__file__).parent / "fixtures").rglob("*") if p.is_file())

# The only phone-shaped value allowed: the scrub placeholder. Avito's own customer-service number
# (UI strings like "av.subscription.pack.card.contactUs.phone") was replaced with it by the
# sanitizer too, so no real number — not even Avito's — needs allowlisting.
PLACEHOLDER = "0600000000"

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_SEP = r"[ .\-]?"
_PHONE = re.compile(
    rf"(?<![\d+])(?:(?:\+|00){_SEP}212{_SEP}(?:\(0\){_SEP})?|0)[5-7](?:{_SEP}\d){{8}}(?!\d)"
)


def phone_numbers(text: str) -> set[str]:
    """Phone numbers in `text`, normalised to 0XXXXXXXXX (placeholder excluded)."""
    found = set()
    for m in _PHONE.finditer(text.translate(_DIGITS)):
        digits = re.sub(r"\D", "", m.group())
        norm = "0" + digits[-9:]
        if norm != PLACEHOLDER:
            found.add(norm)
    return found


@pytest.mark.parametrize(
    "planted",
    [
        "appelez le 0612345678 svp",
        "tel: 06 12 34 56 78",
        "06.12.34.56.78",
        "07-12-34-56-78",
        "fixe 0537 12 34 56",
        "WhatsApp +212612345678",
        "+212 6 12 34 56 78",
        "+212 (0)6 12 34 56 78",
        "00212712345678",
        "رقم الهاتف ٠٦١٢٣٤٥٦٧٨",
        '"number":"0661234567"',
    ],
)
def test_detector_catches_planted_numbers(planted):
    assert phone_numbers(planted), planted


@pytest.mark.parametrize(
    "harmless",
    [
        PLACEHOLDER,
        "📞 Contact : 0600000000 | 0600000000",
        "listId 58468218, images/10153644696?t=images",  # ids and image numbers aren't phones
        "price 0612345678901 (13 digits)",
        "2026-06-15T13:57:19",
        "0812345678",  # not a 05/06/07 prefix
    ],
)
def test_detector_ignores_placeholder_and_other_numbers(harmless):
    assert phone_numbers(harmless) == set()


@pytest.mark.parametrize("path", ALL_FIXTURES, ids=lambda p: str(p.relative_to(p.parents[1])))
def test_fixture_has_no_phone_numbers(path):
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        pytest.skip("binary file")
    assert phone_numbers(text) == set()
