from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings import geo
from listings.geo import GeocodingError

User = get_user_model()


class SavedLocationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="anna@example.com", password="Jelszo-12345", name="Anna", role=Role.USER,
        )
        self.client.force_login(self.user)
        self.url = reverse("listings:save_location")

    def test_location_is_saved_to_the_account(self):
        self.client.post(self.url, {"location_text": "Zenta"})
        self.user.refresh_from_db()
        self.assertEqual((self.user.latitude, self.user.longitude), geo.CITIES["Zenta"])
        self.assertEqual(self.user.location_text, "Zenta")

    def test_location_survives_logout_and_login(self):
        self.client.post(self.url, {"location_text": "Zenta"})
        self.client.logout()
        self.client.force_login(self.user)  # új belépés = új, üres session
        self.assertNotIn("location", self.client.session)
        response = self.client.get(reverse("listings:nearby_masters"))
        self.assertEqual(response.context["location"]["text"], "Zenta")
        self.assertEqual(response.context["location"]["lat"], geo.CITIES["Zenta"][0])

    def test_location_can_be_changed(self):
        self.client.post(self.url, {"location_text": "Zenta"})
        self.client.post(self.url, {"location_text": "Palics"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.location_text, "Palics")
        self.assertEqual((self.user.latitude, self.user.longitude), geo.CITIES["Palics"])

    def test_free_address_uses_the_geocoder(self):
        with patch.object(geo, "_fetch_nominatim", return_value=[{"lat": "46.1012", "lon": "19.6671"}]):
            self.client.post(self.url, {"location_text": "Fő utca 12, Valahol"})
        self.user.refresh_from_db()
        self.assertEqual((self.user.latitude, self.user.longitude), (46.1012, 19.6671))

    def test_unknown_address_shows_error_and_keeps_old_location(self):
        self.client.post(self.url, {"location_text": "Zenta"})
        with patch.object(geo, "_fetch_nominatim", return_value=[]):
            response = self.client.post(self.url, {"location_text": "nincs ilyen cim 123"})
        self.assertContains(response, "Ismeretlen település vagy cím", status_code=400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.location_text, "Zenta")

    def test_service_down_shows_readable_error(self):
        with patch.object(geo, "_fetch_nominatim", side_effect=GeocodingError("URLError")):
            response = self.client.post(self.url, {"location_text": "nincs ilyen cim 123"})
        self.assertContains(response, "A címkereső most nem érhető el", status_code=400)

    def test_browser_coordinates_are_saved(self):
        self.client.post(self.url, {"location_text": "", "latitude": "46.2", "longitude": "19.7"})
        self.user.refresh_from_db()
        self.assertEqual((self.user.latitude, self.user.longitude), (46.2, 19.7))