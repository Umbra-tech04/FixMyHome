from django.core import mail
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Role
from listings.models import Ad, Job
from listings.tests.test_job_confirm import finish_job
from listings.tests.test_sprint1 import make_ad, make_master, make_user
from tickets.models import Ticket
from tickets.tests.test_submit import MEDIA, png

DISPUTED = Job.Status.DISPUTED


def complain_url(ad):
    return reverse("tickets:complain", args=[ad.pk])


class JobDisputeModelTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.ad.choose(make_master("bela@example.com"))
        self.job = self.ad.job

    def test_an_assigned_or_started_job_can_be_disputed(self):
        self.assertTrue(self.job.can_complain)
        self.job.start()
        self.assertTrue(self.job.can_complain)
        self.job.dispute()
        self.job.refresh_from_db()
        self.assertEqual((self.job.status, self.job.get_status_display()), (DISPUTED, "Vitatott"))
        self.assertFalse(self.job.can_complain)

    def test_a_done_job_cannot_be_disputed(self):
        finish_job(self.job)
        self.job.refresh_from_db()
        self.assertFalse(self.job.can_complain)
        with self.assertRaises(ValidationError):
            self.job.dispute()

    def test_a_disputed_job_cannot_be_closed_or_started(self):
        self.job.dispute()
        with self.assertRaises(ValidationError):
            Ad.objects.get(pk=self.ad.pk).close()
        self.ad.refresh_from_db()
        self.job.refresh_from_db()
        self.assertEqual((self.ad.status, self.job.status), (Ad.Status.IN_PROGRESS, DISPUTED))
        with self.assertRaises(ValidationError):
            self.job.start()

    def test_the_database_accepts_the_new_state_only_without_closed_at(self):
        Job.objects.filter(pk=self.job.pk).update(status=DISPUTED)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Job.objects.filter(pk=self.job.pk).update(closed_at=self.job.created_at)


@override_settings(MEDIA_ROOT=MEDIA)
class ComplaintViewTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.ad = make_ad(self.owner)
        self.ad.choose(self.master)
        self.client.force_login(self.owner)

    def complain(self, **data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(complain_url(self.ad), {"description": "A csap még mindig csöpög.", **data})

    def test_the_ad_page_has_the_button(self):
        response = self.client.get(reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertContains(response, f'href="{complain_url(self.ad)}"')
        self.assertContains(response, "Probléma van")
        self.assertContains(self.client.get(complain_url(self.ad)), 'name="description"')

    def test_a_complaint_becomes_a_ticket_and_disputes_the_job(self):
        response = self.complain(image=png())
        self.assertRedirects(response, reverse("listings:ad_detail", args=[self.ad.pk]), fetch_redirect_response=False)
        ticket = Ticket.objects.get()
        self.assertEqual((ticket.author, ticket.job, ticket.status), (self.owner, self.ad.job, Ticket.Status.NEW))
        self.assertEqual(ticket.subject, "Panasz: Csöpög a csap")
        self.assertEqual(ticket.description, "A csap még mindig csöpög.")
        self.assertTrue(ticket.image)
        self.ad.job.refresh_from_db()
        self.assertEqual(self.ad.job.status, DISPUTED)

    def test_the_master_gets_an_email(self):
        self.complain()
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["bela@example.com"])
        self.assertIn("Csöpög a csap", message.subject)
        self.assertIn("A csap még mindig csöpög.", message.body)
        self.assertIn(reverse("listings:ad_detail", args=[self.ad.pk]), message.body)

    def test_no_email_to_an_inactive_master(self):
        self.master.is_active = False
        self.master.save()
        self.complain()
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(Ticket.objects.exists())

    def test_after_the_complaint_the_job_cannot_be_closed(self):
        self.complain()
        page = self.client.get(reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertContains(page, "Panaszt tettél erre a munkára")
        self.assertContains(page, reverse("tickets:ticket_detail", args=[Ticket.objects.get().pk]))
        self.assertNotContains(page, 'name="status" value="done"')
        self.assertNotContains(page, f'href="{complain_url(self.ad)}"')
        self.client.post(reverse("listings:ad_set_status", args=[self.ad.pk]), {"status": "done"})
        self.ad.refresh_from_db()
        self.assertEqual(self.ad.status, Ad.Status.IN_PROGRESS)
        self.assertEqual(self.ad.job.status, DISPUTED)

    def test_a_second_complaint_is_refused(self):
        self.complain()
        self.complain()
        self.assertEqual(Ticket.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_no_complaint_on_a_done_job_or_without_a_job(self):
        finish_job(self.ad.job)
        self.assertRedirects(self.client.get(complain_url(self.ad)), reverse("listings:ad_detail", args=[self.ad.pk]))
        self.complain()
        open_ad = make_ad(self.owner)
        self.client.post(complain_url(open_ad), {"description": "x"})
        self.assertFalse(Ticket.objects.exists())

    def test_the_text_is_required(self):
        response = self.complain(description="  ")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Ticket.objects.exists())
        self.ad.job.refresh_from_db()
        self.assertEqual(self.ad.job.status, Job.Status.ASSIGNED)

    def test_only_the_owner_can_complain(self):
        for user in (make_user("dora@example.com"), self.master, make_user("ugyfel@example.com", Role.SUPPORT)):
            self.client.force_login(user)
            response = self.client.post(complain_url(self.ad), {"description": "x"})
            self.assertIn(response.status_code, (403, 404))
        self.assertFalse(Ticket.objects.exists())

    def test_the_master_sees_the_job_disputed(self):
        self.complain()
        self.client.force_login(self.master)
        self.assertContains(self.client.get(reverse("listings:my_jobs")), "Vitatott")
        self.assertContains(self.client.get(reverse("listings:ad_detail", args=[self.ad.pk])), "badge-disputed")

    def test_support_sees_the_complaint_with_its_job(self):
        self.complain()
        self.client.force_login(make_user("ugyfel@example.com", Role.SUPPORT))
        response = self.client.get(reverse("tickets:support_tickets"))
        self.assertContains(response, "Panasz: Csöpög a csap")
        self.assertContains(response, "Munka: Csöpög a csap")
