"""Scheduling a job: the form (day + hour, Europe/Belgrade in, UTC stored), the view, and where the time shows."""

from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase

from listings import schedule
from listings.forms import JobScheduleForm
from listings.models import Job
from listings.tests.test_jobs import JobTestCase

BELGRADE = ZoneInfo("Europe/Belgrade")
# Monday 2026-12-07, 10:03 in Belgrade (winter time, UTC+1).
NOW = datetime(2026, 12, 7, 10, 3, tzinfo=BELGRADE)


def at_now(moment):
    return mock.patch("django.utils.timezone.now", return_value=moment)


class CanScheduleTests(JobTestCase):
    def test_assigned_and_in_progress_jobs_can_be_scheduled(self):
        for status in (Job.Status.ASSIGNED, Job.Status.IN_PROGRESS):
            self.assertTrue(Job(ad=self.ad, master=self.master, status=status).can_schedule, status)

    def test_done_job_cannot_be_scheduled(self):
        self.assertFalse(Job(ad=self.ad, master=self.master, status=Job.Status.DONE).can_schedule)


class WorkingHoursTests(TestCase):
    def test_hours_run_from_7_to_19_and_one_constant_feeds_the_form(self):
        self.assertEqual(list(schedule.HOURS), list(range(7, 20)))
        form = JobScheduleForm()
        self.assertEqual([value for value, _ in form.fields["hour"].choices], list(schedule.HOURS))
        self.assertEqual(form.fields["hour"].choices[0][1], "07:00")
        self.assertEqual(form.fields["hour"].choices[-1][1], "19:00")


class JobScheduleFormTests(TestCase):
    def form(self, day, hour, now=NOW):
        with at_now(now):
            form = JobScheduleForm({"date": day, "hour": hour})
            form.is_valid()
        return form

    def test_day_and_hour_are_read_in_belgrade_and_stored_as_utc_in_winter(self):
        form = self.form("2026-12-08", "10")
        self.assertTrue(form.is_valid(), form.errors)
        value = form.cleaned_data["scheduled_at"]
        self.assertEqual(value, datetime(2026, 12, 8, 9, 0, tzinfo=dt_timezone.utc))  # UTC+1
        self.assertEqual(value.astimezone(BELGRADE).hour, 10)

    def test_summer_time_is_utc_plus_2(self):
        form = self.form("2027-07-15", "10")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["scheduled_at"], datetime(2027, 7, 15, 8, 0, tzinfo=dt_timezone.utc))

    def test_first_and_last_hour_are_accepted(self):
        for hour in ("7", "19"):
            self.assertTrue(self.form("2026-12-08", hour).is_valid(), hour)

    def test_hours_outside_the_range_or_not_a_number_are_refused(self):
        for hour in ("6", "20", "0", "23", "10.5", "abc", ""):
            form = self.form("2026-12-08", hour)
            self.assertFalse(form.is_valid(), hour)
            self.assertIn("hour", form.errors)

    def test_missing_or_bad_day_is_refused(self):
        for day in ("", "nem-datum", "2026-13-40"):
            form = self.form(day, "10")
            self.assertFalse(form.is_valid(), day)
            self.assertIn("date", form.errors)

    def test_a_past_time_is_refused_with_a_hungarian_message(self):
        form = self.form("2026-12-07", "8")  # today 08:00, now 10:03
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["date"], ["Múltbeli időpontot nem adhatsz meg."])
        self.assertFalse(self.form("2026-12-06", "12").is_valid())

    def test_grace_of_five_minutes_is_inclusive(self):
        # 10:00 is accepted until exactly 10:05:00 and refused after.
        self.assertTrue(self.form("2026-12-07", "10", now=NOW).is_valid())  # 3 minutes late
        self.assertTrue(self.form("2026-12-07", "10", now=NOW.replace(minute=5)).is_valid())
        late = NOW.replace(minute=5) + timedelta(seconds=1)
        self.assertFalse(self.form("2026-12-07", "10", now=late).is_valid())

    def test_a_later_hour_today_is_fine(self):
        self.assertTrue(self.form("2026-12-07", "11").is_valid())
