"""Scheduling a job: the form (day + hour, Europe/Belgrade in, UTC stored), the view, and where the time shows."""

from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings import schedule
from listings.forms import JobScheduleForm
from listings.models import Job
from listings.tests.test_jobs import JobTestCase, make_ad, make_user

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

    def test_a_day_the_calendar_cannot_show_is_refused(self):
        # The calendar accepts days up to schedule.MAX_DAY, so the form must not accept a later one.
        self.assertTrue(self.form("2100-12-31", "19").is_valid())
        form = self.form("2101-01-01", "10")
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["date"], ["Ennél későbbi napot nem adhatsz meg."])
        self.assertFalse(self.form("9999-12-31", "19").is_valid())

    def test_the_day_field_has_the_latest_day_as_its_max(self):
        self.assertEqual(JobScheduleForm().fields["date"].widget.attrs["max"], "2100-12-31")

    def test_a_later_hour_today_is_fine(self):
        self.assertTrue(self.form("2026-12-07", "11").is_valid())


class JobScheduleViewTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.job = self.make_job()
        self.other_master = make_user("masik@example.com", Role.MASTER)
        self.client.force_login(self.master)
        self.url = reverse("listings:job_schedule", args=[self.job.pk])

    def post(self, day="2026-12-08", hour="10", url=None, now=NOW):
        with at_now(now):
            return self.client.post(url or self.url, {"date": day, "hour": hour})

    def test_get_shows_the_form_for_the_ad(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Csöpög a csap")
        self.assertContains(response, 'name="date"')
        self.assertContains(response, 'name="hour"')

    def test_saving_stores_the_time_as_utc_and_goes_back_to_my_jobs(self):
        response = self.post()
        self.assertRedirects(response, reverse("listings:my_jobs"))
        self.job.refresh_from_db()
        self.assertEqual(self.job.scheduled_at, datetime(2026, 12, 8, 9, 0, tzinfo=dt_timezone.utc))
        self.assertEqual(self.job.scheduled_at.astimezone(BELGRADE).hour, 10)

    def test_summer_time_round_trip(self):
        self.post(day="2027-07-15", hour="14")
        self.job.refresh_from_db()
        self.assertEqual(self.job.scheduled_at, datetime(2027, 7, 15, 12, 0, tzinfo=dt_timezone.utc))
        response = self.client.get(self.url)  # the form shows the stored time back in Belgrade time
        self.assertContains(response, 'value="2027-07-15"')
        self.assertContains(response, '<option value="14" selected>14:00</option>', html=True)

    def test_success_message_is_shown_on_my_jobs(self):
        response = self.client.post(self.url, {"date": "2099-01-05", "hour": "9"}, follow=True)
        self.assertContains(response, "Az időpont elmentve.")

    def test_works_for_assigned_and_in_progress_jobs_and_can_be_changed(self):
        for status in (Job.Status.ASSIGNED, Job.Status.IN_PROGRESS):
            Job.objects.filter(pk=self.job.pk).update(status=status)
            self.assertEqual(self.post(hour="10").status_code, 302, status)
            self.assertEqual(self.post(hour="15").status_code, 302, status)
            self.job.refresh_from_db()
            self.assertEqual(self.job.scheduled_at.astimezone(BELGRADE).hour, 15)

    def test_a_past_time_is_refused_and_nothing_is_saved(self):
        response = self.post(day="2026-12-06")
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Múltbeli időpontot nem adhatsz meg.", status_code=400)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.scheduled_at)

    def test_a_refused_time_keeps_the_old_one(self):
        self.post()
        self.post(day="2026-12-06")
        self.job.refresh_from_db()
        self.assertEqual(self.job.scheduled_at, datetime(2026, 12, 8, 9, 0, tzinfo=dt_timezone.utc))

    def test_bad_input_is_refused(self):
        for data in ({"date": "2026-12-08", "hour": "22"}, {"date": "", "hour": "10"}, {}):
            response = self.client.post(self.url, data)
            self.assertEqual(response.status_code, 400, data)
            self.assertContains(response, 'class="field-error"', status_code=400)  # an empty POST shows errors too
        self.job.refresh_from_db()
        self.assertIsNone(self.job.scheduled_at)

    def test_a_done_job_cannot_be_scheduled(self):
        Job.objects.filter(pk=self.job.pk).update(status=Job.Status.DONE)
        for response in (self.post(), self.client.get(self.url)):
            self.assertRedirects(response, reverse("listings:my_jobs"))
        response = self.client.post(self.url, {"date": "2099-01-05", "hour": "9"}, follow=True)
        self.assertContains(response, "Lezárt munkához már nem adható meg időpont.")
        self.job.refresh_from_db()
        self.assertIsNone(self.job.scheduled_at)

    def test_another_masters_job_is_404_and_stays_unchanged(self):
        self.client.force_login(self.other_master)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.post().status_code, 404)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.scheduled_at)

    def test_the_ad_owner_is_not_a_master_and_gets_403(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post().status_code, 403)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.scheduled_at)

    def test_support_gets_403(self):
        self.client.force_login(make_user("ugyfelszolgalat@example.com", Role.SUPPORT))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post().status_code, 403)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.scheduled_at)

    def test_anonymous_is_sent_to_the_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.post().status_code, 302)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.scheduled_at)

    def test_unknown_job_is_404(self):
        self.assertEqual(self.client.get(reverse("listings:job_schedule", args=[99999])).status_code, 404)


class ScheduledTimeShownTests(JobTestCase):
    """The time is stored in UTC and shown in Belgrade time: 09:00 UTC in winter is 10:00 on the wall clock."""

    TEXT = "2026. december 8. 10:00"

    def setUp(self):
        super().setUp()
        self.job = self.make_job(scheduled_at=datetime(2026, 12, 8, 9, 0, tzinfo=dt_timezone.utc))
        self.other_master = make_user("masik@example.com", Role.MASTER)

    def get(self, user, url):
        self.client.force_login(user)
        return self.client.get(url)

    def test_my_jobs_shows_the_time_instead_of_no_time_yet(self):
        response = self.get(self.master, reverse("listings:my_jobs"))
        self.assertContains(response, self.TEXT)
        self.assertNotContains(response, "Még nincs időpont")

    def test_my_jobs_still_says_no_time_yet_without_one(self):
        Job.objects.filter(pk=self.job.pk).update(scheduled_at=None)
        self.assertContains(self.get(self.master, reverse("listings:my_jobs")), "Még nincs időpont")

    def test_my_jobs_card_links_to_the_form_until_the_job_is_done(self):
        url = reverse("listings:job_schedule", args=[self.job.pk])
        response = self.get(self.master, reverse("listings:my_jobs"))
        self.assertContains(response, url)
        self.assertContains(response, "Időpont módosítása")
        Job.objects.filter(pk=self.job.pk).update(scheduled_at=None)
        self.assertContains(self.get(self.master, reverse("listings:my_jobs")), "Időpont megadása")
        Job.objects.filter(pk=self.job.pk).update(status=Job.Status.DONE)
        self.assertNotContains(self.get(self.master, reverse("listings:my_jobs")), url)

    def test_the_owner_sees_the_time_on_the_ad(self):
        self.assertContains(self.get(self.owner, reverse("listings:ad_detail", args=[self.ad.pk])), self.TEXT)

    def test_the_chosen_master_sees_the_time_on_the_ad(self):
        self.assertContains(self.get(self.master, reverse("listings:ad_detail", args=[self.ad.pk])), self.TEXT)

    def test_another_master_does_not_see_the_time(self):
        response = self.get(self.other_master, reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.TEXT)
        self.assertIsNone(response.context["job"])

    def test_support_does_not_see_the_time_on_the_ad(self):
        support = make_user("ugyfelszolgalat@example.com", Role.SUPPORT)
        response = self.get(support, reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.TEXT)
        self.assertNotIn("job", response.context)

    def test_no_time_set_shows_nothing_extra_on_the_ad(self):
        Job.objects.filter(pk=self.job.pk).update(scheduled_at=None)
        for user in (self.owner, self.master):
            self.assertNotContains(self.get(user, reverse("listings:ad_detail", args=[self.ad.pk])), "Időpont:")

    def test_an_ad_without_a_job_still_opens_for_the_owner_and_masters(self):
        ad = make_ad(self.owner)
        for user in (self.owner, self.master):
            self.assertEqual(self.get(user, reverse("listings:ad_detail", args=[ad.pk])).status_code, 200)
