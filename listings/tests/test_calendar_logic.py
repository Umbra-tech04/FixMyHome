"""The calendar's data: ranges (Monday start, week and day bounds in Belgrade time), the events of one master and the
free / busy hours of a day."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from accounts.models import Role
from listings import schedule
from listings.models import Ad, Job
from listings.tests.test_jobs import JobTestCase, make_ad, make_user

BELGRADE = ZoneInfo("Europe/Belgrade")
UTC = dt_timezone.utc
TODAY = date(2026, 12, 9)  # a Wednesday


def local(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=BELGRADE)


class ParamTests(SimpleTestCase):
    def test_view_is_week_unless_day_is_asked_for(self):
        self.assertEqual(schedule.parse_view("nap"), "nap")
        self.assertEqual(schedule.parse_view("het"), "het")
        for value in (None, "", "ho", "NAP", "nap "):
            self.assertEqual(schedule.parse_view(value), "het", value)

    def test_day_is_read_strictly_and_falls_back_to_today(self):
        self.assertEqual(schedule.parse_day("2026-12-08", TODAY), date(2026, 12, 8))
        bad = ("", None, "bármi", "2026-13-01", "2026-02-30", "20261208", "2026-12-8", "2026-12-08x", "2026-12-08\n",
               "０２６-12-08", "0001-01-01", "1999-12-31", "2101-01-01", "9999-12-31")
        for value in bad:
            self.assertEqual(schedule.parse_day(value, TODAY), TODAY, repr(value))

    def test_the_edges_of_the_allowed_range_are_accepted(self):
        self.assertEqual(schedule.parse_day("2000-01-01", TODAY), date(2000, 1, 1))
        self.assertEqual(schedule.parse_day("2100-12-31", TODAY), date(2100, 12, 31))


class RangeTests(SimpleTestCase):
    def test_a_week_starts_on_monday(self):
        monday = date(2026, 12, 7)
        for offset in range(7):  # Monday .. Sunday of the same week
            self.assertEqual(schedule.week_start(monday + timedelta(days=offset)), monday, offset)
        self.assertEqual(schedule.week_start(date(2026, 12, 14)), date(2026, 12, 14))  # next Monday

    def test_week_bounds_are_local_midnights_in_utc(self):
        start, end = schedule.bounds(date(2026, 12, 7), 7)
        self.assertEqual(start, datetime(2026, 12, 6, 23, 0, tzinfo=UTC))  # Monday 00:00 Belgrade, UTC+1
        self.assertEqual(end, datetime(2026, 12, 13, 23, 0, tzinfo=UTC))

    def test_day_bounds(self):
        start, end = schedule.bounds(date(2026, 12, 8), 1)
        self.assertEqual((start, end), (local(2026, 12, 8), local(2026, 12, 9)))

    def test_bounds_follow_the_clock_change(self):
        # Summer time starts on Sunday 2027-03-28 at 02:00: that week is an hour shorter in UTC.
        start, end = schedule.bounds(date(2027, 3, 22), 7)
        self.assertEqual(start, datetime(2027, 3, 21, 23, 0, tzinfo=UTC))  # UTC+1
        self.assertEqual(end, datetime(2027, 3, 28, 22, 0, tzinfo=UTC))  # UTC+2

    def test_navigation_steps(self):
        self.assertEqual(schedule.neighbours("het", date(2026, 12, 9)), (date(2026, 12, 2), date(2026, 12, 16)))
        self.assertEqual(schedule.neighbours("nap", date(2026, 12, 9)), (date(2026, 12, 8), date(2026, 12, 10)))

    def test_navigation_stops_at_the_edge_of_the_allowed_range(self):
        self.assertEqual(schedule.neighbours("nap", date(2000, 1, 1))[0], None)
        self.assertEqual(schedule.neighbours("het", date(2100, 12, 30))[1], None)


class CalendarTestCase(JobTestCase):
    def schedule_job(self, when, master=None, status=Job.Status.ASSIGNED, title="Munka"):
        master = master or self.master
        ad = make_ad(self.owner, Ad.Status.IN_PROGRESS, chosen_master=master, title=title)
        return Job.objects.create(ad=ad, master=master, status=status, scheduled_at=when)

    def titles(self, first_day, days, user=None):
        start, end = schedule.bounds(first_day, days)
        return [event.title for event in schedule.events_between(user or self.master, start, end)]


class EventTests(CalendarTestCase):
    def test_only_the_masters_own_scheduled_jobs_in_range_are_events(self):
        other = make_user("masik@example.com", Role.MASTER)
        self.schedule_job(local(2026, 12, 8, 10), title="Enyém")
        self.schedule_job(local(2026, 12, 8, 10), master=other, title="Másé")
        self.schedule_job(None, title="Nincs időpont")
        self.assertEqual(self.titles(date(2026, 12, 7), 7), ["Enyém"])
        self.assertEqual(self.titles(date(2026, 12, 7), 7, user=other), ["Másé"])

    def test_week_edges_in_belgrade_time(self):
        self.schedule_job(local(2026, 12, 6, 23, 59), title="Előző vasárnap")
        self.schedule_job(local(2026, 12, 7, 0, 0), title="Hétfő éjfél")  # first instant of the week
        self.schedule_job(local(2026, 12, 13, 23, 30), title="Vasárnap este")
        self.schedule_job(local(2026, 12, 14, 0, 0), title="Következő hétfő éjfél")  # first instant of the next
        self.assertEqual(self.titles(date(2026, 12, 7), 7), ["Hétfő éjfél", "Vasárnap este"])
        self.assertEqual(self.titles(date(2026, 12, 14), 7), ["Következő hétfő éjfél"])

    def test_a_late_sunday_in_utc_is_already_monday_in_belgrade(self):
        # 2026-12-13 23:30 UTC is Monday 00:30 in Belgrade, so it belongs to the next week.
        self.schedule_job(datetime(2026, 12, 13, 23, 30, tzinfo=UTC), title="Hétfő hajnal")
        self.assertEqual(self.titles(date(2026, 12, 7), 7), [])
        self.assertEqual(self.titles(date(2026, 12, 14), 7), ["Hétfő hajnal"])

    def test_events_are_in_time_order_and_describe_the_job(self):
        late = self.schedule_job(local(2026, 12, 8, 15), title="Délután")
        self.schedule_job(local(2026, 12, 8, 9), title="Reggel", status=Job.Status.IN_PROGRESS)
        start, end = schedule.bounds(date(2026, 12, 8), 1)
        events = schedule.events_between(self.master, start, end)
        self.assertEqual([event.title for event in events], ["Reggel", "Délután"])
        event = events[1]
        self.assertEqual(event.start, local(2026, 12, 8, 15))
        self.assertEqual(event.url, f"/hirdetes/{late.ad.pk}/")
        self.assertEqual((event.badge_label, event.badge_class), ("Elvállalva", "badge-accepted"))
        self.assertIn("Vízszerelő", event.detail)
        self.assertIn("Szabadka", event.detail)

    def test_active_jobs_block_their_hour_but_a_done_job_does_not(self):
        self.schedule_job(local(2026, 12, 8, 9), status=Job.Status.ASSIGNED, title="a")
        self.schedule_job(local(2026, 12, 8, 10), status=Job.Status.IN_PROGRESS, title="b")
        self.schedule_job(local(2026, 12, 8, 11), status=Job.Status.DONE, title="c")
        start, end = schedule.bounds(date(2026, 12, 8), 1)
        blocks = {event.title: event.blocks_slot for event in schedule.events_between(self.master, start, end)}
        self.assertEqual(blocks, {"a": True, "b": True, "c": False})


class WeekAndDayTests(CalendarTestCase):
    def events(self, first_day, days):
        start, end = schedule.bounds(first_day, days)
        return schedule.events_between(self.master, start, end)

    def test_week_has_seven_days_from_monday_with_events_on_their_local_day(self):
        self.schedule_job(local(2026, 12, 7, 8), title="Hétfő")
        self.schedule_job(local(2026, 12, 9, 8), title="Szerda 1")
        self.schedule_job(local(2026, 12, 9, 14), title="Szerda 2")
        self.schedule_job(local(2026, 12, 13, 23, 30), title="Vasárnap")
        days = schedule.build_week(self.events(date(2026, 12, 7), 7), date(2026, 12, 7), today=date(2026, 12, 9))
        self.assertEqual([day.date for day in days], [date(2026, 12, 7) + timedelta(days=n) for n in range(7)])
        self.assertEqual(days[0].date.weekday(), 0)
        self.assertEqual([[e.title for e in day.events] for day in days],
                         [["Hétfő"], [], ["Szerda 1", "Szerda 2"], [], [], [], ["Vasárnap"]])
        self.assertEqual([day.is_today for day in days], [False, False, True, False, False, False, False])

    def test_day_has_an_hourly_slot_from_7_to_19(self):
        slots, outside = schedule.build_day([])
        self.assertEqual([slot.hour for slot in slots], list(range(7, 20)))
        self.assertEqual(slots[0].label, "07:00")
        self.assertTrue(all(not slot.busy and not slot.events for slot in slots))
        self.assertEqual(outside, [])

    def test_a_job_books_its_start_hour_only(self):
        self.schedule_job(local(2026, 12, 8, 10, 30), title="Egy munka")
        slots, outside = schedule.build_day(self.events(date(2026, 12, 8), 1))
        self.assertEqual([slot.hour for slot in slots if slot.busy], [10])
        self.assertEqual([e.title for e in slots[3].events], ["Egy munka"])
        self.assertEqual(outside, [])

    def test_free_hours_are_those_without_an_active_job(self):
        self.schedule_job(local(2026, 12, 8, 7), title="Első óra")
        self.schedule_job(local(2026, 12, 8, 19), title="Utolsó óra")
        self.schedule_job(local(2026, 12, 8, 12), status=Job.Status.DONE, title="Kész")
        slots, _ = schedule.build_day(self.events(date(2026, 12, 8), 1))
        self.assertEqual([slot.hour for slot in slots if slot.busy], [7, 19])
        free = [slot.hour for slot in slots if not slot.busy]
        self.assertEqual(free, [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18])
        self.assertEqual([e.title for e in slots[5].events], ["Kész"])  # shown at 12:00, but 12:00 stays free

    def test_two_jobs_in_the_same_hour_are_both_listed(self):
        self.schedule_job(local(2026, 12, 8, 10, 0), title="Egy")
        self.schedule_job(local(2026, 12, 8, 10, 45), title="Kettő")
        slots, _ = schedule.build_day(self.events(date(2026, 12, 8), 1))
        self.assertEqual([e.title for e in slots[3].events], ["Egy", "Kettő"])

    def test_times_outside_the_slots_are_listed_separately_not_lost(self):
        self.schedule_job(local(2026, 12, 8, 6, 30), title="Hajnal")  # set by an admin, the form would refuse it
        self.schedule_job(local(2026, 12, 8, 20, 0), title="Este")
        slots, outside = schedule.build_day(self.events(date(2026, 12, 8), 1))
        self.assertTrue(all(not slot.events for slot in slots))
        self.assertEqual([e.title for e in outside], ["Hajnal", "Este"])

    def test_a_new_kind_of_event_can_be_added_as_a_source(self):
        """The calendar only knows CalendarEvent and the list of sources: a later kind of event (a site visit)
        needs a source function and nothing else."""
        extra = schedule.CalendarEvent(start=local(2026, 12, 8, 9), title="Helyszíni megtekintés", detail="", url="/x/",
                                       badge_label="Egyeztetve", badge_class="badge-open", blocks_slot=True)
        self.schedule_job(local(2026, 12, 8, 10), title="Munka")
        start, end = schedule.bounds(date(2026, 12, 8), 1)
        original = schedule.EVENT_SOURCES
        schedule.EVENT_SOURCES = (*original, lambda user, s, e: [extra])
        try:
            events = schedule.events_between(self.master, start, end)
        finally:
            schedule.EVENT_SOURCES = original
        self.assertEqual([event.title for event in events], ["Helyszíni megtekintés", "Munka"])
        slots, _ = schedule.build_day(events)
        self.assertEqual([slot.hour for slot in slots if slot.busy], [9, 10])
