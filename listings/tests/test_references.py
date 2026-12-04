"""Mester profilképe és referenciaképei (US-6, 2. sprint): a mester képeket tölt fel a korábbi munkáiról rövid
leírással, törölheti őket; a profilkép és a referenciák látszanak a listában (így a térképen is) és a jelentkezők
között; túl nagy vagy rossz típusú fájlt nem fogad el; más mester képeihez nem lehet hozzányúlni."""

import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import User
from listings.geo import CITIES
from listings.models import IMAGE_MAX_SIDE, MAX_UPLOAD_MB, Application, DeletionLog, ReferenceImage
from listings.tests.test_sprint1 import make_ad, make_master, make_user

MEDIA = tempfile.mkdtemp()


def picture(name="munka.png", size=(2400, 1200), fmt="PNG"):
    out = BytesIO()
    Image.new("RGB", size, "blue").save(out, fmt)
    return SimpleUploadedFile(name, out.getvalue(), f"image/{fmt.lower()}")


def make_reference(master, caption="Fürdőszoba"):
    return ReferenceImage.objects.create(master=master, image=picture(), caption=caption)


@override_settings(MEDIA_ROOT=MEDIA)
class ReferenceUploadTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.master = make_master("bela@example.com")
        self.client.force_login(self.master)
        self.url = reverse("listings:reference_list")

    def upload(self, file=None, caption="Konyha felújítása"):
        return self.client.post(self.url, {"image": file or picture(), "caption": caption})

    def test_upload_with_caption_is_shrunk_and_listed(self):
        response = self.upload()
        self.assertRedirects(response, self.url)
        reference = ReferenceImage.objects.get()
        self.assertEqual((reference.master, reference.caption), (self.master, "Konyha felújítása"))
        self.assertTrue(reference.image.name.endswith(".jpg"))
        with Image.open(reference.image.path) as image:
            self.assertEqual(max(image.size), IMAGE_MAX_SIDE)
        page = self.client.get(self.url)
        self.assertContains(page, "Konyha felújítása")
        self.assertContains(page, reference.image.url)

    def test_caption_is_required(self):
        response = self.upload(caption="   ")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ReferenceImage.objects.exists())

    def test_wrong_type_is_refused(self):
        response = self.upload(SimpleUploadedFile("szamla.pdf", b"%PDF-1.4", "application/pdf"))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ReferenceImage.objects.exists())

    def test_image_with_other_extension_is_refused(self):
        response = self.upload(picture("kep.bmp", (100, 100), "BMP"))
        self.assertContains(response, "Csak JPG, PNG, WebP vagy GIF", status_code=400)

    def test_not_an_image_is_refused(self):
        response = self.upload(SimpleUploadedFile("kep.png", b"nem kep", "image/png"))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ReferenceImage.objects.exists())

    def test_too_large_file_is_refused(self):
        big = SimpleUploadedFile("nagy.png", b"0" * (MAX_UPLOAD_MB * 1024 * 1024 + 1), "image/png")
        response = self.upload(big)
        self.assertContains(response, f"legfeljebb {MAX_UPLOAD_MB} MB", status_code=400)

    def test_limit_on_the_number_of_pictures(self):
        for n in range(ReferenceImage.MAX_COUNT):
            make_reference(self.master, f"Munka {n}")
        response = self.upload()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ReferenceImage.objects.count(), ReferenceImage.MAX_COUNT)

    def test_delete_own_picture_logs_it(self):
        reference = make_reference(self.master)
        response = self.client.post(reverse("listings:reference_delete", args=[reference.pk]))
        self.assertRedirects(response, self.url)
        self.assertFalse(ReferenceImage.objects.exists())
        self.assertTrue(DeletionLog.objects.filter(object_id=reference.pk, object_type="referenciakép").exists())

    def test_deleted_picture_file_is_removed(self):
        reference = make_reference(self.master)
        storage, name = reference.image.storage, reference.image.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("listings:reference_delete", args=[reference.pk]))
        self.assertFalse(storage.exists(name))

    def test_other_masters_picture_cannot_be_touched(self):
        other = make_reference(make_master("cili@example.com"), "Cili munkája")
        response = self.client.post(reverse("listings:reference_delete", args=[other.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(ReferenceImage.objects.filter(pk=other.pk).exists())
        self.assertNotContains(self.client.get(self.url), "Cili munkája")

    def test_only_masters_and_only_post_for_delete(self):
        reference = make_reference(self.master)
        self.assertEqual(self.client.get(reverse("listings:reference_delete", args=[reference.pk])).status_code, 405)
        self.client.force_login(make_user("anna@example.com"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(reverse("listings:reference_delete", args=[reference.pk])).status_code, 403)

    def test_sidebar_and_profile_link_to_references(self):
        self.assertContains(self.client.get(reverse("listings:profile")), self.url)
        self.assertContains(self.client.get(reverse("listings:my_jobs")), self.url)


@override_settings(MEDIA_ROOT=MEDIA)
class AvatarUploadRulesTests(TestCase):
    def setUp(self):
        self.user = make_user("anna@example.com")
        self.client.force_login(self.user)

    def post(self, file):
        return self.client.post(reverse("listings:profile"), {
            "name": self.user.name, "phone": "", "email": self.user.email, "location_text": "", "avatar": file,
        })

    def test_too_large_avatar_is_refused(self):
        response = self.post(SimpleUploadedFile("arc.png", b"0" * (MAX_UPLOAD_MB * 1024 * 1024 + 1), "image/png"))
        self.assertIn("avatar", response.context["account_form"].errors)

    def test_avatar_of_other_type_is_refused(self):
        response = self.post(picture("arc.bmp", (100, 100), "BMP"))
        self.assertIn("avatar", response.context["account_form"].errors)
        self.user.refresh_from_db()
        self.assertFalse(self.user.avatar)


@override_settings(MEDIA_ROOT=MEDIA)
class PicturesShownTests(TestCase):
    def setUp(self):
        self.master = make_master("bela@example.com")
        User.objects.filter(pk=self.master.pk).update(avatar="avatars/bela.jpg")
        self.master.refresh_from_db()
        self.plain = make_master("cili@example.com", city="Palics")
        self.customer = make_user("anna@example.com")

    def nearby_page(self):
        self.client.force_login(self.customer)
        session = self.client.session
        session["location"] = {"lat": CITIES["Szabadka"][0], "lng": CITIES["Szabadka"][1], "text": "Szabadka"}
        session.save()
        return self.client.get(reverse("listings:nearby_masters"), {"r": 20})

    def test_list_shows_avatar_or_initials(self):
        response = self.nearby_page()
        self.assertContains(response, f'<img class="avatar avatar-sm" src="{self.master.avatar.url}"')
        self.assertContains(response, '<span class="avatar avatar-sm"')  # the other master: initials

    def test_list_shows_up_to_three_references_and_a_counter(self):
        for n in range(5):
            make_reference(self.master, f"Munka {n}")
        response = self.nearby_page()
        self.assertContains(response, 'title="Munka 4"')  # the newest first
        self.assertContains(response, 'title="Munka 2"')
        self.assertNotContains(response, 'title="Munka 1"')
        self.assertContains(response, '<li class="ref-more">+2</li>', html=True)

    def test_list_needs_no_extra_query_per_master(self):
        for master in (self.master, self.plain):
            make_reference(master)
        self.nearby_page()  # warm up (session, sites)
        with self.assertNumQueries(self._queries()):
            self.nearby_page()
        make_reference(make_master("dora@example.com", city="Palics"))
        with self.assertNumQueries(self._queries()):
            self.nearby_page()

    def _queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as captured:
            self.nearby_page()
        return len(captured)

    def test_applicants_show_the_avatar(self):
        ad = make_ad(self.customer)
        Application.objects.create(ad=ad, master=self.master)
        self.client.force_login(self.customer)
        response = self.client.get(reverse("listings:ad_detail", args=[ad.pk]))
        self.assertContains(response, f'src="{self.master.avatar.url}"')
