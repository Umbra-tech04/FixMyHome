"""A mester fotót tölt fel a kész munkáról (US-4, #31): legalább egy kép kötelező, a túl nagy vagy rossz típusú
fájlt nem fogadja el, a képet kicsinyíti; a hirdető látja a fotókat, és a mester adatlapján a Korábbi munkák között
is megjelennek. Csak a munka mestere tölthet fel, csak folyamatban lévő munkához."""

import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import Role
from listings.models import IMAGE_MAX_SIDE, MAX_UPLOAD_MB, Ad, Job, JobPhoto
from listings.tests.test_job_confirm import finish_job
from listings.tests.test_references import picture
from listings.tests.test_sprint1 import make_ad, make_master, make_user

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class JobPhotoTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.ad = make_ad(self.owner, status=Ad.Status.IN_PROGRESS)
        self.ad.chosen_master = self.master
        self.ad.save(update_fields=["chosen_master"])
        self.job = Job.objects.create(ad=self.ad, master=self.master, status=Job.Status.IN_PROGRESS)
        self.url = reverse("listings:job_photos", args=[self.job.pk])
        self.ad_url = reverse("listings:ad_detail", args=[self.ad.pk])
        self.client.force_login(self.master)

    def upload(self, *files):
        return self.client.post(self.url, {"photos": list(files) if files else [picture()]})

    def test_master_uploads_photos_they_are_shrunk(self):
        self.assertFalse(self.job.has_completion_photos)
        response = self.upload(picture("a.png"), picture("b.jpg", fmt="JPEG"))
        self.assertRedirects(response, self.ad_url + "#fotok", fetch_redirect_response=False)
        self.assertEqual(self.job.photos.count(), 2)
        self.assertTrue(self.job.has_completion_photos)
        for photo in self.job.photos.all():
            self.assertTrue(photo.image.name.startswith("jobs/") and photo.image.name.endswith(".jpg"))
            with Image.open(photo.image.path) as image:
                self.assertEqual(max(image.size), IMAGE_MAX_SIDE)

    def test_master_page_has_camera_input(self):
        response = self.client.get(self.ad_url)
        self.assertContains(response, 'capture="environment"')
        self.assertContains(response, 'accept="image/*"')
        self.assertContains(response, self.url)

    def test_my_jobs_links_to_the_upload(self):
        self.assertContains(self.client.get(reverse("listings:my_jobs")), self.ad_url + "#fotok")

    def test_at_least_one_photo_is_required(self):
        response = self.client.post(self.url, {})
        self.assertContains(response, "Válassz ki legalább egy képet.", status_code=400)
        self.assertFalse(JobPhoto.objects.exists())

    def test_wrong_type_is_refused(self):
        response = self.upload(SimpleUploadedFile("szamla.pdf", b"%PDF-1.4", "application/pdf"))
        self.assertContains(response, "Csak JPG, PNG, WebP vagy GIF", status_code=400)
        self.assertFalse(JobPhoto.objects.exists())

    def test_not_an_image_is_refused(self):
        response = self.upload(SimpleUploadedFile("kep.png", b"nem kep", "image/png"))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(JobPhoto.objects.exists())

    def test_too_large_file_is_refused(self):
        big = SimpleUploadedFile("nagy.png", b"0" * (MAX_UPLOAD_MB * 1024 * 1024 + 1), "image/png")
        response = self.upload(picture(), big)
        self.assertContains(response, f"legfeljebb {MAX_UPLOAD_MB} MB", status_code=400)
        self.assertFalse(JobPhoto.objects.exists())  # nothing from a refused batch

    def test_limit_on_the_number_of_photos(self):
        for __ in range(JobPhoto.MAX_COUNT - 1):
            JobPhoto.objects.create(job=self.job, image=picture(size=(10, 10)))
        response = self.upload(picture(), picture())
        self.assertEqual(response.status_code, 400)
        self.assertEqual(JobPhoto.objects.count(), JobPhoto.MAX_COUNT - 1)

    def test_only_in_progress_jobs(self):
        for status in (Job.Status.ASSIGNED, Job.Status.DONE, Job.Status.DISPUTED):
            Job.objects.filter(pk=self.job.pk).update(status=status)
            response = self.upload()
            self.assertRedirects(response, self.ad_url, fetch_redirect_response=False)
            self.assertNotContains(self.client.get(self.ad_url), self.url)
        self.assertFalse(JobPhoto.objects.exists())

    def test_other_users_cannot_upload(self):
        self.client.force_login(make_master("cili@example.com"))
        self.assertEqual(self.upload().status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.upload().status_code, 403)
        self.client.force_login(make_user("tamas@example.com", Role.SUPPORT))
        self.assertEqual(self.upload().status_code, 403)
        self.client.force_login(self.master)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertFalse(JobPhoto.objects.exists())

    def test_owner_sees_the_photos_other_master_does_not(self):
        photo = JobPhoto.objects.create(job=self.job, image=picture())
        self.client.force_login(self.owner)
        response = self.client.get(self.ad_url)
        self.assertContains(response, "A kész munka fotói")
        self.assertContains(response, photo.image.url)
        self.assertNotContains(response, self.url)  # the owner cannot upload
        self.client.force_login(make_master("cili@example.com"))
        self.assertNotContains(self.client.get(self.ad_url), photo.image.url)

    def test_owner_is_told_when_there_is_no_photo_yet(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.ad_url), "A mester még nem töltött fel fotót a kész munkáról.")

    def test_profile_shows_photos_of_done_jobs_only(self):
        photo = JobPhoto.objects.create(job=self.job, image=picture())
        profile_url = reverse("listings:master_detail", args=[self.master.pk])
        self.client.force_login(make_user("vendeg@example.com"))
        self.assertNotContains(self.client.get(profile_url), photo.image.url)  # not done yet
        finish_job(self.job)
        response = self.client.get(profile_url)
        self.assertContains(response, photo.image.url)
        self.assertContains(response, "A kész munka fotói")

    def test_deleting_the_job_removes_the_files(self):
        photo = JobPhoto.objects.create(job=self.job, image=picture())
        storage, name = photo.image.storage, photo.image.name
        with self.captureOnCommitCallbacks(execute=True):
            self.job.delete()
        self.assertFalse(storage.exists(name))
