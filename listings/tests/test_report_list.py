"""Ügyfélszolgálat látja a jelentett tartalmakat (US-12): csak az ügyfélszolgálat éri el az oldalt."""

import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Role
from listings.models import AdImage, Report
from listings.tests.test_reports import GIF
from listings.tests.test_sprint1 import make_ad, make_master, make_user


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ReportListTests(TestCase):
    def setUp(self):
        self.url = reverse("listings:report_list")
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.master = make_master("bela@example.com")
        self.support = make_user("support@example.com", Role.SUPPORT)

    def test_support_sees_reports(self):
        Report.objects.create(reporter=self.master, ad=self.ad, reason=Report.Reason.SPAM)
        self.client.force_login(self.support)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Csöpög a csap")
        self.assertContains(response, "Reklám, kéretlen tartalom")
        self.assertContains(response, "bela@example.com")

    def test_support_sees_reported_image(self):
        image = AdImage.objects.create(ad=self.ad, image=SimpleUploadedFile("csap.gif", GIF, "image/gif"))
        Report.objects.create(reporter=self.master, ad=self.ad, image=image, reason=Report.Reason.OFFENSIVE)
        self.client.force_login(self.support)
        self.assertContains(self.client.get(self.url), "Jelentett kép")

    def test_empty_list_shows_message(self):
        self.client.force_login(self.support)
        self.assertContains(self.client.get(self.url), "Nincs jelentés")

    def test_user_and_master_cannot_open_it(self):
        for account in (self.owner, self.master):
            self.client.force_login(account)
            self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, f"{reverse('login')}?next={self.url}")