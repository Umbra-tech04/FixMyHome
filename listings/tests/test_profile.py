"""Saját profil szerkesztése (US-15, 2. sprint): a felhasználó és a mester átírja a saját adatait; a mester az
adatlapja adatait is (szakma, képzettség, bemutatkozás, hol dolgozik, elérhető-e)."""

import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import Role, User
from listings.geo import CITIES
from listings.models import Category
from listings.tests.test_sprint1 import make_master, make_user

MEDIA = tempfile.mkdtemp()


def png(size=(1200, 800), name="arc.png"):
    out = BytesIO()
    Image.new("RGB", size, "red").save(out, "PNG")
    return SimpleUploadedFile(name, out.getvalue(), "image/png")


def account_data(user, **changes):
    data = {"name": user.name, "phone": user.phone, "email": user.email, "location_text": user.location_text,
            "current_password": ""}
    return {**data, **changes}


def master_data(user, **changes):
    profile = user.master_profile
    data = {
        "mester-professions": [c.pk for c in profile.professions.all()], "mester-service_area": profile.service_area,
        "mester-contact": profile.contact, "mester-is_available": "on" if profile.is_available else "",
        "mester-qualification": profile.qualification, "mester-bio": profile.bio,
    }
    return {**data, **{f"mester-{key}": value for key, value in changes.items()}}


@override_settings(MEDIA_ROOT=MEDIA)
class UserProfileTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = make_user("anna@example.com")
        self.client.force_login(self.user)
        self.url = reverse("listings:profile")

    def post(self, **changes):
        return self.client.post(self.url, account_data(self.user, **changes))

    def test_page_shows_own_data_and_no_master_part(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Saját profil")
        self.assertContains(response, 'value="anna@example.com"')
        self.assertNotContains(response, "Mester adatlap")

    def test_saves_name_phone_and_address_and_says_so(self):
        response = self.client.post(self.url, account_data(
            self.user, name="Kiss Anna", phone="064/123-4567", location_text="Szabadka"), follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, "A profilod elmentve.")
        self.user.refresh_from_db()
        self.assertEqual((self.user.name, self.user.phone), ("Kiss Anna", "+381641234567"))
        self.assertEqual((self.user.latitude, self.user.longitude), CITIES["Szabadka"])

    def test_new_name_shows_everywhere(self):
        self.post(name="Kiss Anna")
        self.assertContains(self.client.get(reverse("listings:my_ads")), "<b>Kiss Anna</b>")

    def test_invalid_data_says_what_is_wrong_and_saves_nothing(self):
        response = self.post(name="", phone="abc")
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Nem sikerült menteni", status_code=400)
        self.assertContains(response, "Érvényes telefonszámot adj meg", status_code=400)
        self.assertIn("name", response.context["account_form"].errors)
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, "anna")

    def test_refused_form_does_not_change_the_sidebar(self):
        response = self.post(name="X", phone="abc")
        self.assertContains(response, "<b>anna</b>", status_code=400)

    def test_email_change_needs_the_current_password(self):
        response = self.post(email="uj@example.com")
        self.assertContains(response, "add meg a jelenlegi jelszavad", status_code=400)
        response = self.post(email="uj@example.com", current_password="rossz")
        self.assertContains(response, "A jelszó nem megfelelő.", status_code=400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "anna@example.com")
        self.assertRedirects(self.post(email="Uj@Example.com", current_password="Jelszo-12345"), self.url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "uj@example.com")

    def test_email_of_another_account_is_refused(self):
        make_user("bela@example.com")
        response = self.post(email="BELA@example.com", current_password="Jelszo-12345")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.context["account_form"].errors)

    def test_clearing_the_address_clears_the_coordinates(self):
        self.post(location_text="Szabadka")
        self.post(location_text="")
        self.user.refresh_from_db()
        self.assertEqual((self.user.location_text, self.user.latitude, self.user.longitude), ("", None, None))

    def test_unknown_address_is_an_error(self):
        response = self.post(location_text="Nincsilyenfalu 12345")
        self.assertIn("location_text", response.context["account_form"].errors)

    def test_avatar_upload_is_shrunk_and_shown_in_the_sidebar(self):
        response = self.client.post(self.url, {**account_data(self.user), "avatar": png()})
        self.assertRedirects(response, self.url)
        self.user.refresh_from_db()
        self.assertTrue(self.user.avatar.name.endswith(".jpg"))
        with Image.open(self.user.avatar.path) as image:
            self.assertEqual(max(image.size), 512)
        self.assertContains(self.client.get(self.url), f'src="{self.user.avatar.url}"', count=2)

    def test_replacing_the_avatar_removes_the_old_file(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {**account_data(self.user), "avatar": png(name="a.png")})
        self.user.refresh_from_db()
        old = self.user.avatar
        storage, old_name = old.storage, old.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {**account_data(self.user), "avatar": png(name="b.png")})
        self.assertFalse(storage.exists(old_name))

    def test_not_an_image_is_refused(self):
        fake = SimpleUploadedFile("arc.png", b"nem kep", "image/png")
        response = self.client.post(self.url, {**account_data(self.user), "avatar": fake})
        self.assertIn("avatar", response.context["account_form"].errors)

    def test_login_needed_and_company_or_support_forbidden(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(make_user("help@example.com", Role.SUPPORT))
        self.assertEqual(self.client.get(self.url).status_code, 403)


@override_settings(MEDIA_ROOT=MEDIA)
class MasterProfileEditTests(TestCase):
    def setUp(self):
        self.master = make_master("bela@example.com")
        self.client.force_login(self.master)
        self.url = reverse("listings:profile")

    def post(self, account=None, **master_changes):
        return self.client.post(self.url, {**account_data(self.master, **(account or {})),
                                           **master_data(self.master, **master_changes)})

    def test_master_part_is_on_the_page(self):
        response = self.client.get(self.url)
        for text in ("Mester adatlap", "Képzettség", "Bemutatkozás", "Most elérhető vagyok", 'name="mester-professions"'):
            self.assertContains(response, text)

    def test_master_saves_card_data_and_account_data_together(self):
        painter = Category.objects.get(name="Festő")
        response = self.post(account={"name": "Nagy Béla"}, qualification="Okleveles festő", bio="20 éve festek.",
                             professions=[painter.pk], service_area="Palics", is_available="")
        self.assertRedirects(response, self.url)
        self.master.refresh_from_db()
        profile = self.master.master_profile
        profile.refresh_from_db()
        self.assertEqual(self.master.name, "Nagy Béla")
        self.assertEqual((profile.qualification, profile.bio, profile.service_area), ("Okleveles festő", "20 éve festek.", "Palics"))
        self.assertEqual(list(profile.professions.all()), [painter])
        self.assertFalse(profile.is_available)

    def test_error_in_master_part_saves_nothing(self):
        response = self.post(account={"name": "Nagy Béla"}, professions=[])
        self.assertEqual(response.status_code, 400)
        self.assertIn("professions", response.context["master_form"].errors)
        self.master.refresh_from_db()
        self.assertEqual(self.master.name, "bela")

    def test_too_long_introduction_is_refused(self):
        response = self.post(bio="x" * 1001)
        self.assertIn("bio", response.context["master_form"].errors)

    def test_basic_data_page_keeps_the_new_fields(self):
        profile = self.master.master_profile
        profile.qualification, profile.bio = "Mester", "Bemutatkozás"
        profile.save()
        url = reverse("listings:master_profile")
        self.assertContains(self.client.get(url), "Bemutatkozás")
        self.client.post(url, {"service_area": "Szabadka", "contact": "+381 60 000 000", "is_available": "on",
                               "professions": [c.pk for c in profile.professions.all()],
                               "qualification": "Mester", "bio": "Bemutatkozás"})
        profile.refresh_from_db()
        self.assertEqual((profile.qualification, profile.bio), ("Mester", "Bemutatkozás"))

    def test_sidebar_links_to_the_profile(self):
        self.assertContains(self.client.get(reverse("listings:my_jobs")), reverse("listings:profile"))


class ProfileSerbianTests(TestCase):
    def test_profile_page_in_serbian(self):
        from django.conf import settings
        from django.utils import translation
        self.addCleanup(translation.activate, settings.LANGUAGE_CODE)
        self.client.force_login(make_master("bela@example.com"))
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"
        response = self.client.get(reverse("listings:profile"))
        for text in ("Moj profil", "Profil majstora", "Kvalifikacija", "Predstavljanje", "Trenutna lozinka"):
            self.assertContains(response, text)
        self.assertNotContains(response, "Saját profil")


class AccountUserModelTests(TestCase):
    def test_avatar_url_is_empty_without_picture(self):
        self.assertEqual(User(email="x@example.com").avatar_url, "")
