"""Törlési napló: minden törlés ezen keresztül kerüljön a naplóba."""

from datetime import datetime

from django.db import router, transaction
from django.db.models.deletion import Collector
from django.utils.timezone import localtime

from listings.models import DeletionLog

OWN_DELETION = "Saját törlés"
ADMIN_DELETION = "Törlés az admin felületen"
LOGGED_APPS = {"accounts", "listings", "tickets"}
SECRET_FIELDS = {"password"}
# Azok a mezők, amelyeknek a modellben nincs magyar nevük.
FIELD_LABELS = {
    "ad": "hirdetés", "master": "mester", "owner": "hirdető", "chosen_master": "kiválasztott mester",
    "created_at": "létrehozva", "latitude": "szélesség", "longitude": "hosszúság",
}


def _display(obj, field):
    """A mező értéke úgy, ahogy a felületen látnánk."""
    value = getattr(obj, field.name)
    if value is None or value == "":
        return "–"  # also for a choices field: get_FOO_display() of an empty value would print "None"
    if field.choices:
        return getattr(obj, f"get_{field.name}_display")()
    if isinstance(value, bool):
        return "igen" if value else "nem"
    if isinstance(value, datetime):
        return localtime(value).strftime("%Y.%m.%d. %H:%M")
    return value


def _snapshot(obj):
    """A törölt rekord olvasható másolata (jelszó nélkül)."""
    lines = [str(obj)]
    for field in obj._meta.concrete_fields:
        if not field.primary_key and field.name not in SECRET_FIELDS:
            lines.append(f"{FIELD_LABELS.get(field.name, field.verbose_name)}: {_display(obj, field)}")
    return "\n".join(lines)


def _log(user, reason, object_type, object_id, object_repr):
    return DeletionLog.objects.create(
        deleted_by=user, deleted_by_label=f"{user.name} ({user.email})", reason=reason,
        object_type=object_type, object_id=object_id, object_repr=object_repr,
    )


def record_deletion(user, obj, reason):
    """Bejegyzés a naplóba. A törlés ELŐTT hívd (utána nincs azonosító), vele egy tranzakcióban."""
    return _log(user, reason, str(obj._meta.verbose_name), obj.pk, _snapshot(obj))


@transaction.atomic
def delete_with_log(user, obj, reason):
    """Naplóz és töröl (a vele együtt törlődő rekordokat is): vagy minden megtörténik, vagy semmi."""
    for item in _with_related([obj]):
        record_deletion(user, item, reason)
    obj.delete()


@transaction.atomic
def delete_avatar_with_log(user, owner, reason):
    """A profilkép nem külön rekord, hanem a fiók mezője: a fiók marad, csak a kép tűnik el. A naplóba a kép kerül
    (típus: profilkép, azonosító: a fiók azonosítója) és a jelentései, amelyek vele együtt törlődnek."""
    field = owner._meta.get_field("avatar")
    _log(user, reason, str(field.verbose_name), owner.pk,
         f"{owner.name} ({owner.email})\n{field.verbose_name}: {owner.avatar.name}")
    reports = list(owner.avatar_reports.all())
    if reports:
        for item in _with_related(reports):
            record_deletion(user, item, reason)
        owner.avatar_reports.all().delete()
    name, storage = owner.avatar.name, owner.avatar.storage
    owner.avatar = ""
    owner.save(update_fields=["avatar"])
    # Like the other pictures: the deleted file is not served at its old URL either, once the change is saved.
    transaction.on_commit(lambda: storage.delete(name))


def _with_related(objs):
    """A törlendő rekordok és minden, ami velük együtt (kaszkádban) törlődik."""
    collector = Collector(using=router.db_for_write(type(objs[0])))
    collector.collect(objs)
    found = [obj for instances in collector.data.values() for obj in instances]
    found += [obj for queryset in collector.fast_deletes for obj in queryset]
    # Csak a saját rekordjaink, mindegyik egyszer (két úton is elérhető, pl. a hirdetés és a kép jelentése);
    # az automatikus kapcsolótáblák nem tartalom.
    unique = {(type(o), o.pk): o for o in found if o._meta.app_label in LOGGED_APPS and not o._meta.auto_created}
    return list(unique.values())


class LoggedDeleteAdminMixin:
    """Admin-törlés naplózással (egyesével és a „Kijelöltek törlése” művelettel is)."""

    @transaction.atomic
    def delete_model(self, request, obj):
        for item in _with_related([obj]):
            record_deletion(request.user, item, ADMIN_DELETION)
        super().delete_model(request, obj)

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        objs = list(queryset)
        if objs:
            for item in _with_related(objs):
                record_deletion(request.user, item, ADMIN_DELETION)
        super().delete_queryset(request, queryset)