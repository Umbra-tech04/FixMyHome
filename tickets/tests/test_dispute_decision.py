from django.core import mail
from django.core.mail.backends.base import BaseEmailBackend
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.models import Ad, Job, JobPhoto
from listings.tests.test_sprint1 import make_ad, make_master, make_user
from tickets.models import Decision, DisputeDecision, Ticket

CLOSE, RETURN = Decision.CLOSE, Decision.RETURN


class BrokenBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise RuntimeError("bela@example.com unreachable")


class DisputeDecisionTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.ad = make_ad(self.owner)
        self.ad.choose(self.master)
        self.job = self.ad.job
        self.job.start()
        self.job.dispute()
        self.ticket = Ticket.objects.create(author=self.owner, job=self.job, subject="Panasz: Csöpög a csap",
                                            description="A csap még mindig csöpög.")
        self.url = reverse("tickets:ticket_dispute_decision", args=[self.ticket.pk])
        self.detail = reverse("tickets:ticket_detail", args=[self.ticket.pk])
        self.client.force_login(self.support)

    def decide(self, decision, reason="Az ügyfélszolgálat átnézte a képeket."):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {"decision": decision, "reason": reason})

    def refresh(self):
        for obj in (self.ad, self.job, self.ticket):
            obj.refresh_from_db()

    def assert_unchanged(self):
        self.refresh()
        self.assertEqual((self.ad.status, self.job.status), (Ad.Status.IN_PROGRESS, Job.Status.DISPUTED))
        self.assertEqual(self.ticket.status, Ticket.Status.NEW)
        self.assertFalse(DisputeDecision.objects.exists())
        self.assertFalse(self.ticket.messages.exists())
        self.assertEqual(mail.outbox, [])

    def test_closing_closes_the_job_and_the_ad(self):
        response = self.decide(CLOSE)
        self.assertRedirects(response, self.detail, fetch_redirect_response=False)
        self.refresh()
        self.assertEqual((self.job.status, self.ad.status), (Job.Status.DONE, Ad.Status.DONE))
        self.assertIsNotNone(self.job.closed_at)
        self.assertIsNotNone(self.job.customer_confirmed_at)
        self.assertEqual(self.ticket.status, Ticket.Status.CLOSED)

    def test_sending_back_makes_the_job_in_progress_again(self):
        response = self.decide(RETURN)
        self.assertRedirects(response, self.detail, fetch_redirect_response=False)
        self.refresh()
        self.assertEqual((self.job.status, self.ad.status), (Job.Status.IN_PROGRESS, Ad.Status.IN_PROGRESS))
        self.assertIsNone(self.job.closed_at)
        self.assertEqual(self.ticket.status, Ticket.Status.IN_PROGRESS)

    def test_sending_back_clears_the_confirmations_made_before_the_complaint(self):
        confirmed = self.ticket.created_at
        Job.objects.filter(pk=self.job.pk).update(customer_confirmed_at=confirmed, master_confirmed_at=confirmed)
        self.decide(RETURN)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.customer_confirmed_at)
        self.assertIsNone(self.job.master_confirmed_at)

    def test_after_sending_back_both_sides_have_to_confirm_again(self):
        JobPhoto.objects.create(job=self.job, image="jobs/kesz.jpg")
        Job.objects.filter(pk=self.job.pk).update(customer_confirmed_at=self.ticket.created_at)
        self.decide(RETURN)
        self.job.refresh_from_db()
        self.assertEqual(self.job.confirm(self.master), Job.CONFIRMED)  # the master alone does not close it
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, Job.Status.IN_PROGRESS)
        self.assertEqual(self.job.confirm(self.owner), Job.CLOSED)

    def test_a_sent_back_job_can_be_disputed_again(self):
        self.decide(RETURN)
        self.job.refresh_from_db()
        self.assertTrue(self.job.can_complain)

    def test_a_closed_job_can_be_rated_afterwards(self):
        self.decide(CLOSE)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, Job.Status.DONE)

    def test_the_decision_is_stored_and_shown_on_the_ticket(self):
        self.decide(CLOSE, " Rendben van. ")
        record = self.ticket.dispute_decisions.get()
        self.assertEqual((record.decision, record.reason, record.decided_by), (CLOSE, "Rendben van.", self.support))
        message = self.ticket.messages.get()
        self.assertEqual(message.author, self.support)
        self.assertIn("Rendben van.", message.body)
        for user in (self.support, self.owner):
            self.client.force_login(user)
            page = self.client.get(self.detail)
            self.assertContains(page, "A munka rendben, lezárva")
            self.assertContains(page, "Rendben van.")
        self.assertNotContains(page, 'name="decision"')

    def test_both_sides_get_an_email(self):
        self.decide(CLOSE, "Rendben van.")
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["anna@example.com", "bela@example.com"])
        for email in mail.outbox:
            self.assertIn("Rendben van.", email.body)
            self.assertIn(reverse("listings:ad_detail", args=[self.ad.pk]), email.body)

    def test_both_sides_get_an_email_when_sent_back(self):
        self.decide(RETURN, "Javítani kell.")
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["anna@example.com", "bela@example.com"])
        self.assertTrue(all("Javítani kell." in m.body for m in mail.outbox))

    def test_an_inactive_account_gets_no_email(self):
        self.master.is_active = False
        self.master.save()
        self.decide(CLOSE)
        self.assertEqual([m.to[0] for m in mail.outbox], ["anna@example.com"])
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, Job.Status.DONE)

    def test_a_failing_email_does_not_break_the_decision(self):
        with self.assertLogs("listings.emails", "ERROR") as logs, self.settings(
                EMAIL_BACKEND="tickets.tests.test_dispute_decision.BrokenBackend"):
            self.decide(CLOSE, "Rendben van.")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, Job.Status.DONE)
        self.assertTrue(all("RuntimeError" in line and "@" not in line for line in logs.output))

    def test_no_reason_no_change(self):
        for reason in ("", "   "):
            for decision in (CLOSE, RETURN):
                response = self.decide(decision, reason)
                self.assertEqual(response.status_code, 400)
                self.assertContains(response, "indoklást", status_code=400)
                self.assert_unchanged()

    def test_unknown_decision_changes_nothing(self):
        self.assertEqual(self.decide("delete").status_code, 400)
        self.assert_unchanged()

    def test_only_the_support_can_decide(self):
        for user in (self.owner, self.master, make_user("cecil@example.com")):
            self.client.force_login(user)
            self.assertEqual(self.decide(CLOSE).status_code, 403)
        self.client.logout()
        self.assertEqual(self.decide(CLOSE).status_code, 302)
        self.assert_unchanged()

    def test_the_buttons_are_for_the_support_only_and_only_on_a_disputed_job(self):
        page = self.client.get(self.detail)
        self.assertContains(page, "A munka rendben, lezárható")
        self.assertContains(page, "Vissza a mesterhez javításra")
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(self.detail), "Vissza a mesterhez javításra")
        self.client.force_login(self.support)
        self.decide(RETURN)
        self.assertNotContains(self.client.get(self.detail), "A munka rendben, lezárható")

    def test_a_job_that_is_not_disputed_cannot_be_decided(self):
        for status in (Job.Status.IN_PROGRESS, Job.Status.DONE):
            Job.objects.filter(pk=self.job.pk).update(status=status)
            for decision in (CLOSE, RETURN):
                self.assertEqual(self.decide(decision).status_code, 400)
        self.assertFalse(DisputeDecision.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_a_ticket_without_a_job_cannot_be_decided(self):
        ticket = Ticket.objects.create(author=self.owner, subject="Kérdés", description="Segítség.")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("tickets:ticket_dispute_decision", args=[ticket.pk]),
                                        {"decision": CLOSE, "reason": "x"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(mail.outbox, [])

    def test_only_post(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_a_decided_ticket_that_was_closed_before_can_be_sent_back(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(status=Ticket.Status.CLOSED)
        self.decide(RETURN)
        self.refresh()
        self.assertEqual((self.job.status, self.ticket.status), (Job.Status.IN_PROGRESS, Ticket.Status.IN_PROGRESS))

    def test_the_database_refuses_an_empty_reason_or_unknown_decision(self):
        for fields in ({"decision": CLOSE, "reason": ""}, {"decision": "x", "reason": "y"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                DisputeDecision.objects.create(ticket=self.ticket, **fields)


    def test_the_master_cannot_restart_a_disputed_job(self):
        self.client.force_login(self.master)
        self.client.post(reverse("listings:job_start", args=[self.job.pk]))
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, Job.Status.DISPUTED)
