"""Jelentés gomb (US-12): a hirdetést és a képeit jelenteni lehet, ugyanazt csak egyszer, és a jelentés elmentődik."""

import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Role
from listings.models import AdImage, Report
from listings.tests.test_sprint1 import make_ad, make_master, make_user

GIF = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x00\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ReportTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.image = AdImage.objects.create(ad=self.ad, image=SimpleUploadedFile("csap.gif", GIF, "image/gif"))
        self.master = make_master("bela@example.com")
        self.url = reverse("listings:report_ad", args=[self.ad.pk])
        self.client.force_login(self.master)

    def test_ad_can_be_reported_and_is_saved(self):
        response = self.client.post(self.url, {"target": "ad", "reason": Report.Reason.OFFENSIVE})
        self.assertRedirects(response, reverse("listings:ad_detail", args=[self.ad.pk]))
        report = Report.objects.get()
        self.assertEqual((report.reporter, report.ad, report.image, report.reason),
                         (self.master, self.ad, None, Report.Reason.OFFENSIVE))

    def test_image_can_be_reported(self):
        self.client.post(self.url, {"target": str(self.image.pk), "reason": Report.Reason.INAPPROPRIATE})
        self.assertEqual(Report.objects.get().image, self.image)

    def test_same_thing_only_once_but_ad_and_image_separately(self):
        for target in ("ad", "ad", str(self.image.pk), str(self.image.pk)):
            self.client.post(self.url, {"target": target, "reason": Report.Reason.SPAM})
        self.assertEqual(Report.objects.count(), 2)

    def test_database_rejects_duplicate_even_without_the_view(self):
        Report.objects.create(reporter=self.master, ad=self.ad, reason=Report.Reason.SCAM)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.create(reporter=self.master, ad=self.ad, reason=Report.Reason.OTHER)

    def test_reason_is_required(self):
        response = self.client.post(self.url, {"target": "ad"})
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "kötelező", status_code=400)
        self.assertFalse(Report.objects.exists())

    def test_image_of_another_ad_is_rejected(self):
        other = make_ad(make_user("cili@example.com"))
        foreign = AdImage.objects.create(ad=other, image=SimpleUploadedFile("x.gif", GIF, "image/gif"))
        response = self.client.post(self.url, {"target": str(foreign.pk), "reason": Report.Reason.SPAM})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Report.objects.exists())

    def test_owner_and_support_cannot_report(self):
        for user in (self.owner, make_user("help@example.com", Role.SUPPORT)):
            self.client.force_login(user)
            response = self.client.post(self.url, {"target": "ad", "reason": Report.Reason.SPAM})
            self.assertEqual(response.status_code, 403)
        self.assertFalse(Report.objects.exists())

    def test_anonymous_must_log_in(self):
        self.client.logout()
        response = self.client.post(self.url, {"target": "ad", "reason": Report.Reason.SPAM})
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
        self.assertFalse(Report.objects.exists())

    def test_detail_page_shows_report_buttons_only_to_others(self):
        detail = reverse("listings:ad_detail", args=[self.ad.pk])
        response = self.client.get(detail, {"jelentes": self.image.pk})
        self.assertContains(response, 'id="jelentes" open')
        self.assertContains(response, f'href="?jelentes={self.image.pk}#jelentes"')
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(detail), 'id="jelentes"')
