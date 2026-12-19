"""MA due date: a date-only value is the end of that local working day, never midnight UTC."""
from datetime import date, datetime, timezone

from app.domains.workflow import stage_service
from app.services import tat_replan
from app.services.ma_intake import parse_ma_due


def test_date_only_due_is_end_of_local_day():
    due = parse_ma_due("2026-12-18")
    assert due == tat_replan.at_local(date(2026, 12, 18))
    local = due.astimezone(stage_service.get_app_timezone())
    assert local.date() == date(2026, 12, 18) and local.hour >= 12   # evening of the due day, not 05:30


def test_full_timestamp_is_kept():
    assert parse_ma_due("2026-12-18T09:30:00Z") == datetime(2026, 12, 18, 9, 30, tzinfo=timezone.utc)
