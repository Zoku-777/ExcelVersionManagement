"""Guard rails for the bilingual front end.

The UI ships two flat dictionaries in ``app/static/js/i18n.js``.  These tests keep
them honest: the two languages must expose the same keys, and every error code
the backend can emit must have a translation.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
I18N = ROOT / "app" / "static" / "js" / "i18n.js"

_ENTRY = re.compile(r"^\s*'([^']+)':\s*(.*?),?\s*$", re.MULTILINE)
_API_ERROR_CODE = re.compile(r'api_error\(\s*[^,]+,\s*"([a-z0-9_.]+)"')


def _load_dicts() -> dict[str, dict[str, str]]:
    source = I18N.read_text(encoding="utf-8")
    # The dictionaries are literal objects: split on the top level language keys.
    blocks = re.split(r"^\s{4}(zh|en):\s*\{", source, flags=re.MULTILINE)
    assert len(blocks) == 5, "i18n.js layout changed, update this test"

    result: dict[str, dict[str, str]] = {}
    for index in range(1, len(blocks), 2):
        language = blocks[index]
        body = blocks[index + 1].split("\n    },")[0]
        result[language] = {key: value for key, value in _ENTRY.findall(body)}
    return result


@pytest.fixture(scope="module")
def dictionaries() -> dict[str, dict[str, str]]:
    return _load_dicts()


def test_both_languages_are_defined(dictionaries):
    assert set(dictionaries) == {"zh", "en"}
    assert len(dictionaries["zh"]) > 100


def test_language_key_sets_match(dictionaries):
    zh, en = set(dictionaries["zh"]), set(dictionaries["en"])
    assert zh - en == set(), f"missing English translations: {sorted(zh - en)}"
    assert en - zh == set(), f"missing Chinese translations: {sorted(en - zh)}"


def test_no_translation_is_empty(dictionaries):
    for language, entries in dictionaries.items():
        empty = sorted(key for key, value in entries.items() if not value.strip())
        assert empty == [], f"{language} has empty translations: {empty}"


def test_placeholders_match_across_languages(dictionaries):
    def placeholders(text: str) -> set[str]:
        return set(re.findall(r"\{(\w+)\}", text))

    mismatched = {
        key: (
            placeholders(dictionaries["zh"][key]),
            placeholders(dictionaries["en"][key]),
        )
        for key in dictionaries["zh"]
        if placeholders(dictionaries["zh"][key])
        != placeholders(dictionaries["en"][key])
    }
    assert mismatched == {}


def test_every_backend_error_code_is_translated(dictionaries):
    """``ApiError.text`` looks up ``error.<code>`` and falls back to the message."""
    codes: set[str] = set()
    for path in (ROOT / "app").rglob("*.py"):
        codes.update(_API_ERROR_CODE.findall(path.read_text(encoding="utf-8")))

    assert codes, "no api_error() codes were found - has the helper been renamed?"
    missing = sorted(
        code for code in codes if f"error.{code}" not in dictionaries["zh"]
    )
    assert missing == [], f"untranslated error codes: {missing}"


def test_error_codes_found_in_the_routers_are_covered(dictionaries):
    """Spot check a few codes that the UI is expected to render."""
    for code in [
        "auth.invalid_credentials",
        "auth.account_disabled",
        "perm.denied",
        "project.not_found",
        "project.already_initialised",
        "sheet.name_taken",
        "sheet.last_sheet",
        "sheet.too_many_rows",
        "file.too_large",
        "file.invalid_format",
        "file.parse_failed",
        "user.username_taken",
        "user.has_projects",
        "role.system_locked",
        "role.in_use",
        "version.not_found",
        "version.snapshot_missing",
    ]:
        assert f"error.{code}" in dictionaries["zh"], code
        assert f"error.{code}" in dictionaries["en"], code
