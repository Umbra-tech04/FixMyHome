"""The exact price of a service (amount in dinars, unit, optional "from" mark) instead of the price category."""

from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Role
from listings.forms import ServiceListingForm
from listings.geo import CITIES
from listings.models import Category, ServiceListing
from listings.pricing import MAX_PRICE, NO_PRICE_TEXT, format_price
from listings.tests.test_sprint1 import make_master, make_user

NBSP = " "


def make_service(master, title="Csapcsere", **fields):
    values = dict(
        master=master, title=title, description="Csaptelep cseréje.", category=Category.objects.get(name="Vízszerelő"),
        service_area="Szabadka",
    )
    return ServiceListing.objects.create(**{**values, **fields})


class FormatPriceTests(SimpleTestCase):
    def test_amount_unit_and_thousands_grouping(self):
        self.assertEqual(format_price(3000, "hour"), f"3{NBSP}000{NBSP}din/óra")
        self.assertEqual(format_price(500, "job"), f"500{NBSP}din/alkalom")
        self.assertEqual(format_price(1250000, "sqm"), f"1{NBSP}250{NBSP}000{NBSP}din/m²")
        self.assertEqual(format_price(1, "piece"), f"1{NBSP}din/darab")

    def test_the_from_mark_adds_tol(self):
        self.assertEqual(format_price(3000, "hour", True), f"3{NBSP}000{NBSP}din/óra-tól")
        self.assertEqual(format_price(3000, "hour", False), f"3{NBSP}000{NBSP}din/óra")

    def test_no_price_says_by_agreement(self):
        self.assertEqual(NO_PRICE_TEXT, "Ár egyeztetés alapján")
        self.assertEqual(format_price(None, None), NO_PRICE_TEXT)
        self.assertEqual(format_price(None, None, True), NO_PRICE_TEXT)  # a "from" mark alone is no price

    def test_a_price_with_an_unknown_unit_is_not_shown_as_a_price(self):
        self.assertEqual(format_price(3000, "furlong"), NO_PRICE_TEXT)
        self.assertEqual(format_price(3000, None), NO_PRICE_TEXT)

    def test_the_text_never_contains_markup(self):
        for unit in ("hour", "job", "sqm", "piece"):
            self.assertNotRegex(format_price(1234, unit, True), r"[<>&\"']")


class ServicePriceFilterTests(SimpleTestCase):
    def render(self, service):
        return Template("{% load fmh %}{{ service|service_price }}").render(Context({"service": service}))

    def test_every_variant(self):
        cases = [
            (SimpleNamespace(price_amount=3000, price_unit="hour", price_from=False), f"3{NBSP}000{NBSP}din/óra"),
            (SimpleNamespace(price_amount=3000, price_unit="hour", price_from=True), f"3{NBSP}000{NBSP}din/óra-tól"),
            (SimpleNamespace(price_amount=450, price_unit="sqm", price_from=False), f"450{NBSP}din/m²"),
            (SimpleNamespace(price_amount=1500, price_unit="piece", price_from=True), f"1{NBSP}500{NBSP}din/darab-tól"),
            (SimpleNamespace(price_amount=2500, price_unit="job", price_from=False), f"2{NBSP}500{NBSP}din/alkalom"),
            (SimpleNamespace(price_amount=None, price_unit=None, price_from=False), "Ár egyeztetés alapján"),
        ]
        for service, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(self.render(service), expected)

    def test_no_service_at_all_is_also_just_the_no_price_text(self):
        self.assertEqual(self.render(None), "Ár egyeztetés alapján")
        self.assertEqual(self.render(""), "Ár egyeztetés alapján")
        self.assertEqual(self.render(SimpleNamespace()), "Ár egyeztetés alapján")  # no price attributes at all

    def test_a_service_object_works_and_the_model_property_gives_the_same_text(self):
        service = ServiceListing(price_amount=3000, price_unit="hour", price_from=True)
        self.assertEqual(self.render(service), service.price_text)
        self.assertEqual(ServiceListing().price_text, "Ár egyeztetés alapján")


class ServicePriceRuleTests(TestCase):
    def setUp(self):
        self.master = make_user("mester@example.com", Role.MASTER)
        self.service = make_service(self.master, price_amount=3000, price_unit="hour")

    def update(self, **fields):
        with transaction.atomic():
            ServiceListing.objects.filter(pk=self.service.pk).update(**fields)

    def test_the_amount_must_be_positive_and_within_the_limit(self):
        for amount in (0, MAX_PRICE + 1):
            with self.subTest(amount=amount), self.assertRaises(IntegrityError):
                self.update(price_amount=amount)
        for amount in (1, MAX_PRICE):
            with self.subTest(amount=amount):
                self.update(price_amount=amount)

    def test_the_unit_must_be_one_of_the_listed_ones(self):
        for unit in ("furlong", ""):
            with self.subTest(unit=unit), self.assertRaises(IntegrityError):
                self.update(price_unit=unit)

    def test_amount_and_unit_come_together(self):
        with self.assertRaises(IntegrityError):
            self.update(price_unit=None)  # an amount without a unit
        with self.assertRaises(IntegrityError):
            self.update(price_amount=None)  # a unit without an amount
        self.update(price_amount=None, price_unit=None)  # neither: a service without a price (the old rows)

    def test_the_old_category_column_may_be_empty_but_not_unknown(self):
        self.update(price_category=None)
        for value in ("free", ""):
            with self.subTest(value=value), self.assertRaises(IntegrityError):
                self.update(price_category=value)
        self.update(price_category="high")

    def test_friendly_messages_for_the_admin_and_forms(self):
        self.service.price_amount, self.service.price_unit = 0, "furlong"
        with self.assertRaises(ValidationError) as ctx:
            self.service.validate_constraints()
        messages = ctx.exception.messages
        self.assertIn("Az árnak 1 és 10 000 000 din között kell lennie.", messages)
        self.assertIn("Érvénytelen egység.", messages)

    def test_a_row_without_a_price_passes_validation(self):
        legacy = ServiceListing(master=self.master, title="Régi", price_category="low", price_amount=None,
                                price_unit=None)
        legacy.validate_constraints()


class ServiceFormTests(TestCase):
    def setUp(self):
        self.master = make_user("mester@example.com", Role.MASTER)

    def data(self, **fields):
        return {
            "title": "Csapcsere", "category": Category.objects.get(name="Vízszerelő").pk,
            "description": "Csaptelep cseréje.", "service_area": "Szabadka",
            "price_amount": "3000", "price_unit": "hour", **fields,
        }

    def form(self, instance=None, **fields):
        return ServiceListingForm(self.data(**fields), instance=instance or ServiceListing(master=self.master))

    def test_a_valid_price_is_saved_as_an_integer_with_its_unit(self):
        form = self.form()
        self.assertTrue(form.is_valid(), form.errors)
        service = form.save()
        self.assertEqual((service.price_amount, service.price_unit, service.price_from), (3000, "hour", False))

    def test_the_amount_can_be_typed_with_thousands_grouping(self):
        for text in ("3000", "3 000", f"3{NBSP}000", "3 000", " 3 000 ", "3  000", "003000"):
            with self.subTest(text=text):
                form = self.form(price_amount=text)
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data["price_amount"], 3000)

    def test_the_limits_are_accepted(self):
        for text, value in (("1", 1), (str(MAX_PRICE), MAX_PRICE), ("10 000 000", MAX_PRICE)):
            form = self.form(price_amount=text)
            self.assertTrue(form.is_valid(), (text, form.errors))
            self.assertEqual(form.cleaned_data["price_amount"], value)

    def test_every_unit_is_accepted(self):
        for unit in ("hour", "job", "sqm", "piece"):
            self.assertTrue(self.form(price_unit=unit).is_valid(), unit)

    def test_the_from_mark_is_saved(self):
        form = self.form(price_from="on")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().price_from)

    def test_bad_amounts_are_refused_with_a_message_on_the_field(self):
        for text in ("0", "-5", "-3 000", "abc", "3.5", "3,5", "3 000 din", "1e3", "+5", "", "   ", "٣٠٠٠", "０１２",
                     str(MAX_PRICE + 1), "9" * 40, "9" * 5000):
            with self.subTest(text=text[:20]):
                form = self.form(price_amount=text)
                self.assertFalse(form.is_valid())
                self.assertIn("price_amount", form.errors)

    def test_the_messages_are_hungarian(self):
        self.assertEqual(self.form(price_amount="0").errors["price_amount"],
                         ["Az árnak 1 és 10 000 000 din között kell lennie."])
        self.assertEqual(self.form(price_amount="").errors["price_amount"], ["Add meg az árat."])
        self.assertEqual(self.form(price_amount="abc").errors["price_amount"],
                         ["Az árat egész számban add meg, pl. 3000 vagy 3 000."])

    def test_the_unit_is_required_and_must_be_a_listed_one(self):
        for unit in ("", "furlong"):
            form = self.form(price_unit=unit)
            self.assertFalse(form.is_valid(), unit)
            self.assertIn("price_unit", form.errors)
        data = self.data()
        del data["price_unit"]
        self.assertIn("price_unit", ServiceListingForm(data, instance=ServiceListing(master=self.master)).errors)

    def test_the_old_category_is_not_a_form_field(self):
        self.assertNotIn("price_category", ServiceListingForm().fields)
        self.assertNotIn("price_category", ServiceListingForm().as_p())

    def test_editing_an_old_service_asks_for_the_price_and_keeps_the_old_category(self):
        old = make_service(self.master, price_category="medium")
        self.assertIn("price_amount", self.form(instance=old, price_amount="").errors)
        data = self.data()
        del data["price_amount"], data["price_unit"]
        self.assertEqual(set(ServiceListingForm(data, instance=old).errors), {"price_amount", "price_unit"})
        form = self.form(instance=old)
        self.assertTrue(form.is_valid(), form.errors)
        old = form.save()
        self.assertEqual((old.price_amount, old.price_category), (3000, "medium"))  # the old column is left alone

    def test_the_form_shows_the_stored_amount_back(self):
        service = make_service(self.master, price_amount=4500, price_unit="job", price_from=True)
        form = ServiceListingForm(instance=service)
        self.assertEqual(form["price_amount"].value(), 4500)
        self.assertEqual(form["price_unit"].value(), "job")
        self.assertTrue(form["price_from"].value())


class ServiceViewsTests(TestCase):
    def setUp(self):
        self.master = make_master("mester@example.com", profession="Vízszerelő", city="Szabadka")
        self.client.force_login(self.master)

    def post(self, url, **fields):
        data = {
            "title": "Csapcsere", "category": Category.objects.get(name="Vízszerelő").pk,
            "description": "Csaptelep cseréje.", "service_area": "Szabadka",
            "price_amount": "3 000", "price_unit": "hour", **fields,
        }
        return self.client.post(url, data)

    def test_creating_a_service_with_an_exact_price(self):
        response = self.post(reverse("listings:service_create"), price_from="on")
        self.assertRedirects(response, reverse("listings:service_list"))
        service = ServiceListing.objects.get(master=self.master)
        self.assertEqual((service.price_amount, service.price_unit, service.price_from), (3000, "hour", True))
        self.assertIsNone(service.price_category)

    def test_a_service_without_a_price_is_not_created(self):
        response = self.post(reverse("listings:service_create"), price_amount="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Add meg az árat.")
        self.assertFalse(ServiceListing.objects.exists())

    def test_the_form_page_has_the_price_fields_and_no_category_dropdown(self):
        response = self.client.get(reverse("listings:service_create"))
        for name in ("price_amount", "price_unit", "price_from"):
            self.assertContains(response, f'name="{name}"')
        self.assertNotContains(response, 'name="price_category"')

    def test_the_list_shows_the_price_text(self):
        make_service(self.master, "Csapcsere", price_amount=3000, price_unit="hour", price_from=True)
        make_service(self.master, "Szifon", price_amount=500, price_unit="piece")
        response = self.client.get(reverse("listings:service_list"))
        self.assertContains(response, f"3{NBSP}000{NBSP}din/óra-tól")
        self.assertContains(response, f"500{NBSP}din/darab")
        self.assertNotContains(response, "Közepes")

    def test_an_old_row_survives_and_says_price_by_agreement(self):
        old = make_service(self.master, "Régi szolgáltatás", price_category="high")
        response = self.client.get(reverse("listings:service_list"))
        self.assertContains(response, "Régi szolgáltatás")
        self.assertContains(response, "Ár egyeztetés alapján")
        self.assertNotContains(response, "Drága")
        edit = self.client.get(reverse("listings:service_edit", args=[old.pk]))
        self.assertContains(edit, "még nincs pontos ár")

    def test_saving_an_old_row_without_a_price_is_refused_and_with_one_it_gets_the_price(self):
        old = make_service(self.master, price_category="high")
        url = reverse("listings:service_edit", args=[old.pk])
        self.assertContains(self.post(url, price_amount="", price_unit=""), "Add meg az árat.")
        old.refresh_from_db()
        self.assertIsNone(old.price_amount)
        self.assertRedirects(self.post(url, price_amount="2 500", price_unit="job"), reverse("listings:service_list"))
        old.refresh_from_db()
        self.assertEqual((old.price_amount, old.price_unit, old.price_category), (2500, "job", "high"))

    def test_another_masters_service_cannot_be_priced(self):
        other = make_master("masik@example.com")
        theirs = make_service(other, price_amount=1000, price_unit="hour")
        self.assertEqual(self.post(reverse("listings:service_edit", args=[theirs.pk])).status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.price_amount, 1000)


class NearbyMastersPriceTests(TestCase):
    """The price text on the customer's card and in the map's JSON."""

    def setUp(self):
        self.master = make_master("mester@example.com", profession="Vízszerelő", city="Szabadka")
        self.customer = make_user("anna@example.com")
        self.client.force_login(self.customer)
        lat, lng = CITIES["Szabadka"]
        session = self.client.session
        session["location"] = {"lat": lat, "lng": lng, "text": "Szabadka"}
        session.save()

    def services_json(self):
        lat, lng = CITIES["Szabadka"]
        masters = self.client.get(reverse("listings:api_masters"), {"lat": lat, "lng": lng, "r": 5}).json()["masters"]
        return {service["title"]: service["price"] for master in masters for service in master["services"]}

    def test_the_card_shows_the_price_text_in_every_variant(self):
        make_service(self.master, "Óradíj", price_amount=3000, price_unit="hour", price_from=True)
        make_service(self.master, "Négyzetméter", price_amount=450, price_unit="sqm")
        make_service(self.master, "Régi", price_category="low")
        response = self.client.get(reverse("listings:nearby_masters"))
        self.assertContains(response, f"3{NBSP}000{NBSP}din/óra-tól")
        self.assertContains(response, f"450{NBSP}din/m²")
        self.assertContains(response, "Ár egyeztetés alapján")
        self.assertNotContains(response, "Olcsó")

    def test_the_api_carries_the_same_text(self):
        make_service(self.master, "Óradíj", price_amount=3000, price_unit="hour", price_from=True)
        make_service(self.master, "Alkalom", price_amount=2500, price_unit="job")
        make_service(self.master, "Régi", price_category="low")
        self.assertEqual(self.services_json(), {
            "Óradíj": f"3{NBSP}000{NBSP}din/óra-tól", "Alkalom": f"2{NBSP}500{NBSP}din/alkalom",
            "Régi": "Ár egyeztetés alapján",
        })

    def test_a_master_without_a_service_says_price_by_agreement_on_the_card(self):
        response = self.client.get(reverse("listings:nearby_masters"))
        self.assertContains(response, "Ár egyeztetés alapján")  # the same words as everywhere else
        self.assertNotContains(response, "Ár megegyezés szerint")

    def test_the_map_script_renders_the_price_text_escaped(self):
        # The price text goes through esc() like every other text of the popup, never raw into innerHTML.
        script = (Path(settings.BASE_DIR) / "static" / "js" / "fixmyhome.js").read_text(encoding="utf-8")
        self.assertIn("${esc(s.price)}", script)
        self.assertNotIn("${s.price}", script)
