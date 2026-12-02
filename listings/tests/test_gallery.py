"""Hirdetés képei nagyban (US-8, 2. sprint #8): galéria a hirdetés oldalán, képkérés a jelentkezésben,
és a hirdető utólag is tölthet fel képet (összesen legfeljebb MAX_IMAGES)."""

import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from listings.forms import MAX_IMAGES
from listings.models import Ad, AdImage, Application
from listings.tests.test_sprint1 import make_ad, make_master, make_user

GIF = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x00\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"


def gif(name="kep.gif"):
    return SimpleUploadedFile(name, GIF, "image/gif")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class GalleryViewTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.master = make_master("bela@example.com")
        self.url = reverse("listings:ad_detail", args=[self.ad.pk])

    def test_master_sees_every_image_as_gallery_item_in_upload_order(self):
        first, second = (AdImage.objects.create(ad=self.ad, image=gif(f"{n}.gif")) for n in (1, 2))
        self.client.force_login(self.master)
        response = self.client.get(self.url)
        self.assertContains(response, "data-gallery")
        self.assertContains(response, "data-gallery-item", count=2)
        self.assertContains(response, "2 kép")
        content = response.content.decode()
        self.assertLess(content.index(first.image.url), content.index(second.image.url))
        self.assertContains(response, f'alt="1. kép a hirdetéshez: {self.ad.title}"')

    def test_no_images_message_for_master_and_owner(self):
        for user in (self.master, self.owner):
            self.client.force_login(user)
            response = self.client.get(self.url)
            self.assertContains(response, "Nincs csatolt kép.")
            self.assertNotContains(response, "data-gallery")

    def test_owner_sees_gallery_without_report_links(self):
        AdImage.objects.create(ad=self.ad, image=gif())
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertContains(response, "data-gallery-item", count=1)
        self.assertNotContains(response, "?jelentes=")

    def test_owner_sees_upload_form_only_while_ad_is_editable(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url), reverse("listings:ad_add_images", args=[self.ad.pk]))
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.WITHDRAWN)
        self.assertNotContains(self.client.get(self.url), reverse("listings:ad_add_images", args=[self.ad.pk]))

    def test_master_does_not_see_upload_form(self):
        self.client.force_login(self.master)
        self.assertNotContains(self.client.get(self.url), reverse("listings:ad_add_images", args=[self.ad.pk]))


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class MoreImagesRequestTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.master = make_master("bela@example.com")
        self.client.force_login(self.master)

    def apply(self, **data):
        return self.client.post(reverse("listings:apply", args=[self.ad.pk]), {"message": "Megnézném.", **data})

    def test_master_can_ask_for_more_images_when_applying(self):
        self.apply(wants_more_images="on")
        self.assertTrue(Application.objects.get().wants_more_images)

    def test_not_asking_is_the_default(self):
        self.apply()
        self.assertFalse(Application.objects.get().wants_more_images)

    def test_apply_form_offers_the_request(self):
        response = self.client.get(reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertContains(response, 'name="wants_more_images"')
        self.assertContains(response, "Kérek még képet a hirdetőtől")

    def test_owner_and_master_see_the_request(self):
        self.apply(wants_more_images="on")
        self.assertContains(self.client.get(reverse("listings:ad_detail", args=[self.ad.pk])),
                            "Több képet kértél a hirdetőtől.")
        self.client.force_login(self.owner)
        response = self.client.get(reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertContains(response, "Több képet kér a munkáról.")
        self.assertContains(response, 'href="#kepek"')

    def test_no_request_no_note(self):
        self.apply()
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(reverse("listings:ad_detail", args=[self.ad.pk])), "Több képet kér")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class AddImagesTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.url = reverse("listings:ad_add_images", args=[self.ad.pk])
        self.client.force_login(self.owner)

    def test_owner_uploads_more_images(self):
        AdImage.objects.create(ad=self.ad, image=gif())
        response = self.client.post(self.url, {"images": [gif("a.gif"), gif("b.gif")]})
        self.assertRedirects(response, reverse("listings:ad_detail", args=[self.ad.pk]) + "#kepek")
        self.assertEqual(self.ad.images.count(), 3)

    def test_upload_works_while_in_progress(self):
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.IN_PROGRESS)
        self.client.post(self.url, {"images": [gif()]})
        self.assertEqual(self.ad.images.count(), 1)

    def test_closed_or_withdrawn_ad_takes_no_images(self):
        for status in (Ad.Status.DONE, Ad.Status.WITHDRAWN):
            Ad.objects.filter(pk=self.ad.pk).update(status=status)
            response = self.client.post(self.url, {"images": [gif()]})
            self.assertRedirects(response, reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertFalse(self.ad.images.exists())

    def test_empty_upload_shows_error(self):
        response = self.client.post(self.url, {})
        self.assertContains(response, "Válassz ki legalább egy képet.", status_code=400)

    def test_not_an_image_is_rejected(self):
        fake = SimpleUploadedFile("virus.gif", b"nem kep", "image/gif")
        response = self.client.post(self.url, {"images": [fake]})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.ad.images.exists())

    def test_total_is_capped_at_max_images(self):
        for _ in range(MAX_IMAGES - 1):
            AdImage.objects.create(ad=self.ad, image=gif())
        response = self.client.post(self.url, {"images": [gif("a.gif"), gif("b.gif")]})
        self.assertContains(response, "ehhez még 1 tölthető fel", status_code=400)
        self.assertEqual(self.ad.images.count(), MAX_IMAGES - 1)
        self.client.post(self.url, {"images": [gif()]})
        self.assertEqual(self.ad.images.count(), MAX_IMAGES)
        page = self.client.get(reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertContains(page, "már nem tölthetsz fel több képet")

    def test_edit_form_counts_existing_images_too(self):
        for _ in range(MAX_IMAGES):
            AdImage.objects.create(ad=self.ad, image=gif())
        response = self.client.post(reverse("listings:ad_edit", args=[self.ad.pk]), {
            "title": self.ad.title, "description": self.ad.description, "category": self.ad.category_id,
            "location_text": "Szabadka", "images": [gif()],
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ehhez még 0 tölthető fel")
        self.assertEqual(self.ad.images.count(), MAX_IMAGES)

    def test_other_users_ad_is_404_and_master_is_403(self):
        other = make_ad(make_user("cili@example.com"))
        response = self.client.post(reverse("listings:ad_add_images", args=[other.pk]), {"images": [gif()]})
        self.assertEqual(response.status_code, 404)
        self.client.force_login(make_master("bela@example.com"))
        self.assertEqual(self.client.post(self.url, {"images": [gif()]}).status_code, 403)
        self.assertFalse(AdImage.objects.exists())

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)