"""B5: a mester térképe, /api/hirdetesek/: a nyitott hirdetések a szakmáiban, körzet és szakma szerint."""

from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.geo import CITIES
from listings.models import Ad, Application
from listings.tests.test_sprint1 import make_ad, make_master, make_user


class MasterAdsApiTests(TestCase):
    url = reverse("listings:api_master_ads")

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
        return [ad["id"] for ad in self.client.get(self.url, params).json()["ads"]]

    def test_open_ads_of_every_trade_nearest_first(self):
        data = self.client.get(self.url).json()
        self.assertEqual(data["radius_km"], 20)
        self.assertEqual(data["center"], {"lat": CITIES["Szabadka"][0], "lng": CITIES["Szabadka"][1]})
        self.assertEqual([ad["id"] for ad in data["ads"]], [self.tap.pk, self.wall.pk])
        wall = data["ads"][1]
        self.assertEqual((wall["category"], wall["city"], wall["applied"]), ("Festő", "Palics", True))
        self.assertEqual(wall["url"], reverse("listings:ad_detail", args=[self.wall.pk]))
        self.assertFalse(data["ads"][0]["applied"])

    def test_filters_by_radius_and_trade(self):
        self.assertEqual(self.ids(r=100), [self.tap.pk, self.wall.pk, self.far.pk])
        self.assertEqual(self.ids(r=100, kat="Vízszerelő"), [self.tap.pk, self.far.pk])
        self.assertEqual(self.ids(kat="Asztalos"), [])  # nem a szakmája: semmi

    def test_page_uses_the_same_filter(self):
        response = self.client.get(reverse("listings:master_ads"), {"kat": "Festő"})
        self.assertEqual([ad.pk for ad in response.context["ads"]], [self.wall.pk])
        self.assertEqual([c.name for c in response.context["categories"]], ["Festő", "Vízszerelő"])

    def test_only_masters(self):
        for role in (Role.USER, Role.SUPPORT):
            self.client.force_login(make_user(f"{role}@example.com", role))
            self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_master_without_profile_gets_an_empty_list(self):
        self.client.force_login(make_user("uj@example.com", Role.MASTER))
        self.assertEqual(self.client.get(self.url).json(), {"radius_km": 20, "center": None, "ads": []})
