from datetime import datetime, timezone as dt_timezone
from types import SimpleNamespace

from django.test import SimpleTestCase, override_settings

from core.api import _hye_acquisition_days


@override_settings(TIME_ZONE="America/Denver")
class HyeChartAcquisitionDaysTests(SimpleTestCase):
    def test_raw_file_date_takes_precedence_and_uses_site_timezone(self):
        raw = SimpleNamespace(acquired_at=datetime(2026, 12, 9, 1, tzinfo=dt_timezone.utc))
        run = SimpleNamespace(acquisition_started_at=datetime(2026, 12, 7, 12, tzinfo=dt_timezone.utc))
        self.assertEqual(_hye_acquisition_days((run, raw)), ["2026-12-08"])

    def test_run_dates_are_used_when_raw_metadata_is_missing(self):
        run = SimpleNamespace(acquisition_started_at=datetime(2026, 12, 8, 12))
        self.assertEqual(_hye_acquisition_days((run, None)), ["2026-12-08"])
        run = SimpleNamespace(acquisition_ended_at=datetime(2026, 12, 8, 13))
        self.assertEqual(_hye_acquisition_days((run, None)), ["2026-12-08"])

    def test_pair_days_are_deduplicated_and_sorted(self):
        a = SimpleNamespace(acquisition_started_at=datetime(2026, 12, 9, 12))
        b = SimpleNamespace(acquisition_started_at=datetime(2026, 12, 8, 12))
        self.assertEqual(_hye_acquisition_days((a, None), (b, None)), ["2026-12-08", "2026-12-09"])
        self.assertEqual(_hye_acquisition_days((b, None), (b, None)), ["2026-12-08"])

    def test_missing_acquisition_metadata_does_not_use_processing_dates(self):
        run = SimpleNamespace(finished_at=datetime(2026, 12, 8, 12))
        self.assertEqual(_hye_acquisition_days((run, None), (None, None)), [])
