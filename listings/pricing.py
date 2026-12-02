"""How a service's price is written: "3 000 din/óra", "3 000 din/óra-tól", or "Ár egyeztetés alapján".

One function, used by the model property (the map's JSON), the template filter (fmh.service_price) and so every
page, so the text can never differ between the list, the card and the popup. The result is plain text without
markup (the unit labels come from the code, the amount is an integer); the map script still escapes it.
"""

from django.db import models
from django.utils.translation import gettext, gettext_lazy as _

NBSP = " "  # between the digit groups and before "din", so the price never breaks across two lines
MAX_PRICE = 10_000_000  # dinars: far above any real job, so a typo (an extra zero or five) is refused
NO_PRICE_TEXT = _("Ár egyeztetés alapján")


# Module level, so Meta.constraints can see it; use it as ServiceListing.PriceUnit.
class PriceUnit(models.TextChoices):
    HOUR = "hour", _("óra")
    JOB = "job", _("alkalom")
    SQM = "sqm", _("m²")
    PIECE = "piece", _("darab")


def format_price(amount, unit, price_from=False):
    """The price text; with no amount, or an amount without a known unit, there is no price to show."""
    if amount is None or unit not in PriceUnit.values:
        return NO_PRICE_TEXT
    text = f"{amount:,}".replace(",", NBSP) + f"{NBSP}din/{PriceUnit(unit).label}"
    # Translators: a starting price; Serbian puts the word in front ("od 3 000 din/sat").
    return gettext("%(price)s-tól") % {"price": text} if price_from else text
