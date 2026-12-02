from importlib import import_module

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from accounts.models import Role
from listings.geo import CITIES
from listings.pricing import format_price
from listings.models import CATEGORY_NAMES, Category, ServiceListing
from listings.tests.test_sprint1 import make_master, make_user


class SerbianLanguageTests(TestCase):
    """sr-latn (cookie or Accept-Language): the Python texts are Serbian, not Hungarian; Hungarian stays the default."""

    def setUp(self):
        # Middleware activates the language in this thread; later tests that call forms directly expect Hungarian.
        self.addCleanup(translation.activate, settings.LANGUAGE_CODE)

    def use_serbian(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"

    def test_register_form_in_serbian(self):
        self.use_serbian()
        response = self.client.get(reverse("register"))
        self.assertContains(response, '<html lang="sr-latn"')
        self.assertContains(response, "Ponovite lozinku")
        self.assertContains(response, "Zanimanja (samo za majstore)")
        self.assertNotContains(response, "Jelszó újra")
        self.assertNotContains(response, "Szakmák (csak mestereknek)")

    def test_accept_language_header_picks_serbian(self):
        response = self.client.get(reverse("register"), HTTP_ACCEPT_LANGUAGE="sr-Latn,sr;q=0.9")
        self.assertContains(response, "Ponovite lozinku")
        self.assertNotContains(response, "Jelszó újra")

    def test_hungarian_is_the_default(self):
        response = self.client.get(reverse("register"))
        self.assertContains(response, '<html lang="hu"')
        self.assertContains(response, "Jelszó újra")

    def test_ad_form_and_trade_names_in_serbian(self):
        self.client.force_login(make_user("anna@example.com"))
        self.use_serbian()
        response = self.client.get(reverse("listings:ad_create"))
        self.assertContains(response, "Npr. Curi slavina u kuhinji")
        self.assertContains(response, "Vodoinstalater")  # Category.__str__ in the trade dropdown
        self.assertNotContains(response, "Pl. Csöpög a konyhai csap")
        self.assertNotContains(response, ">Vízszerelő<")

    def test_master_pages_and_messages_in_serbian(self):
        master = make_master("mester@example.com")
        self.client.force_login(master)
        self.use_serbian()
        response = self.client.get(reverse("listings:my_jobs"))
        self.assertContains(response, ">U toku<")
        self.assertNotContains(response, ">Folyamatban<")

        service = ServiceListing.objects.create(
            master=master, title="Csap", description="Csapcsere.", category=master.master_profile.professions.get(),
            service_area="Szabadka", price_category=ServiceListing.PriceCategory.LOW,
        )
        response = self.client.post(reverse("listings:service_toggle", args=[service.pk]), follow=True)
        self.assertContains(response, "Usluga je pauzirana.")
        self.assertNotContains(response, "A szolgáltatás szüneteltetve.")

    def test_language_switcher_sets_the_cookie_and_returns_to_the_page(self):
        page = reverse("register")
        response = self.client.post(reverse("set_language"), {"language": "sr-latn", "next": page})
        self.assertRedirects(response, page, fetch_redirect_response=False)
        self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME].value, "sr-latn")
        self.assertContains(self.client.get(page), "Ponovite lozinku")

    def test_role_label_in_sidebar_in_serbian(self):
        self.client.force_login(make_user("anna@example.com", Role.MASTER))
        self.use_serbian()
        self.assertContains(self.client.get(reverse("listings:service_list")), "<small>Majstor</small>")

    def test_nearby_masters_trade_names_and_price_in_serbian(self):
        master = make_master("mester@example.com")
        ServiceListing.objects.create(
            master=master, title="Csap", description="Csapcsere.", category=master.master_profile.professions.get(),
            service_area="Szabadka", price_category=ServiceListing.PriceCategory.LOW,
        )
        self.client.force_login(make_user("anna@example.com"))
        session = self.client.session
        session["location"] = {"lat": CITIES["Szabadka"][0], "lng": CITIES["Szabadka"][1], "text": "Szabadka"}
        session.save()
        self.use_serbian()
        response = self.client.get(reverse("listings:nearby_masters"))
        # The map's pins are these list items, so the popup shows the same (translated) text.
        self.assertContains(response, "<b>Csap</b> · Vodoinstalater · Szabadka · Cena po dogovoru", html=False)
        self.assertNotContains(response, "Vízszerelő")
        self.assertNotContains(response, "Ár egyeztetés alapján")

    def test_service_form_price_fields_in_serbian(self):
        self.client.force_login(make_master("mester@example.com"))
        self.use_serbian()
        response = self.client.get(reverse("listings:service_create"))
        for text in ("Cena (din)", "Jedinica", "Početna cena („od”)", "Izaberi…", ">sat<", ">dolazak<", ">kom<"):
            self.assertContains(response, text)
        for text in ("---------", "Egység", ">óra<", ">darab<"):
            self.assertNotContains(response, text)

    def test_job_schedule_labels_in_serbian(self):
        from listings.forms import JobScheduleForm
        with translation.override("sr-latn"):
            labels = [str(field.label) for field in JobScheduleForm().fields.values()]
        self.assertIn("Dan", labels)
        self.assertIn("Sat", labels)

    def test_every_seeded_category_has_a_translatable_name(self):
        # Category.__str__ translates only the names makemessages saw (CATEGORY_NAMES).
        seeded = import_module("listings.migrations.0002_seed_categories").CATEGORIES
        self.assertLessEqual(set(seeded), set(CATEGORY_NAMES))
        self.assertLessEqual(set(Category.objects.values_list("name", flat=True)), set(CATEGORY_NAMES))

    def test_exact_and_from_prices_in_serbian(self):
        with translation.override("sr-latn"):
            self.assertEqual(format_price(3000, "hour", True), "od 3\u00a0000\u00a0din/sat")
            self.assertEqual(format_price(450, "sqm"), "450\u00a0din/m²")
