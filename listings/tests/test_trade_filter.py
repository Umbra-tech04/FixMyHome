"""Mesterek szűrése szakma szerint (US-2, 2. sprint): a közeli mesterek listáján egyszerre több szakma is
választható; a távolság szerinti sorrend megmarad, a térképen is csak a szűrt mesterek látszanak, és üres
találatnál a szűrő törölhető."""

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from listings.geo import CITIES, nearby_masters
from listings.models import Category
from listings.tests.test_sprint1 import make_master, make_user, map_of, pins


class TradeFilterTests(TestCase):
    def setUp(self):
        # Távolság Szabadkától: Palics ~8 km, Csantavér ~21 km.
        self.plumber = make_master("viz@example.com", "Vízszerelő", "Palics")
        self.painter = make_master("festo@example.com", "Festő", "Szabadka")
        self.electrician = make_master("villany@example.com", "Villanyszerelő", "Szabadka")
        self.far_painter = make_master("festo2@example.com", "Festő", "Csantavér")
        self.client.force_login(make_user("anna@example.com"))
        session = self.client.session
        session["location"] = {"lat": CITIES["Szabadka"][0], "lng": CITIES["Szabadka"][1], "text": "Szabadka"}
        session.save()
        self.url = reverse("listings:nearby_masters")

    def get(self, *trades, r=50):
        return self.client.get(self.url, {"r": r, "kat": list(trades)})

    def users(self, response):
        return [profile.user for profile in response.context["masters"]]

    def test_several_trades_at_once_in_distance_order(self):
        response = self.get("Festő", "Vízszerelő")
        self.assertEqual(self.users(response), [self.painter, self.plumber, self.far_painter])

    def test_map_shows_only_the_filtered_masters(self):
        response = self.get("Festő", "Vízszerelő")
        self.assertEqual([item["data-title"] for item in map_of(response)[1]], ["festo", "viz", "festo2"])
        self.assertEqual(len(pins(self.get("Villanyszerelő"))), 1)

    def test_one_trade_still_works_like_before(self):
        response = self.get("Villanyszerelő")
        self.assertEqual(self.users(response), [self.electrician])
        self.assertEqual(response.context["category"], "Villanyszerelő")

    def test_no_filter_shows_everyone(self):
        response = self.client.get(self.url, {"r": 50})
        self.assertEqual(len(self.users(response)), 4)
        self.assertNotContains(response, "Szűrő törlése")

    def test_unknown_trade_names_are_ignored(self):
        self.assertEqual(self.users(self.get("Festő", "Nemletezo")), [self.painter, self.far_painter])
        self.assertEqual(len(self.users(self.get("Nemletezo"))), 4)

    def test_chips_are_checked_for_the_selected_trades(self):
        ids = {c.name: c.pk for c in Category.objects.all()}
        content = self.get("Festő", "Vízszerelő").content.decode()
        self.assertInHTML(f'<input type="checkbox" name="kat" value="{ids["Festő"]}" checked>', content)
        self.assertInHTML(f'<input type="checkbox" name="kat" value="{ids["Vízszerelő"]}" checked>', content)
        self.assertInHTML(f'<input type="checkbox" name="kat" value="{ids["Asztalos"]}">', content)

    def test_checkboxes_send_ids_and_the_filter_takes_them(self):
        ids = [Category.objects.get(name=name).pk for name in ("Festő", "Vízszerelő")]
        response = self.client.get(self.url, {"r": 50, "kat": ids})
        self.assertEqual(self.users(response), [self.painter, self.plumber, self.far_painter])
        # The links carry the names again, like every other link of the app.
        self.assertContains(response, 'href="?r=5&amp;kat=Fest%C5%91&amp;kat=V%C3%ADzszerel%C5%91"')

    def test_radius_links_keep_the_filter(self):
        response = self.get("Festő", "Vízszerelő", r=20)
        self.assertContains(response, 'href="?r=5&amp;kat=Fest%C5%91&amp;kat=V%C3%ADzszerel%C5%91"')

    def test_search_bar_keeps_a_multi_trade_filter(self):
        response = self.get("Festő", "Vízszerelő", r=20)
        self.assertContains(response, "Szakmák: 2 (szűrő)")

    def test_empty_result_says_so_and_offers_clearing(self):
        response = self.get("Asztalos", "Lakatos", r=5)
        self.assertEqual(self.users(response), [])
        self.assertContains(response, "nincs elérhető mester a kiválasztott szakmákban")
        self.assertContains(response, 'href="?r=5"')
        self.assertContains(response, "Szűrő törlése")
        self.assertEqual(map_of(response)[1], [])

    def test_suggestion_respects_the_filter(self):
        # A palicsi vízszerelő ~8 km-re van: 5 km-en belül nincs, a javaslat a 10 km, és a link a szűrőt is viszi.
        response = self.get("Vízszerelő", r=5)
        self.assertEqual(response.context["suggestion"], 10)
        self.assertContains(response, 'href="?r=10&amp;kat=V%C3%ADzszerel%C5%91"')

    def test_geo_accepts_a_list_of_trades(self):
        here = CITIES["Szabadka"]
        self.assertEqual([p.user for p in nearby_masters(*here, 50, ["Villanyszerelő", "Vízszerelő"])],
                         [self.electrician, self.plumber])
        self.assertEqual(len(nearby_masters(*here, 50, [])), 4)

    def test_filter_in_serbian(self):
        self.addCleanup(translation.activate, settings.LANGUAGE_CODE)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"
        response = self.get("Festő", "Vízszerelő")
        self.assertContains(response, "Poništi filter")
        self.assertNotContains(response, "Szűrő törlése")
