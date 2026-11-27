import pytest

from app.integrations.ics_import import ALL_DAY, CANCELLED, NO_DURATION, RECURRING
from app.services.imports import ImportSummary

pytestmark = pytest.mark.unit


def test_describes_imported_events() -> None:
    message = ImportSummary(3).describe("timetable.ics")
    assert message == "Imported 3 events from timetable.ics."


def test_uses_singular_for_one_event() -> None:
    assert ImportSummary(1).describe("a.ics") == "Imported 1 event from a.ics."


def test_says_when_nothing_was_imported() -> None:
    assert (
        ImportSummary(0).describe("a.ics") == "No new events were imported from a.ics."
    )


def test_lists_every_skip_reason() -> None:
    summary = ImportSummary(
        1,
        duplicates=2,
        skipped={RECURRING: 2, ALL_DAY: 1, CANCELLED: 1, NO_DURATION: 1},
    )
    assert summary.describe("a.ics") == (
        "Imported 1 event from a.ics. Skipped 2 recurring events (not supported yet), "
        "1 all-day event (not supported yet), 1 cancelled event, "
        "1 event with no end time, 2 already imported."
    )


def test_handles_a_missing_filename() -> None:
    assert ImportSummary(0).describe("") == "No new events were imported from the file."
