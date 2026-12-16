"""B5: the master's map. No API: the server-rendered list items carry the pins (data-map-item), the #map element the
center and the radius. Open ads of the master's trades, by radius and trade."""

from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.geo import CITIES
from listings.models import Ad, Application
from listings.tests.test_sprint1 import make_ad, make_master, make_user, map_of, pins


def pin(lat, lng):
    return str(lat), str(lng)


class MasterAdsMapTests(TestCase):
    url = reverse("listings:master_ads")

    def setUp(self):
        self.master = make_master("bela@example.com", profession=["Vízszerelő", "Festő"], city="Szabadka")
        owner = make_user("anna@example.com")
        self.tap = make_ad(owner, "Vízszerelő", "Szabadka")
        self.wall = make_ad(owner, "Festő", "Palics")  # ~5 km
        self.far = make_ad(owner, "Vízszerelő", "Újvidék")  # ~90 km
        make_ad(owner, "Asztalos", "Szabadka")  # nem a szakmája
        make_ad(owner, "Vízszerelő", "Szabadka", status=Ad.Status.DONE)  # nem nyitott
        Application.objects.create(ad=self.wall, master=self.master)
        self.client.force_login(self.master)

    def ids(self, **params):
        return [ad.pk for ad in self.client.get(self.url, params).context["ads"]]

    def test_open_ads_of_every_trade_nearest_first_with_a_pin_each(self):
        response = self.client.get(self.url)
        the_map, items = map_of(response)
        self.assertEqual((the_map["data-lat"], the_map["data-lng"]), pin(*CITIES["Szabadka"]))
        self.assertEqual(the_map["data-radius"], "20")
        self.assertNotIn("data-api", the_map)
        self.assertEqual([ad.pk for ad in response.context["ads"]], [self.tap.pk, self.wall.pk])
        self.assertEqual(pins(response), [pin(*CITIES["Szabadka"]), pin(*CITIES["Palics"])])
        self.assertEqual([item["data-title"] for item in items], [self.tap.title, self.wall.title])
        self.assertTrue(all(item.get("data-pin") for item in items))

    def test_the_ad_applied_for_is_marked(self):
        response = self.client.get(self.url)
        self.assertEqual(response.context["applied_ids"], {self.wall.pk})
        self.assertContains(response, "Jelentkeztél", count=1)

    def test_filters_by_radius_and_trade(self):
        self.assertEqual(self.ids(r=100), [self.tap.pk, self.wall.pk, self.far.pk])
        self.assertEqual(pins(self.client.get(self.url, {"r": 100})),
                         [pin(*CITIES["Szabadka"]), pin(*CITIES["Palics"]), pin(*CITIES["Újvidék"])])
        self.assertEqual(self.ids(r=100, kat="Vízszerelő"), [self.tap.pk, self.far.pk])
        response = self.client.get(self.url, {"kat": "Festő"})
        self.assertEqual(pins(response), [pin(*CITIES["Palics"])])
        self.assertEqual([c.name for c in response.context["categories"]], ["Festő", "Vízszerelő"])
        self.assertEqual(self.ids(kat="Asztalos"), [])  # nem a szakmája: semmi

    def test_only_masters(self):
        for role in (Role.USER, Role.SUPPORT):
            self.client.force_login(make_user(f"{role}@example.com", role))
            self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_master_without_profile_gets_no_pins(self):
        self.client.force_login(make_user("uj@example.com", Role.MASTER))
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["ads"])
        self.assertEqual(map_of(response)[1], [])


class NoMapApiTests(TestCase):
    def test_no_template_asks_an_api_for_the_map(self):
        templates = Path(settings.BASE_DIR) / "templates"
        self.assertEqual([p.name for p in templates.rglob("*.html") if "data-api" in p.read_text(encoding="utf-8")], [])


class ViewSwitchTests(TestCase):
    """#102: phones switch between the list and the map ("Nézet: Lista / Térkép"); the list shows first."""

    def assert_switch(self, response):
        self.assertContains(response, '<div class="split" data-view="list">', count=1)
        self.assertContains(response, '<button type="button" value="list" aria-pressed="true">', count=1)
        self.assertContains(response, '<button type="button" value="map" aria-pressed="false">', count=1)

    def test_nearby_masters_has_the_switch(self):
        self.client.force_login(make_user("anna@example.com"))
        lat, lng = CITIES["Szabadka"]
        session = self.client.session
        session["location"] = {"lat": lat, "lng": lng, "text": "Szabadka"}
        session.save()
        self.assert_switch(self.client.get(reverse("listings:nearby_masters")))

    def test_master_ads_has_the_switch(self):
        self.client.force_login(make_master("bela@example.com", profession=["Vízszerelő"], city="Szabadka"))
        self.assert_switch(self.client.get(reverse("listings:master_ads")))
