"""B2: az ügyfélszolgálat böngészi a mestereket és a hirdetéseket, és indoklással törli a sértő tartalmat."""

import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Role
from listings.geo import CITIES
from listings.models import Ad, AdImage, Application, DeletionLog, Report
from listings.tests.test_reports import GIF
from listings.tests.test_sprint1 import make_ad, make_master, make_user, pins


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ModerationTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.image = AdImage.objects.create(ad=self.ad, image=SimpleUploadedFile("csap.gif", GIF, "image/gif"))
        self.master = make_master("bela@example.com")
        Application.objects.create(ad=self.ad, master=self.master)
        Report.objects.create(reporter=self.master, ad=self.ad, image=self.image, reason=Report.Reason.OFFENSIVE)
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.url = reverse("listings:moderate", args=[self.ad.pk])

    def test_support_deletes_an_image_with_reason_and_log(self):
        self.client.force_login(self.support)
        response = self.client.post(self.url, {"target": str(self.image.pk), "reason": "Sértő kép."})
        self.assertRedirects(response, reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertFalse(AdImage.objects.exists())
        self.assertTrue(Ad.objects.filter(pk=self.ad.pk).exists())
        # A kép jelentése is vele törlődik, és az is a naplóba kerül.
        self.assertEqual(set(DeletionLog.objects.values_list("reason", flat=True)), {"Sértő kép."})
        self.assertEqual(DeletionLog.objects.count(), 2)  # a kép és a jelentése
        self.assertEqual(DeletionLog.objects.first().deleted_by, self.support)

    def test_support_deletes_the_ad_with_everything_on_it(self):
        self.client.force_login(self.support)
        response = self.client.post(self.url, {"target": "ad", "reason": "Csalás."})
        self.assertRedirects(response, reverse("listings:report_list"))
        self.assertFalse(Ad.objects.exists())
        self.assertEqual(DeletionLog.objects.filter(object_id=self.ad.pk, object_type="hirdetés").count(), 1)
        self.assertEqual(DeletionLog.objects.count(), 4)  # hirdetés, kép, jelentkezés, jelentés

    def test_reason_is_required(self):
        self.client.force_login(self.support)
        response = self.client.post(self.url, {"target": "ad", "reason": "   "})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Ad.objects.exists())
        self.assertFalse(DeletionLog.objects.exists())

    def test_image_of_another_ad_cannot_be_targeted(self):
        other = AdImage.objects.create(ad=make_ad(self.owner), image=SimpleUploadedFile("x.gif", GIF, "image/gif"))
        self.client.force_login(self.support)
        response = self.client.post(self.url, {"target": str(other.pk), "reason": "Sértő."})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(AdImage.objects.count(), 2)

    def test_other_roles_cannot_delete_foreign_content(self):
        stranger = make_user("cecil@example.com")
        for user in (self.owner, self.master, stranger):
            with self.subTest(user=user.email):
                self.client.force_login(user)
                response = self.client.post(self.url, {"target": "ad", "reason": "Csak úgy."})
                self.assertEqual(response.status_code, 403)
                self.assertNotContains(self.client.get(reverse("listings:ad_detail", args=[self.ad.pk])),
                                       'id="moderalas"', status_code=200 if user != stranger else 403)
        self.client.logout()
        self.assertRedirects(self.client.post(self.url, {"target": "ad", "reason": "x"}),
                             f"{reverse('login')}?next={self.url}")
        self.assertTrue(Ad.objects.exists())
        self.assertFalse(DeletionLog.objects.exists())

    def test_moderation_form_on_the_ad_page_and_link_from_the_reports(self):
        self.client.force_login(self.support)
        detail = reverse("listings:ad_detail", args=[self.ad.pk])
        self.assertContains(self.client.get(detail), 'id="moderalas"')
        self.assertContains(self.client.get(reverse("listings:report_list")),
                            f"{detail}?torles={self.image.pk}#moderalas")
        # ?torles=<kép> előre kiválasztja a képet
        response = self.client.get(detail, {"torles": self.image.pk})
        self.assertEqual(response.context["moderation_form"]["target"].value(), str(self.image.pk))


class SupportBrowsingTests(TestCase):
    def setUp(self):
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.client.force_login(self.support)

    def test_support_browses_masters_with_their_services(self):
        make_master("bela@example.com")
        lat, lng = CITIES["Szabadka"]
        self.assertEqual(self.client.get(reverse("listings:nearby_masters")).status_code, 200)
        self.client.post(reverse("listings:save_location"), {"location_text": "Szabadka"})
        response = self.client.get(reverse("listings:nearby_masters"))
        self.assertContains(response, 'data-title="bela"')
        self.assertContains(response, reverse("listings:master_detail", args=[response.context["masters"][0].user_id]))
        self.assertEqual(pins(response), [(str(lat), str(lng))])
        self.assertEqual([str(p.trade) for p in response.context["masters"]], ["Vízszerelő"])
        # Only a customer can ask for an offer: the support's page has no link to the ad form.
        self.assertNotContains(response, reverse("listings:ad_create"))

    def test_support_lists_every_ad_and_filters_by_status(self):
        owner = make_user("anna@example.com")
        make_ad(owner)
        done = make_ad(owner, status=Ad.Status.DONE)
        response = self.client.get(reverse("listings:all_ads"))
        self.assertEqual(len(response.context["ads"]), 2)
        response = self.client.get(reverse("listings:all_ads"), {"allapot": "done"})
        self.assertEqual([ad.pk for ad in response.context["ads"]], [done.pk])
        self.assertEqual(self.client.get(reverse("listings:ad_detail", args=[done.pk])).status_code, 200)

    def test_others_cannot_open_the_support_ad_list(self):
        for role in (Role.USER, Role.MASTER):
            self.client.force_login(make_user(f"{role}@example.com", role))
            self.assertEqual(self.client.get(reverse("listings:all_ads")).status_code, 403)
