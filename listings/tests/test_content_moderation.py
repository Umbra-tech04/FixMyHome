"""Moderálás az új tartalmakra is (US-12, #88): az értékelést, a szolgáltatást, a profilképet, a referenciaképet és a
kész munka fotóit is jelenteni lehet (ugyanazt csak egyszer), a jelentés az ügyfélszolgálat listájába kerül, és az
ügyfélszolgálat indoklással törölheti: a törlés a naplóba kerül, a szerző e-mailt kap, a törölt értékelés nem számít
bele az átlagba."""

import shutil
import tempfile

from django.core import mail
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from accounts.models import Role, User
from listings import ratings
from listings.models import (
    Ad, AdImage, Category, DeletionLog, Job, JobPhoto, Rating, ReferenceImage, Report, ServiceListing,
)
from listings.tests.test_ratings import done_job, rate
from listings.tests.test_references import picture
from listings.tests.test_reports import GIF
from listings.tests.test_sprint1 import make_ad, make_master, make_user

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class ContentModerationTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.master.avatar.save("bela.jpg", ContentFile(GIF), save=True)
        self.reporter = make_user("cecil@example.com")
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.job = done_job(self.owner, self.master)
        self.rating = rate(self.job, 1, "Csúnya szavak.")
        self.photo = JobPhoto.objects.create(job=self.job, image=picture())
        self.reference = ReferenceImage.objects.create(master=self.master, image=picture(), caption="Fürdőszoba")
        self.service = ServiceListing.objects.create(
            master=self.master, title="Csapcsere", description="Gyorsan.", category=Category.objects.get(name="Vízszerelő"),
            service_area="Szabadka", price_amount=3000, price_unit="hour",
        )
        # kind slug -> (object, Report field, author)
        self.items = {
            "ertekeles": (self.rating, "rating", self.owner),
            "szolgaltatas": (self.service, "service", self.master),
            "profilkep": (self.master, "avatar_user", self.master),
            "referenciakep": (self.reference, "reference", self.master),
            "munkafoto": (self.photo, "job_photo", self.master),
        }

    @staticmethod
    def report_url(kind, pk):
        return reverse("listings:report_content", args=[kind, pk])

    @staticmethod
    def moderate_url(kind, pk):
        return reverse("listings:moderate_content", args=[kind, pk])


class ReportContentTests(ContentModerationTestCase):
    def test_every_new_kind_can_be_reported_once(self):
        self.client.force_login(self.reporter)
        for kind, (obj, field, __) in self.items.items():
            with self.subTest(kind=kind):
                url = self.report_url(kind, obj.pk)
                self.assertContains(self.client.get(url), 'name="reason"')
                response = self.client.post(url, {"reason": Report.Reason.OFFENSIVE})
                self.assertEqual(response.status_code, 302)
                report = Report.objects.get(**{field: obj})
                self.assertEqual((report.reporter, report.target), (self.reporter, obj))
                self.assertIsNone(report.ad)
                # Ugyanazt másodszor nem: a jelentés nem duplázódik, a felhasználó üzenetet kap.
                response = self.client.post(url, {"reason": Report.Reason.SPAM}, follow=True)
                self.assertContains(response, "Ezt már jelentetted")
                self.assertEqual(Report.objects.filter(**{field: obj}).count(), 1)
                self.assertContains(self.client.get(url), "Ezt már jelentetted")

    def test_database_rejects_duplicates_and_reports_without_exactly_one_target(self):
        Report.objects.create(reporter=self.reporter, rating=self.rating, reason=Report.Reason.OTHER)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.create(reporter=self.reporter, rating=self.rating, reason=Report.Reason.SPAM)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.create(reporter=self.reporter, reason=Report.Reason.SPAM)  # nothing
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.create(reporter=self.reporter, service=self.service, reference=self.reference,
                                  reason=Report.Reason.SPAM)  # two things
        ad_image = AdImage.objects.create(ad=self.job.ad, image=picture())
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.create(reporter=self.reporter, image=ad_image, reason=Report.Reason.SPAM)  # image without ad
        # Another reporter may report the same thing.
        Report.objects.create(reporter=make_user("dora@example.com"), rating=self.rating, reason=Report.Reason.OTHER)

    def test_reason_is_required_and_next_goes_back(self):
        self.client.force_login(self.reporter)
        url = self.report_url("referenciakep", self.reference.pk)
        self.assertEqual(self.client.post(url, {"reason": ""}).status_code, 400)
        self.assertEqual(self.client.post(url, {"reason": "nincs-ilyen"}).status_code, 400)
        self.assertFalse(Report.objects.exists())
        back = reverse("listings:master_detail", args=[self.master.pk])
        self.assertRedirects(self.client.post(url, {"reason": "spam", "next": back}), back)
        # Outside link: back to where the picture is seen.
        Report.objects.all().delete()
        response = self.client.post(url, {"reason": "spam", "next": "https://evil.example.com/"})
        self.assertRedirects(response, back)

    def test_author_and_support_cannot_report(self):
        for kind, (obj, __, author) in self.items.items():
            for user in (author, self.support):
                with self.subTest(kind=kind, user=user.email):
                    self.client.force_login(user)
                    url = self.report_url(kind, obj.pk)
                    self.assertEqual(self.client.get(url).status_code, 403)
                    self.assertEqual(self.client.post(url, {"reason": "spam"}).status_code, 403)
        self.assertFalse(Report.objects.exists())

    def test_anonymous_must_log_in_and_unknown_kind_is_404(self):
        url = self.report_url("ertekeles", self.rating.pk)
        self.assertRedirects(self.client.post(url, {"reason": "spam"}), f"{reverse('login')}?next={url}")
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.get(self.report_url("hirdetes", self.job.ad.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.report_url("ertekeles", 999)).status_code, 404)
        self.assertFalse(Report.objects.exists())

    def test_job_photos_only_where_they_are_seen(self):
        """US-4: an unfinished job's photos are seen by the ad's owner and the job's master only."""
        other_owner = make_user("dora@example.com")
        ad = make_ad(other_owner, status=Ad.Status.IN_PROGRESS)
        job = Job.objects.create(ad=ad, master=self.master, status=Job.Status.IN_PROGRESS)
        photo = JobPhoto.objects.create(job=job, image=picture())
        url = self.report_url("munkafoto", photo.pk)
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.post(url, {"reason": "spam"}).status_code, 403)
        self.client.force_login(other_owner)
        self.assertEqual(self.client.post(url, {"reason": "spam"}).status_code, 302)
        self.assertTrue(Report.objects.filter(job_photo=photo, reporter=other_owner).exists())

    def test_paused_service_and_customer_picture_cannot_be_reported(self):
        self.service.is_active = False
        self.service.save(update_fields=["is_active"])
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.post(self.report_url("szolgaltatas", self.service.pk), {"reason": "spam"}).status_code, 403)
        self.owner.avatar.save("anna.jpg", ContentFile(GIF), save=True)
        self.assertEqual(self.client.post(self.report_url("profilkep", self.owner.pk), {"reason": "spam"}).status_code, 403)
        # A master the services list does not show to other masters.
        self.service.is_active = True
        self.service.save(update_fields=["is_active"])
        self.client.force_login(make_master("dani@example.com"))
        self.assertEqual(self.client.post(self.report_url("szolgaltatas", self.service.pk), {"reason": "spam"}).status_code, 403)

    def test_report_buttons_on_the_pages(self):
        detail = reverse("listings:master_detail", args=[self.master.pk])
        self.client.force_login(self.reporter)
        page = self.client.get(detail).content.decode()
        for kind in ("ertekeles", "profilkep", "referenciakep", "munkafoto"):
            obj = self.items[kind][0]
            self.assertIn(self.report_url(kind, obj.pk), page, kind)
        # The master sees no button on his own pictures, but may report a rating about him.
        self.client.force_login(self.master)
        page = self.client.get(detail).content.decode()
        self.assertIn(self.report_url("ertekeles", self.rating.pk), page)
        for kind in ("profilkep", "referenciakep", "munkafoto"):
            self.assertNotIn(self.report_url(kind, self.items[kind][0].pk), page)
        # The owner who wrote the rating does not get a button on it; on the job photos of the ad page they do.
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(detail), self.report_url("ertekeles", self.rating.pk))
        self.assertContains(self.client.get(reverse("listings:ad_detail", args=[self.job.ad_id])),
                            self.report_url("munkafoto", self.photo.pk))
        # The support gets delete links instead.
        self.client.force_login(self.support)
        response = self.client.get(detail)
        self.assertContains(response, self.moderate_url("ertekeles", self.rating.pk))
        self.assertNotContains(response, reverse("listings:report_content", args=["ertekeles", self.rating.pk]))

    def test_service_report_button_on_the_nearby_masters_page(self):
        self.client.force_login(self.reporter)
        session = self.client.session
        session["location"] = {"lat": 46.1003, "lng": 19.6656, "text": "Szabadka"}
        session.save()
        self.assertContains(self.client.get(reverse("listings:nearby_masters")),
                            self.report_url("szolgaltatas", self.service.pk))


class ReportListTests(ContentModerationTestCase):
    def test_new_reports_are_in_the_list_with_a_link_to_handle_them(self):
        for kind, (obj, field, __) in self.items.items():
            Report.objects.create(reporter=self.reporter, reason=Report.Reason.OFFENSIVE, **{field: obj})
        ad_report = Report.objects.create(reporter=self.reporter, ad=make_ad(self.owner), reason=Report.Reason.SPAM)
        self.client.force_login(self.support)
        with self.assertNumQueries(3):  # session, user, the reports with their content
            response = self.client.get(reverse("listings:report_list"))
        for kind, (obj, __, __) in self.items.items():
            self.assertContains(response, self.moderate_url(kind, obj.pk))
        self.assertContains(response, "Jelentett értékelés")
        self.assertContains(response, "Csapcsere")
        self.assertContains(response, f"{reverse('listings:ad_detail', args=[ad_report.ad_id])}?torles=ad#moderalas")

    def test_moderation_page_shows_the_content_and_its_reports(self):
        Report.objects.create(reporter=self.reporter, rating=self.rating, reason=Report.Reason.OFFENSIVE)
        self.client.force_login(self.support)
        response = self.client.get(self.moderate_url("ertekeles", self.rating.pk))
        self.assertContains(response, "Csúnya szavak.")
        self.assertContains(response, "cecil@example.com")
        self.assertContains(response, 'name="reason"')


class ModerateContentTests(ContentModerationTestCase):
    def test_support_deletes_each_kind_with_log_and_email(self):
        self.client.force_login(self.support)
        for kind, (obj, field, author) in self.items.items():
            with self.subTest(kind=kind):
                Report.objects.create(reporter=self.reporter, reason=Report.Reason.OFFENSIVE, **{field: obj})
                mail.outbox.clear()
                before = DeletionLog.objects.count()
                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.post(self.moderate_url(kind, obj.pk), {"reason": f"Sértő ({kind})."})
                self.assertRedirects(response, reverse("listings:report_list"))
                # Logged: the content and its report, with the reason and who deleted it.
                entries = DeletionLog.objects.all()[: DeletionLog.objects.count() - before]
                self.assertEqual(len(entries), 2)
                self.assertEqual({entry.reason for entry in entries}, {f"Sértő ({kind})."})
                self.assertEqual({entry.deleted_by for entry in entries}, {self.support})
                self.assertFalse(Report.objects.filter(**{field: obj.pk}).exists())
                # The author learns about it.
                self.assertEqual(len(mail.outbox), 1)
                self.assertEqual(mail.outbox[0].to, [author.email])
                self.assertIn(f"Sértő ({kind}).", mail.outbox[0].body)
        self.assertFalse(Rating.objects.exists())
        self.assertFalse(ServiceListing.objects.exists())
        self.assertFalse(ReferenceImage.objects.exists())
        self.assertFalse(JobPhoto.objects.exists())
        # The profile picture goes, the account stays.
        self.master.refresh_from_db()
        self.assertFalse(self.master.avatar)
        self.assertTrue(self.master.is_active)
        entry = DeletionLog.objects.get(object_type="profilkép")
        self.assertEqual(entry.object_id, self.master.pk)
        self.assertIn("avatars/bela", entry.object_repr)
        # Nothing left to delete: the link is a 404.
        self.assertEqual(self.client.get(self.moderate_url("profilkep", self.master.pk)).status_code, 404)

    def test_the_log_page_shows_the_deletions(self):
        self.client.force_login(self.support)
        self.client.post(self.moderate_url("referenciakep", self.reference.pk), {"reason": "Nem a saját munkája."})
        response = self.client.get(reverse("listings:deletion_log"))
        self.assertContains(response, "Nem a saját munkája.")
        self.assertContains(response, "referenciakép #")

    def test_email_is_in_the_authors_language(self):
        User.objects.filter(pk=self.master.pk).update(language="sr-latn")
        self.client.force_login(self.support)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.moderate_url("szolgaltatas", self.service.pk), {"reason": "Reklám."})
        with translation.override("sr-latn"):
            expected = str(ServiceListing._meta.verbose_name)
        self.assertIn(expected, mail.outbox[0].body)
        self.assertNotIn("Szia", mail.outbox[0].body)

    def test_no_email_to_an_inactive_author(self):
        User.objects.filter(pk=self.owner.pk).update(is_active=False)
        self.client.force_login(self.support)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.moderate_url("ertekeles", self.rating.pk), {"reason": "Sértő."})
        self.assertFalse(Rating.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_reason_is_required(self):
        self.client.force_login(self.support)
        response = self.client.post(self.moderate_url("ertekeles", self.rating.pk), {"reason": "   "})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Rating.objects.exists())
        self.assertFalse(DeletionLog.objects.exists())

    def test_only_the_support_can_delete(self):
        for user in (self.owner, self.master, self.reporter):
            self.client.force_login(user)
            for kind, (obj, __, __) in self.items.items():
                with self.subTest(user=user.email, kind=kind):
                    url = self.moderate_url(kind, obj.pk)
                    self.assertEqual(self.client.get(url).status_code, 403)
                    self.assertEqual(self.client.post(url, {"reason": "Csak úgy."}).status_code, 403)
        self.client.logout()
        url = self.moderate_url("ertekeles", self.rating.pk)
        self.assertRedirects(self.client.post(url, {"reason": "x"}), f"{reverse('login')}?next={url}")
        self.assertTrue(Rating.objects.exists())
        self.master.refresh_from_db()
        self.assertTrue(self.master.avatar)
        self.assertFalse(DeletionLog.objects.exists())

    def test_deleted_rating_is_not_in_the_average(self):
        second = done_job(self.owner, self.master, "Mosogató")
        rate(second, 5)
        self.assertEqual(ratings.summary(self.master), ratings.RatingSummary(3, 2))
        self.client.force_login(self.support)
        self.client.post(self.moderate_url("ertekeles", self.rating.pk), {"reason": "Sértő."})
        self.assertEqual(ratings.summary(self.master), ratings.RatingSummary(5, 1))
        response = self.client.get(reverse("listings:master_detail", args=[self.master.pk]))
        self.assertEqual(response.context["rating"], ratings.RatingSummary(5, 1))
        self.assertNotContains(response, "Csúnya szavak.")


@override_settings(MEDIA_ROOT=MEDIA)
class AdModerationEmailTests(TestCase):
    """The sprint 1 flow (an ad or one of its images) now tells the author too."""

    def test_owner_gets_an_email_when_the_support_deletes_an_image(self):
        owner = make_user("anna@example.com")
        ad = make_ad(owner)
        image = AdImage.objects.create(ad=ad, image=picture())
        self.client.force_login(make_user("ugyfel@example.com", Role.SUPPORT))
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("listings:moderate", args=[ad.pk]), {"target": str(image.pk), "reason": "Sértő kép."})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [owner.email])
        self.assertIn("Csöpög a csap", mail.outbox[0].body)
        self.assertIn("Sértő kép.", mail.outbox[0].body)
