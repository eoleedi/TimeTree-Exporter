"""Tests for --session-id / TIMETREE_SESSION_ID login."""

import logging

import pytest

from timetree_exporter import __main__ as main_module
from timetree_exporter.api.auth import AuthenticationError
from timetree_exporter.cli import resolve_session_id

SECRET = "s3cr3t-session-value"


class FakeTimeTreeCalendar:
    """Stand-in for TimeTreeCalendar that records the session ID."""

    instances = []
    reject = False

    def __init__(self, session_id):
        self.session_id = session_id
        FakeTimeTreeCalendar.instances.append(self)

    def get_metadata(self):
        if FakeTimeTreeCalendar.reject:
            raise AuthenticationError("Session was rejected by TimeTree")
        return [{"deactivated_at": None, "alias_code": "abc", "name": "Cal", "id": 1}]


class FakeExporter:
    """Exporter stub so main() never touches the network or disk."""

    def __init__(self, calendar, *args, **kwargs):
        self.calendar = calendar

    def export(self):
        pass


@pytest.fixture
def run_main(monkeypatch):
    """Run main() with the given argv; return the mocked login."""
    FakeTimeTreeCalendar.instances = []
    FakeTimeTreeCalendar.reject = False
    monkeypatch.delenv("TIMETREE_SESSION_ID", raising=False)
    monkeypatch.setenv("TIMETREE_EMAIL", "user@example.com")
    monkeypatch.setenv("TIMETREE_PASSWORD", "pw")
    calls = []

    def fake_login(email, password):
        calls.append((email, password))
        return "from-login"

    monkeypatch.setattr(main_module, "login", fake_login)
    monkeypatch.setattr(main_module, "TimeTreeCalendar", FakeTimeTreeCalendar)
    monkeypatch.setattr(main_module, "Exporter", FakeExporter)

    def _run(*argv):
        monkeypatch.setattr("sys.argv", ["timetree-exporter", *argv])
        main_module.main()
        return calls

    return _run


def test_cli_session_id_skips_login(run_main):
    calls = run_main("--session-id", "abc", "-c", "abc")
    assert calls == []
    assert FakeTimeTreeCalendar.instances[0].session_id == "abc"


def test_env_session_id_skips_login(run_main, monkeypatch):
    monkeypatch.setenv("TIMETREE_SESSION_ID", "abc")
    calls = run_main("-c", "abc")
    assert calls == []
    assert FakeTimeTreeCalendar.instances[0].session_id == "abc"


def test_cli_session_id_overrides_env(run_main, monkeypatch):
    monkeypatch.setenv("TIMETREE_SESSION_ID", "from-env")
    run_main("--session-id", "from-cli", "-c", "abc")
    assert FakeTimeTreeCalendar.instances[0].session_id == "from-cli"


@pytest.mark.parametrize("raw", ["_session_id=abc", " abc \n", " _session_id=abc \n"])
def test_session_id_is_normalised(raw, monkeypatch):
    monkeypatch.delenv("TIMETREE_SESSION_ID", raising=False)
    assert resolve_session_id(raw) == "abc"


def test_resolve_session_id_returns_none_when_unset(monkeypatch):
    monkeypatch.delenv("TIMETREE_SESSION_ID", raising=False)
    assert resolve_session_id(None) is None
    assert resolve_session_id("   ") is None


def test_no_session_id_uses_email_password_login(run_main):
    calls = run_main("-c", "abc")
    assert calls == [("user@example.com", "pw")]
    assert FakeTimeTreeCalendar.instances[0].session_id == "from-login"


def test_public_calendar_wins_over_session_id(run_main):
    calls = run_main("--public-calendar", "--session-id", "abc", "-c", "pub1")
    assert calls == []
    assert FakeTimeTreeCalendar.instances[0].session_id == ""


def test_rejected_session_gives_clear_error_without_leaking_it(run_main, caplog):
    FakeTimeTreeCalendar.reject = False
    caplog.set_level(logging.DEBUG)
    # reject is reset by the fixture, so enable it after setup via the class flag
    FakeTimeTreeCalendar.reject = True
    with pytest.raises(SystemExit) as exc_info:
        run_main("--session-id", SECRET, "-c", "abc")
    assert exc_info.value.code == 1
    assert "Session ID was rejected" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize("status", [401, 403])
def test_get_metadata_raises_authentication_error_on_rejected_session(status, caplog):
    from timetree_exporter.api.calendar import TimeTreeCalendar

    class Response:
        status_code = status
        text = "unauthorized"

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    calendar = TimeTreeCalendar(SECRET)
    calendar.session = Session()
    with pytest.raises(AuthenticationError):
        calendar.get_metadata()
    assert SECRET not in caplog.text
