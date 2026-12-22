"""Scheduling of jobs: the hours a master can book, and the data behind the calendar page."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import chain

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext

from listings.models import Ad, Application, Job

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


def _hour_of(start):
    """[start, end) of the wall-clock hour `start` falls in."""
    hour_start = timezone.localtime(start).replace(minute=0, second=0, microsecond=0)
    return hour_start, hour_start + timedelta(hours=1)


def conflicting_jobs(job, start):
    """The master's other jobs that are still to be done and whose time falls in the same hour as `start` (any
    minute of that wall-clock hour). Only a warning for the schedule form: two jobs in one hour can be saved."""
    hour_start, hour_end = _hour_of(start)
    return list(
        Job.objects.filter(master_id=job.master_id, status__in=Job.ACTIVE_STATUSES,
                           scheduled_at__gte=hour_start, scheduled_at__lt=hour_end)
        .exclude(pk=job.pk).select_related("ad").order_by("scheduled_at", "pk")
    )


def conflicting_inspections(job, start):
    """The job's master's accepted on-site looks (US-8) in the same hour as `start`: only while their ad is open, as
    on the calendar (inspection_events), where these are the ones that book their hour."""
    hour_start, hour_end = _hour_of(start)
    return list(
        Application.objects.filter(master_id=job.master_id, inspection_status=Application.Inspection.ACCEPTED,
                                   ad__status=Ad.Status.OPEN,
                                   inspection_at__gte=hour_start, inspection_at__lt=hour_end)
        .select_related("ad").order_by("inspection_at", "pk")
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


def inspection_events(user, start, end):
    """The master's accepted on-site looks (US-8). Not for a withdrawn ad, nor once another master was chosen;
    the look books its hour only while the ad is still open."""
    applications = (
        Application.objects.filter(master=user, inspection_status=Application.Inspection.ACCEPTED,
                                   inspection_at__gte=start, inspection_at__lt=end)
        .exclude(ad__status=Ad.Status.WITHDRAWN)
        .exclude(Q(ad__chosen_master__isnull=False) & ~Q(ad__chosen_master=user))
        .select_related("ad__category")
    )
    return [
        CalendarEvent(
            start=application.inspection_at, title=application.ad.title,
            detail=f"{gettext('Helyszíni megtekintés')} · {application.ad.location_text}",
            url=reverse("listings:ad_detail", args=[application.ad_id]),
            badge_label=gettext("Megtekintés"), badge_class="badge-pending",
            blocks_slot=application.ad.accepts_applications,
        )
        for application in applications
    ]


# Each source is a function (user, start, end) -> list of CalendarEvent.
EVENT_SOURCES = (job_events, inspection_events)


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
