from dataclasses import dataclass

from django.db.models import Avg, Count

from listings.models import Rating


@dataclass(frozen=True)
class RatingSummary:
    average: float | None
    count: int


NO_RATING = RatingSummary(None, 0)


def summaries(master_ids):
    rows = (Rating.objects.filter(job__master_id__in=set(master_ids)).values("job__master_id")
            .annotate(average=Avg("stars"), count=Count("pk")))
    found = {row["job__master_id"]: RatingSummary(row["average"], row["count"]) for row in rows}
    return {pk: found.get(pk, NO_RATING) for pk in master_ids}


def summary(master):
    return summaries([master.pk])[master.pk]


def attach(objects, user_attr="user"):
    objects = list(objects)
    found = summaries([getattr(obj, f"{user_attr}_id") for obj in objects])
    for obj in objects:
        obj.rating = found[getattr(obj, f"{user_attr}_id")]
    return objects


def latest(master, limit=5):
    return Rating.objects.filter(job__master=master).select_related("job__ad__owner")[:limit]
