"""Scheduling of jobs: the hours a master can book, and the data behind the calendar page."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import chain

from django.urls import reverse
from django.utils import timezone

from listings.models import Job

# First and last start hour, both inclusive. One constant for the schedule form and the day view of the
# calendar, so a time the form accepts can always be shown there.
FIRST_HOUR = 7
LAST_HOUR = 19
HOURS = range(FIRST_HOUR, LAST_HOUR + 1)

VIEWS = ("het", "nap")  # week (default) and day
# Days the page accepts in ?datum=, so date arithmetic (next week, bounds) can never overflow.
MIN_DAY = date(2000, 1, 1)
MAX_DAY = date(2100, 12, 31)
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


@dataclass(frozen=True)
class CalendarEvent:
    """One thing on the calendar. The page only knows this shape, so a new kind of event (a site visit) is a new
    function in EVENT_SOURCES and no change in the view or the templates."""

    start: datetime  # aware
    title: str
    detail: str
    url: str
    badge_label: str
    badge_class: str
    blocks_slot: bool  # does it book its hour in the day view?


@dataclass
class Day:
    date: date
    events: list = field(default_factory=list)
    is_today: bool = False
    url: str = ""  # of the day view, set by the page


@dataclass
class Slot:
    hour: int
    events: list = field(default_factory=list)

    @property
    def label(self):
        return f"{self.hour:02d}:00"

    @property
    def busy(self):
        return any(event.blocks_slot for event in self.events)


def parse_view(value):
    return value if value in VIEWS else VIEWS[0]


def parse_day(value, today):
    """?datum=YYYY-MM-DD (strictly that shape); anything else, or a day out of range, is today."""
    if isinstance(value, str) and _ISO_DAY.fullmatch(value):
        try:
            day = date.fromisoformat(value)
        except ValueError:
            return today
        if MIN_DAY <= day <= MAX_DAY:
            return day
    return today


def week_start(day):
    return day - timedelta(days=day.weekday())  # Monday


def bounds(first_day, days):
    """[start, end) of `days` whole days from first_day, in the current time zone (Europe/Belgrade)."""
    return (timezone.make_aware(datetime.combine(first_day, time.min)),
            timezone.make_aware(datetime.combine(first_day + timedelta(days=days), time.min)))


def neighbours(view, day):
    """The day to jump to for "previous" and "next" (None past the edge of the accepted range)."""
    step = timedelta(days=7 if view == "het" else 1)
    before, after = day - step, day + step
    return (before if before >= MIN_DAY else None, after if after <= MAX_DAY else None)


def conflicting_jobs(job, start):
    """The master's other jobs that are still to be done and whose time falls in the same hour as `start` (any
    minute of that wall-clock hour). Only a warning for the schedule form: two jobs in one hour can be saved."""
    hour_start = timezone.localtime(start).replace(minute=0, second=0, microsecond=0)
    return list(
        Job.objects.filter(master_id=job.master_id, status__in=Job.ACTIVE_STATUSES,
                           scheduled_at__gte=hour_start, scheduled_at__lt=hour_start + timedelta(hours=1))
        .exclude(pk=job.pk).select_related("ad").order_by("scheduled_at", "pk")
    )


def job_events(user, start, end):
    jobs = (Job.objects.filter(master=user, scheduled_at__gte=start, scheduled_at__lt=end)
            .select_related("ad__category"))
    return [
        CalendarEvent(
            start=job.scheduled_at, title=job.ad.title, detail=f"{job.ad.category} · {job.ad.location_text}",
            url=reverse("listings:ad_detail", args=[job.ad_id]), badge_label=job.get_status_display(),
            badge_class=job.badge_class, blocks_slot=job.can_schedule,  # a finished job books no hour
        )
        for job in jobs
    ]


# Each source is a function (user, start, end) -> list of CalendarEvent; a later kind of event (site visits) is
# one more function here.
EVENT_SOURCES = (job_events,)


def events_between(user, start, end):
    return sorted(chain.from_iterable(source(user, start, end) for source in EVENT_SOURCES),
                  key=lambda event: event.start)


def build_week(events, first_day, today):
    days = [Day(date=first_day + timedelta(days=n), is_today=first_day + timedelta(days=n) == today)
            for n in range(7)]
    by_date = {day.date: day for day in days}
    for event in events:
        by_date[timezone.localtime(event.start).date()].events.append(event)
    return days


def build_day(events):
    """The hourly slots of the day, and the events that fall outside them (shown below, never lost).

    TODO(shortcut): an event books only the hour it starts in, whatever its real length is."""
    slots = {hour: Slot(hour) for hour in HOURS}
    outside = []
    for event in events:
        hour = timezone.localtime(event.start).hour
        (slots[hour].events if hour in slots else outside).append(event)
    return list(slots.values()), outside
