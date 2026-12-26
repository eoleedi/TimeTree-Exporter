"""Tests for --session-id / TIMETREE_SESSION_ID login."""

import logging

import pytest
import requests

from timetree_exporter import __main__ as main_module
from timetree_exporter.api.auth import AuthenticationError
from timetree_exporter.api.calendar import TimeTreeCalendar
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


def test_explicit_email_overrides_env_session_id(run_main, monkeypatch):
    monkeypatch.setenv("TIMETREE_SESSION_ID", "from-env")
    calls = run_main("-e", "other@example.com", "-c", "abc")
    assert calls == [("other@example.com", "pw")]
    assert FakeTimeTreeCalendar.instances[0].session_id == "from-login"


def test_env_session_id_overrides_env_email(run_main, monkeypatch):
    monkeypatch.setenv("TIMETREE_SESSION_ID", "from-env")
    assert run_main("-c", "abc") == []
    assert FakeTimeTreeCalendar.instances[0].session_id == "from-env"


def test_email_and_session_id_options_conflict(run_main, capsys):
    with pytest.raises(SystemExit) as exc_info:
        run_main("-e", "other@example.com", "--session-id", "abc")
    assert exc_info.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err
    assert FakeTimeTreeCalendar.instances == []


@pytest.mark.parametrize(
    "raw",
    [
        "_session_id=abc",
        " abc \n",
        " _session_id=abc \n",
        "abc;",
        "_session_id=abc;",
        "foo=1; _session_id=abc; bar=2",
        "Cookie: _session_id=abc; bar=2",
        "other_session_id=x; _session_id=abc",
    ],
)
def test_session_id_is_normalised(raw, monkeypatch):
    monkeypatch.delenv("TIMETREE_SESSION_ID", raising=False)
    assert resolve_session_id(raw) == "abc"


def test_resolve_session_id_returns_none_when_unset(monkeypatch):
    monkeypatch.delenv("TIMETREE_SESSION_ID", raising=False)
    assert resolve_session_id(None) is None
    assert resolve_session_id("   ") is None
    assert resolve_session_id("_session_id=;") is None


def test_no_session_id_uses_email_password_login(run_main):
    calls = run_main("-c", "abc")
    assert calls == [("user@example.com", "pw")]
    assert FakeTimeTreeCalendar.instances[0].session_id == "from-login"


def test_public_calendar_wins_over_session_id(run_main):
    calls = run_main("--public-calendar", "--session-id", "abc", "-c", "pub1")
    assert calls == []
    assert FakeTimeTreeCalendar.instances[0].session_id == ""


def test_rejected_session_gives_clear_error_without_leaking_it(run_main, caplog):
    caplog.set_level(logging.DEBUG)
    FakeTimeTreeCalendar.reject = True
    with pytest.raises(SystemExit) as exc_info:
        run_main("--session-id", SECRET, "-c", "abc")
    assert exc_info.value.code == 1
    assert "Session ID was rejected" in caplog.text
    assert SECRET not in caplog.text


def _calendar_with_response(status, body):
    """Return a TimeTreeCalendar whose requests all get the given response."""
    response = requests.Response()
    response.status_code = status
    response._content = body.encode()

    class Session:
        def get(self, *args, **kwargs):
            return response

    calendar = TimeTreeCalendar(SECRET)
    calendar.session = Session()
    return calendar


@pytest.mark.parametrize(
    ("status", "body"),
    [
        # What TimeTree actually returns for a missing or invalid session
        (400, '{"error":{"code":-493,"message":"failed to api request","params":{}}}'),
        (401, "unauthorized"),
        (403, "unauthorized"),
    ],
)
def test_get_metadata_raises_authentication_error_on_rejected_session(status, body, caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(AuthenticationError):
        _calendar_with_response(status, body).get_metadata()
    assert body in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    ("status", "body"),
    [(400, '{"error":{"code":-401}}'), (500, "server error")],
)
def test_get_metadata_other_failures_are_not_session_rejections(status, body):
    with pytest.raises(requests.HTTPError):
        _calendar_with_response(status, body).get_metadata()


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://timetreeapp.com/api/v1/calendars", f"_session_id={SECRET}"),
        ("https://attachments.timetreeapp.com/image", f"_session_id={SECRET}"),
        ("https://example.com/", None),
    ],
)
def test_session_cookie_is_only_sent_to_timetree(url, expected):
    session = TimeTreeCalendar(SECRET).session
    request = session.prepare_request(requests.Request("GET", url))
    assert request.headers.get("Cookie") == expected
