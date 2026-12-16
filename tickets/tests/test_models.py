from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts.models import Role, User
from listings.audit import delete_with_log
from listings.models import DeletionLog, Job
from listings.tests.test_seed_demo import SeedTestCase
from listings.tests.test_sprint1 import make_ad, make_master, make_user
from tickets.models import Ticket, TicketMessage


def make_ticket(author, **fields):
    return Ticket.objects.create(author=author, subject=fields.pop("subject", "Nem jön az e-mail"),
                                 description=fields.pop("description", "Nem kapok értesítést."), **fields)


class TicketModelTests(TestCase):
    def setUp(self):
        self.customer = make_user("anna@example.com")
        self.master = make_master("bela@example.com")

    def test_a_new_ticket_is_new_and_has_a_time(self):
        ticket = make_ticket(self.customer)
        self.assertEqual(ticket.status, Ticket.Status.NEW)
        self.assertEqual(ticket.get_status_display(), "Új")
        self.assertIsNotNone(ticket.created_at)
        self.assertIsNone(ticket.job)
        self.assertEqual(str(ticket), f"#{ticket.pk} Nem jön az e-mail")

    def test_the_three_states(self):
        self.assertEqual([label for __, label in Ticket.Status.choices], ["Új", "Folyamatban", "Lezárva"])

    def test_a_ticket_can_belong_to_a_job(self):
        ad = make_ad(self.customer)
        ad.choose(self.master)
        ticket = make_ticket(self.customer, job=ad.job)
        self.assertEqual(list(ad.job.tickets.all()), [ticket])

    def test_deleting_the_job_keeps_the_ticket(self):
        ad = make_ad(self.customer)
        ad.choose(self.master)
        ticket = make_ticket(self.customer, job=ad.job)
        Job.objects.all().delete()
        ticket.refresh_from_db()
        self.assertIsNone(ticket.job)

    def test_messages_are_in_order(self):
        ticket = make_ticket(self.customer)
        support = make_user("ugyfel@example.com", Role.SUPPORT)
        first = TicketMessage.objects.create(ticket=ticket, author=support, body="Utánanézünk.")
        second = TicketMessage.objects.create(ticket=ticket, author=self.customer, body="Köszönöm.")
        self.assertEqual(list(ticket.messages.all()), [first, second])

    def test_a_deleted_author_leaves_the_message(self):
        ticket = make_ticket(self.customer)
        support = make_user("ugyfel@example.com", Role.SUPPORT)
        message = TicketMessage.objects.create(ticket=ticket, author=support, body="Utánanézünk.")
        support.delete()
        message.refresh_from_db()
        self.assertIsNone(message.author)

    def test_newest_first(self):
        old, new = make_ticket(self.customer), make_ticket(self.customer)
        self.assertEqual(list(Ticket.objects.all()), [new, old])

    def test_deleting_the_sender_is_logged_with_the_ticket(self):
        ticket = make_ticket(self.customer)
        TicketMessage.objects.create(ticket=ticket, author=self.customer, body="Még valami.")
        admin = make_user("admin@example.com", Role.SUPPORT)
        delete_with_log(admin, User.objects.get(pk=self.customer.pk), "teszt")
        self.assertFalse(Ticket.objects.exists())
        self.assertEqual(set(DeletionLog.objects.values_list("object_type", flat=True)),
                         {"felhasználó", "hibajegy", "hibajegy-üzenet"})


class TicketConstraintTests(TestCase):
    def setUp(self):
        self.customer = make_user("anna@example.com")
        self.ticket = make_ticket(self.customer)

    def assert_refused(self, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ticket.objects.filter(pk=self.ticket.pk).update(**fields)

    def test_unknown_status(self):
        self.assert_refused(status="lost")
        self.assert_refused(status="")

    def test_empty_subject_or_description(self):
        self.assert_refused(subject="")
        self.assert_refused(description="")

    def test_empty_message(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            TicketMessage.objects.bulk_create([TicketMessage(ticket=self.ticket, author=self.customer, body="")])

    def test_the_model_validation_has_hungarian_messages(self):
        with self.assertRaises(ValidationError) as caught:
            Ticket(author=self.customer, subject="", description="x", status="lost").full_clean()
        self.assertIn("subject", caught.exception.message_dict)


class TicketSeedTests(SeedTestCase):
    def test_seed_loads_tickets_in_every_state_once(self):
        self.seed()
        self.seed()
        self.assertEqual(Ticket.objects.count(), 4)
        self.assertEqual(set(Ticket.objects.values_list("status", flat=True)), set(Ticket.Status.values))
        self.assertEqual(TicketMessage.objects.count(), 5)
        self.assertTrue(Ticket.objects.filter(job__status=Job.Status.DISPUTED).exists())
        self.assertTrue(Ticket.objects.filter(job__isnull=False).exists())
        self.assertTrue(Ticket.objects.filter(author__role=Role.MASTER).exists())
