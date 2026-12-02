"""The calendar page (/naptar/): who can open it, what it shows, the navigation, the number of queries."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest import mock
from zoneinfo import ZoneInfo

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import Role
from listings.models import Ad, Job
from listings.tests.test_jobs import JobTestCase, make_ad, make_user

BELGRADE = ZoneInfo("Europe/Belgrade")
# Wednesday 2026-12-09, noon in Belgrade: the week is Monday 7th - Sunday 13th.
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=BELGRADE)


def local(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=BELGRADE)


class CalendarViewTestCase(JobTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("listings:calendar")
        self.client.force_login(self.master)
        patcher = mock.patch("django.utils.timezone.now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def schedule_job(self, when, master=None, status=Job.Status.ASSIGNED, title="Munka"):
        master = master or self.master
        ad = make_ad(self.owner, Ad.Status.IN_PROGRESS, chosen_master=master, title=title)
        return Job.objects.create(ad=ad, master=master, status=status, scheduled_at=when)

    def get(self, **params):
        return self.client.get(self.url, params)


class CalendarAccessTests(CalendarViewTestCase):
    def test_the_url_is_naptar(self):
        self.assertEqual(self.url, "/naptar/")

    def test_a_master_opens_it(self):
        self.assertEqual(self.get().status_code, 200)

    def test_users_and_support_get_403_and_anonymous_is_sent_to_the_login(self):
        support = make_user("ugyfelszolgalat@example.com", Role.SUPPORT)
        for user in (self.owner, support):
            self.client.force_login(user)
            self.assertEqual(self.get().status_code, 403, user.role)
        self.client.logout()
        self.assertEqual(self.get().status_code, 302)

    def test_only_get_is_allowed(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_the_menu_has_a_calendar_item_for_masters_only(self):
        response = self.client.get(reverse("listings:my_jobs"))
        self.assertContains(response, f'<a href="{self.url}"><span>Naptár</span></a>', html=True)
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(reverse("listings:my_ads")), self.url)

    def test_the_menu_item_is_marked_on_the_calendar_page(self):
        self.assertContains(self.get(), f'<a href="{self.url}" aria-current="page"><span>Naptár</span></a>', html=True)


class WeekViewTests(CalendarViewTestCase):
    def test_default_is_this_week_starting_on_monday(self):
        response = self.get()
        self.assertEqual(response.context["view"], "het")
        days = response.context["days"]
        self.assertEqual([day.date for day in days], [date(2026, 12, 7) + timedelta(days=n) for n in range(7)])
        self.assertEqual([day.date for day in days if day.is_today], [date(2026, 12, 9)])
        self.assertContains(response, "hétfő")
        self.assertContains(response, "vasárnap")

    def test_shows_only_the_masters_own_jobs_of_the_week(self):
        other = make_user("masik@example.com", Role.MASTER)
        self.schedule_job(local(2026, 12, 8, 10), title="Saját a héten")
        self.schedule_job(local(2026, 12, 8, 11), master=other, title="Másik mester munkája")
        self.schedule_job(local(2026, 12, 14, 9), title="Jövő heti")
        self.schedule_job(local(2026, 12, 6, 9), title="Múlt heti")
        response = self.get()
        self.assertContains(response, "Saját a héten")
        self.assertNotContains(response, "Másik mester munkája")
        self.assertNotContains(response, "Jövő heti")
        self.assertNotContains(response, "Múlt heti")

    def test_the_time_is_shown_in_belgrade_time(self):
        self.schedule_job(datetime(2026, 12, 8, 9, 0, tzinfo=dt_timezone.utc), title="Reggeli")
        self.assertContains(self.get(), '<time datetime="2026-12-08T10:00:00+01:00">10:00</time>', html=True)

    def test_the_week_of_the_clock_change_puts_jobs_on_the_right_days(self):
        # Summer time starts on Sunday 2027-03-28 at 02:00 (that week is an hour shorter).
        self.schedule_job(local(2027, 3, 28, 10), title="Vasárnapi")
        self.schedule_job(local(2027, 3, 29, 8), title="Hétfői")
        week = self.get(datum="2027-03-24").context["days"]
        self.assertEqual([item.date for item in week][0], date(2027, 3, 22))
        self.assertEqual([[e.title for e in item.events] for item in week], [[], [], [], [], [], [], ["Vasárnapi"]])
        next_week = self.get(datum="2027-03-29").context["days"]
        self.assertEqual([e.title for e in next_week[0].events], ["Hétfői"])

    def test_a_week_across_new_year_shows_the_year_at_both_ends(self):
        response = self.get(datum="2026-12-30")
        self.assertContains(response, "2026. december 28. – 2027. január 3.")
        self.assertContains(self.get(), "2026. december 7. – december 13.")

    def test_an_event_links_to_its_ad_and_shows_its_status(self):
        job = self.schedule_job(local(2026, 12, 8, 10), title="Reggeli")
        response = self.get()
        self.assertContains(response, reverse("listings:ad_detail", args=[job.ad.pk]))
        self.assertContains(response, "Elvállalva")

    def test_the_week_can_be_picked_by_any_of_its_days(self):
        self.schedule_job(local(2026, 12, 14, 9), title="Jövő heti")
        for day in ("2026-12-14", "2026-12-20"):  # Monday and Sunday of the next week
            response = self.get(datum=day)
            self.assertEqual(response.context["days"][0].date, date(2026, 12, 14), day)
            self.assertContains(response, "Jövő heti")

    def test_each_day_header_links_to_the_day_view(self):
        self.assertContains(self.get(), f'href="{self.url}?nezet=nap&amp;datum=2026-12-08"')

    def test_navigation_steps_a_week(self):
        response = self.get(datum="2026-12-09")
        self.assertContains(response, f'href="{self.url}?nezet=het&amp;datum=2026-12-02"')
        self.assertContains(response, f'href="{self.url}?nezet=het&amp;datum=2026-12-16"')
        self.assertContains(response, f'href="{self.url}?nezet=het&amp;datum=2026-12-09"')  # today (the Ma button)

    def test_the_tabs_switch_between_week_and_day_keeping_the_date(self):
        response = self.get(datum="2026-12-15")
        self.assertContains(response, f'href="{self.url}?nezet=nap&amp;datum=2026-12-15"')
        response = self.get(nezet="nap", datum="2026-12-15")
        self.assertContains(response, f'href="{self.url}?nezet=het&amp;datum=2026-12-15"')

    def test_an_empty_week_says_so(self):
        self.assertContains(self.get(), "Nincs munka")


class DayViewTests(CalendarViewTestCase):
    def get_day(self, day="2026-12-08"):
        return self.get(nezet="nap", datum=day)

    def test_lists_the_hours_from_7_to_19_as_free_when_nothing_is_booked(self):
        response = self.get_day()
        self.assertEqual(response.context["view"], "nap")
        self.assertEqual([slot.hour for slot in response.context["slots"]], list(range(7, 20)))
        self.assertContains(response, "07:00")
        self.assertContains(response, "19:00")
        self.assertContains(response, ">Szabad<", count=13)
        self.assertNotContains(response, ">Foglalt<")

    def test_a_booked_hour_is_busy_and_the_rest_free(self):
        self.schedule_job(local(2026, 12, 8, 10), title="Reggeli")
        response = self.get_day()
        self.assertContains(response, ">Foglalt<", count=1)
        self.assertContains(response, ">Szabad<", count=12)
        self.assertContains(response, "Reggeli")
        self.assertEqual([slot.hour for slot in response.context["slots"] if slot.busy], [10])

    def test_a_done_job_is_shown_but_does_not_book_its_hour(self):
        self.schedule_job(local(2026, 12, 8, 10), status=Job.Status.DONE, title="Elkészült")
        response = self.get_day()
        self.assertContains(response, "Elkészült")
        self.assertNotContains(response, ">Foglalt<")
        self.assertContains(response, ">Szabad<", count=13)

    def test_only_the_asked_day_and_only_own_jobs_show(self):
        other = make_user("masik@example.com", Role.MASTER)
        self.schedule_job(local(2026, 12, 8, 10), title="Kedd")
        self.schedule_job(local(2026, 12, 9, 10), title="Szerda")
        self.schedule_job(local(2026, 12, 8, 11), master=other, title="Másé")
        response = self.get_day()
        self.assertContains(response, "Kedd")
        self.assertNotContains(response, "Szerda")
        self.assertNotContains(response, "Másé")

    def test_a_time_outside_the_hours_is_listed_below(self):
        self.schedule_job(local(2026, 12, 8, 21, 15), title="Késő este")
        response = self.get_day()
        self.assertContains(response, "Késő este")
        self.assertContains(response, "Sávon kívül")
        self.assertNotContains(self.get_day("2026-12-09"), "Sávon kívül")

    def test_navigation_steps_a_day(self):
        response = self.get_day("2026-12-08")
        self.assertContains(response, f'href="{self.url}?nezet=nap&amp;datum=2026-12-07"')
        self.assertContains(response, f'href="{self.url}?nezet=nap&amp;datum=2026-12-09"')


class BadParameterTests(CalendarViewTestCase):
    def test_garbage_falls_back_to_this_week(self):
        for params in ({"nezet": "bármi"}, {"datum": "bármi"}, {"datum": "2026-13-45"}, {"datum": "9999-12-31"},
                       {"datum": "0001-01-01"}, {"nezet": "nap", "datum": ""}, {"nezet": ["nap", "het"]}):
            response = self.get(**params)
            self.assertEqual(response.status_code, 200, params)
        response = self.get(nezet="bármi", datum="bármi")
        self.assertEqual(response.context["view"], "het")
        self.assertEqual(response.context["days"][0].date, date(2026, 12, 7))

    def test_at_the_edge_of_the_range_the_missing_neighbour_is_not_linked(self):
        response = self.get(nezet="nap", datum="2100-12-31")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["next_url"])
        self.assertIsNotNone(response.context["prev_url"])


class QueryCountTests(CalendarViewTestCase):
    def count_queries(self, **params):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.get(**params).status_code, 200)
        return len(queries)

    def test_the_number_of_queries_does_not_grow_with_the_number_of_jobs(self):
        self.schedule_job(local(2026, 12, 8, 8), title="Egy")
        week_one, day_one = self.count_queries(), self.count_queries(nezet="nap", datum="2026-12-08")
        for hour in range(9, 15):
            self.schedule_job(local(2026, 12, 8, hour), title=f"Munka {hour}")
        self.assertEqual(self.count_queries(), week_one)
        self.assertEqual(self.count_queries(nezet="nap", datum="2026-12-08"), day_one)
        self.assertLessEqual(week_one, 4)  # session, user, and the jobs (with their ads and categories) in one
