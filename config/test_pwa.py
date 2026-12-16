import json
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import User

STATIC = Path(settings.BASE_DIR) / "static"


class PwaTests(TestCase):
    def test_the_manifest_uses_the_design_tokens_and_its_icons_exist(self):
        manifest = json.loads((STATIC / "manifest.webmanifest").read_text())
        css = (STATIC / "css/base.css").read_text()
        token = lambda name: re.search(rf"--{name}:\s*(#[0-9A-Fa-f]{{6}})", css).group(1)
        self.assertEqual((manifest["theme_color"], manifest["background_color"]), (token("ink"), token("bg")))
        self.assertEqual((manifest["name"], manifest["start_url"], manifest["display"]), ("FixMyHome", "/", "standalone"))
        self.assertIn("maskable", [icon["purpose"] for icon in manifest["icons"]])
        for icon in manifest["icons"] + [{"src": "icons/apple-touch-icon.png", "sizes": "180x180"}]:
            with Image.open(STATIC / icon["src"]) as image:
                self.assertEqual("%dx%d" % image.size, icon["sizes"])

    def test_every_page_links_the_manifest(self):
        response = self.client.get(reverse("login"))
        self.assertContains(response, 'rel="manifest"')
        self.assertContains(response, 'rel="apple-touch-icon"')

    def test_the_service_worker_is_served_from_the_root(self):
        response = self.client.get("/sw.js")
        self.assertEqual(response["Content-Type"], "text/javascript")
        self.assertEqual(response["Cache-Control"], "no-cache")
        self.assertContains(response, f"const OFFLINE = '{reverse('offline')}';")
        self.assertContains(response, "credentials: 'omit'")

    def test_the_offline_page_is_bilingual_and_has_no_session_data(self):
        user = User.objects.create_user(email="anna@example.com", password="Jelszo-12345", name="Anna Teszt")
        self.client.force_login(user)
        response = self.client.get(reverse("offline"))
        self.assertContains(response, "Nincs internet")
        self.assertContains(response, "Nema interneta")
        self.assertNotContains(response, "Anna Teszt")
        self.assertNotContains(response, "csrfmiddlewaretoken")
