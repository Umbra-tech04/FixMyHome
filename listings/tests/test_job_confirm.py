"""Mindkét fél igazolja, hogy kész a munka (US-4, #87): a mester (legalább egy fotó után) és a hirdető is rányom a
„Kész” gombra, bármelyik sorrendben. Egy igazolás nem zár le, a második lezárja a munkát és a hirdetést; az első
után a másik fél e-mailt kap; a dupla kattintás nem okoz hibát és nem küld újabb levelet."""

import shutil
import tempfile

from django.conf import settings
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from accounts.models import Role
from listings.models import Ad, Job, JobPhoto
from listings.tests.test_references import picture
from listings.tests.test_sprint1 import make_ad, make_master, make_user

MEDIA = tempfile.mkdtemp()


def finish_job(job):
    """Test shortcut for a done job: both sides have confirmed, the job and its ad are closed (what the second
    Job.confirm does, without the photo it needs)."""
    now = timezone.now()
    Job.objects.filter(pk=job.pk).update(status=Job.Status.DONE, closed_at=now, customer_confirmed_at=now,
                                         master_confirmed_at=now)
    Ad.objects.filter(pk=job.ad_id).update(status=Ad.Status.DONE)
    job.refresh_from_db()
    return job


@override_settings(MEDIA_ROOT=MEDIA)
class JobConfirmTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.ad = make_ad(self.owner)
        self.ad.choose(self.master)
        self.job = Job.objects.get(ad=self.ad)
        self.job.start()
        self.url = reverse("listings:job_confirm", args=[self.job.pk])
        self.ad_url = reverse("listings:ad_detail", args=[self.ad.pk])

    def add_photo(self):
        JobPhoto.objects.create(job=self.job, image=picture())

    def fresh(self):
        return Job.objects.select_related("ad").get(pk=self.job.pk)

    def press(self, user, **data):
        self.client.force_login(user)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, data)


class JobConfirmModelTests(JobConfirmTestCase):
    def test_one_confirmation_does_not_close(self):
        self.assertEqual(self.fresh().confirm(self.owner), Job.CONFIRMED)
        job = self.fresh()
        self.assertEqual(job.status, Job.Status.IN_PROGRESS)
        self.assertIsNotNone(job.customer_confirmed_at)
        self.assertIsNone(job.master_confirmed_at)
        self.assertIsNone(job.closed_at)
        self.assertEqual(job.ad.status, Ad.Status.IN_PROGRESS)
        self.assertEqual(job.confirmation_label, "Felhasználó igazolta")

    def test_both_confirmations_close_the_job_and_the_ad_in_either_order(self):
        self.add_photo()
        self.assertEqual(self.fresh().confirm(self.master), Job.CONFIRMED)
        self.assertEqual(self.fresh().confirmation_label, "Mester igazolta")
        self.assertEqual(self.fresh().confirm(self.owner), Job.CLOSED)
        job = self.fresh()
        self.assertEqual(job.status, Job.Status.DONE)
        self.assertIsNotNone(job.closed_at)
        self.assertEqual(job.closed_at, job.customer_confirmed_at)  # the second confirmation closed it
        self.assertEqual(job.ad.status, Ad.Status.DONE)
        self.assertEqual(job.confirmation_label, "Lezárva")

    def test_confirming_twice_changes_nothing(self):
        job = self.fresh()
        job.confirm(self.owner)
        confirmed_at = self.fresh().customer_confirmed_at
        self.assertEqual(job.confirm(self.owner), Job.ALREADY)
        self.assertEqual(self.fresh().confirm(self.owner), Job.ALREADY)
        self.assertEqual(self.fresh().customer_confirmed_at, confirmed_at)
        # And on a closed job too: no error, the closing time stays.
        self.add_photo()
        self.fresh().confirm(self.master)
        closed_at = self.fresh().closed_at
        self.assertEqual(self.fresh().confirm(self.master), Job.ALREADY)
        self.assertEqual(self.fresh().confirm(self.owner), Job.ALREADY)
        self.assertEqual(self.fresh().closed_at, closed_at)

    def test_a_stale_object_does_not_confirm_a_side_twice(self):
        # Two requests read the job before either saved: the second one is a no-op, it does not close the job.
        first, second = self.fresh(), self.fresh()
        self.assertEqual(first.confirm(self.owner), Job.CONFIRMED)
        self.assertEqual(second.confirm(self.owner), Job.ALREADY)
        self.assertEqual(self.fresh().status, Job.Status.IN_PROGRESS)

    def test_master_needs_a_photo_first(self):
        with self.assertRaisesMessage(ValidationError, "tölts fel legalább egy fotót"):
            self.fresh().confirm(self.master)
        self.assertIsNone(self.fresh().master_confirmed_at)

    def test_master_cannot_confirm_a_job_not_started(self):
        Job.objects.filter(pk=self.job.pk).update(status=Job.Status.ASSIGNED)
        with self.assertRaises(ValidationError):
            self.fresh().confirm(self.master)

    def test_owner_may_confirm_before_the_master_started(self):
        Job.objects.filter(pk=self.job.pk).update(status=Job.Status.ASSIGNED)
        self.assertEqual(self.fresh().confirm(self.owner), Job.CONFIRMED)
        self.assertEqual(self.fresh().status, Job.Status.ASSIGNED)

    def test_disputed_job_cannot_be_confirmed(self):
        self.job.dispute()
        with self.assertRaisesMessage(ValidationError, "vitatott"):
            self.fresh().confirm(self.owner)

    def test_outsiders_cannot_confirm(self):
        for user in (make_master("cili@example.com"), make_user("dora@example.com")):
            with self.assertRaises(PermissionDenied):
                self.fresh().confirm(user)

    def test_the_owner_alone_cannot_close_an_ad_with_a_job(self):
        with self.assertRaisesMessage(ValidationError, "Kész"):
            Ad.objects.get(pk=self.ad.pk).close()
        self.assertEqual(self.fresh().status, Job.Status.IN_PROGRESS)


class JobConfirmViewTests(JobConfirmTestCase):
    def test_one_press_does_not_close_and_tells_the_other_side(self):
        response = self.press(self.owner)
        self.assertRedirects(response, self.ad_url, fetch_redirect_response=False)
        job = self.fresh()
        self.assertEqual((job.status, job.ad.status), (Job.Status.IN_PROGRESS, Ad.Status.IN_PROGRESS))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.master.email])
        self.assertIn("Csöpög a csap", mail.outbox[0].subject)
        self.assertIn(f"http://testserver{self.ad_url}#igazolas", mail.outbox[0].body)

    def test_two_presses_close_the_job_and_email_only_once(self):
        self.add_photo()
        self.press(self.master)
        self.assertEqual(mail.outbox[-1].to, [self.owner.email])
        response = self.press(self.owner)
        job = self.fresh()
        self.assertEqual(job.status, Job.Status.DONE)
        self.assertIsNotNone(job.closed_at)
        self.assertEqual(job.ad.status, Ad.Status.DONE)
        self.assertEqual(len(mail.outbox), 1)  # the second press closes, it does not ask anybody
        self.assertContains(self.client.get(response.url), "a munka lezárva")

    def test_double_press_is_no_error_and_sends_one_email(self):
        self.press(self.owner)
        response = self.press(self.owner)
        self.assertRedirects(response, self.ad_url, fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(self.client.get(self.ad_url), "már igazoltad")
        self.assertEqual(self.fresh().status, Job.Status.IN_PROGRESS)

    def test_master_without_photo_gets_a_clear_message(self):
        response = self.press(self.master)
        self.assertRedirects(response, self.ad_url + "#fotok", fetch_redirect_response=False)
        self.assertContains(self.client.get(self.ad_url), "tölts fel legalább egy fotót")
        self.assertIsNone(self.fresh().master_confirmed_at)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_is_in_the_recipients_language(self):
        self.master.language = "sr-latn"
        self.master.save(update_fields=["language"])
        self.press(self.owner)
        self.assertIn("Zdravo", mail.outbox[0].body)

    def test_no_email_to_an_inactive_account(self):
        self.master.is_active = False
        self.master.save(update_fields=["is_active"])
        self.press(self.owner)
        self.assertEqual(len(mail.outbox), 0)
        self.assertIsNotNone(self.fresh().customer_confirmed_at)

    def test_outsiders_are_forbidden(self):
        for user in (make_master("cili@example.com"), make_user("dora@example.com"),
                     make_user("tamas@example.com", Role.SUPPORT)):
            self.assertEqual(self.press(user).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(self.url).status_code, 302)  # to the login page
        job = self.fresh()
        self.assertIsNone(job.customer_confirmed_at)
        self.assertIsNone(job.master_confirmed_at)

    def test_get_is_not_allowed(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertIsNone(self.fresh().customer_confirmed_at)

    def test_csrf_token_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.url).status_code, 403)
        self.assertIsNone(self.fresh().customer_confirmed_at)

    def test_next_must_be_a_local_url(self):
        my_jobs = reverse("listings:my_jobs")
        self.add_photo()
        self.assertRedirects(self.press(self.master, next=my_jobs), my_jobs, fetch_redirect_response=False)
        self.assertRedirects(self.press(self.owner, next="https://evil.example.com/"), self.ad_url,
                             fetch_redirect_response=False)


class JobConfirmPageTests(JobConfirmTestCase):
    def test_both_sides_see_the_button_and_the_state(self):
        for user in (self.owner, self.master):
            self.client.force_login(user)
            response = self.client.get(self.ad_url)
            self.assertContains(response, self.url)
            self.assertContains(response, "A munka igazolása")
        self.client.force_login(make_master("cili@example.com"))
        self.assertNotContains(self.client.get(self.ad_url), self.url)

    def test_master_sees_the_photo_hint_until_there_is_a_photo(self):
        self.client.force_login(self.master)
        self.assertContains(self.client.get(self.ad_url), "tölts fel legalább egy fotót")
        self.add_photo()
        self.assertNotContains(self.client.get(self.ad_url), "tölts fel legalább egy fotót")

    def test_state_after_one_side_and_the_button_disappears_for_it(self):
        self.press(self.owner)
        response = self.client.get(self.ad_url)
        self.assertContains(response, "Felhasználó igazolta")
        self.assertNotContains(response, self.url)
        self.client.force_login(self.master)
        response = self.client.get(reverse("listings:my_jobs"))
        self.assertContains(response, "Felhasználó igazolta")
        self.assertContains(response, self.url)  # the master's "Kész" on Munkáim

    def test_master_confirmed_state_and_closed_state(self):
        self.add_photo()
        self.press(self.master)
        self.assertContains(self.client.get(reverse("listings:my_jobs")), "Mester igazolta")
        self.assertNotContains(self.client.get(reverse("listings:my_jobs")), self.url)
        self.press(self.owner)
        response = self.client.get(self.ad_url)
        self.assertContains(response, "Lezárva")
        self.assertNotContains(response, self.url)

    def test_owner_has_no_one_sided_close_button_for_a_job(self):
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(self.ad_url), 'name="status" value="done"')
        self.client.post(reverse("listings:ad_set_status", args=[self.ad.pk]), {"status": "done"})
        self.assertEqual(self.fresh().ad.status, Ad.Status.IN_PROGRESS)

    def test_serbian_page(self):
        self.addCleanup(translation.activate, settings.LANGUAGE_CODE)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"
        self.press(self.owner)
        response = self.client.get(self.ad_url)
        self.assertContains(response, "Potvrda završenog posla")
        self.assertContains(response, "Korisnik je potvrdio")
