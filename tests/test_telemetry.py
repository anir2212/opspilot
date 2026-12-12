"""Optional telemetry must not be able to stop the service it observes.

On 9 December the demo containers crash-looped on
`ImportError: cannot import name 'LoggingHandler' from 'opentelemetry.sdk._logs'`.
Those names live in a private SDK module and the images install an unpinned
version range, so a new release moved them. The API, gateway, payments and
backups services all died for an opt-in observability feature.
"""
import logging
import sys
from unittest import mock

from opspilot import telemetry


def _reset() -> None:
    telemetry._configured = False


def test_a_missing_sdk_name_disables_telemetry_instead_of_raising(monkeypatch, caplog):
    """The 9 December failure: the import fails and must not reach the caller."""
    _reset()
    monkeypatch.setenv("OPSPILOT_OTEL_ENABLED", "1")
    app = object()
    # A None entry in sys.modules makes `from ... import ...` raise ImportError,
    # which is how a moved or renamed SDK name presents itself.
    with mock.patch.dict(sys.modules, {"opentelemetry.sdk._logs": None}):
        with caplog.at_level(logging.ERROR, logger="opspilot"):
            telemetry.configure_telemetry(app, "opspilot-api")

    assert "telemetry disabled" in caplog.text
    # It must not record itself as configured, so a corrected deployment retries.
    assert telemetry._configured is False
    _reset()


def test_telemetry_stays_off_unless_explicitly_enabled(monkeypatch):
    """Tests and local runs stay quiet: nothing is imported or configured."""
    _reset()
    monkeypatch.delenv("OPSPILOT_OTEL_ENABLED", raising=False)
    # If this tried to import the SDK it would raise, because the name is poisoned.
    with mock.patch.dict(sys.modules, {"opentelemetry.sdk._logs": None}):
        telemetry.configure_telemetry(object(), "opspilot-api")
    assert telemetry._configured is False
