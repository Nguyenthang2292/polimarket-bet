from __future__ import annotations

import builtins
import zipfile

import pytest

from tools import cookie_refresh


def test_filter_storage_state_keeps_only_provider_material() -> None:
    state = {
        "cookies": [
            {"name": "grok_session", "value": "secret", "domain": ".grok.com"},
            {"name": "other_session", "value": "leak", "domain": ".example.com"},
        ],
        "origins": [
            {"origin": "https://grok.com", "localStorage": [{"name": "a", "value": "b"}]},
            {"origin": "https://example.com", "localStorage": [{"name": "leak", "value": "1"}]},
        ],
    }

    filtered = cookie_refresh._validate_state_or_raise(state, "grok")

    assert filtered == {
        "cookies": [{"name": "grok_session", "value": "secret", "domain": ".grok.com"}],
        "origins": [{"origin": "https://grok.com", "localStorage": [{"name": "a", "value": "b"}]}],
    }


def test_gemini_filter_keeps_google_auth_cookie_but_not_other_origins() -> None:
    state = {
        "cookies": [
            {"name": "sid", "value": "secret", "domain": ".google.com"},
            {"name": "other", "value": "leak", "domain": ".example.com"},
        ],
        "origins": [
            {"origin": "https://gemini.google.com", "localStorage": []},
            {"origin": "https://accounts.google.com", "localStorage": [{"name": "leak", "value": "1"}]},
        ],
    }

    filtered = cookie_refresh._validate_state_or_raise(state, "gemini")

    assert filtered["cookies"] == [{"name": "sid", "value": "secret", "domain": ".google.com"}]
    assert filtered["origins"] == [{"origin": "https://gemini.google.com", "localStorage": []}]


def test_validate_state_rejects_missing_provider_cookie() -> None:
    state = {
        "cookies": [{"name": "other", "value": "leak", "domain": ".example.com"}],
        "origins": [{"origin": "https://example.com", "localStorage": []}],
    }

    with pytest.raises(RuntimeError, match="No grok cookies"):
        cookie_refresh._validate_state_or_raise(state, "grok")


def test_wait_for_login_confirmation_requires_interactive_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_eof(_prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr(builtins, "input", _raise_eof)

    with pytest.raises(RuntimeError, match="explicit operator confirmation"):
        cookie_refresh._wait_for_login_confirmation()


def test_wait_for_login_confirmation_aborts_on_keyboard_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_keyboard_interrupt(_prompt: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", _raise_keyboard_interrupt)

    with pytest.raises(RuntimeError, match="Aborted by operator"):
        cookie_refresh._wait_for_login_confirmation()


def test_safe_extract_zip_rejects_path_traversal(tmp_path) -> None:
    archive_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../evil.exe", "bad")

    with zipfile.ZipFile(archive_path) as archive:
        with pytest.raises(RuntimeError, match="unsafe archive member"):
            cookie_refresh._safe_extract_zip(archive, tmp_path / "out")

    assert not (tmp_path / "evil.exe").exists()


def test_safe_extract_zip_allows_normal_members(tmp_path) -> None:
    archive_path = tmp_path / "ok.zip"
    target = tmp_path / "out"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("nested/obscura.exe", "ok")

    with zipfile.ZipFile(archive_path) as archive:
        cookie_refresh._safe_extract_zip(archive, target)

    assert (target / "nested" / "obscura.exe").read_text() == "ok"
