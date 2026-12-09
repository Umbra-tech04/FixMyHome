from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.tests.test_seed_demo import SeedTestCase
from listings.tests.test_sprint1 import make_user
from tickets.models import Ticket, TicketStatusChange
from tickets.tests.test_models import make_ticket

NEW, IN_PROGRESS, CLOSED = Ticket.Status.NEW, Ticket.Status.IN_PROGRESS, Ticket.Status.CLOSED


class TicketStatusModelTests(TestCase):
    def setUp(self):
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.ticket = make_ticket(make_user("anna@example.com"))

    def test_forward_one_step_at_a_time(self):
        self.assertEqual(self.ticket.next_statuses, [IN_PROGRESS])
        self.ticket.change_status(IN_PROGRESS, self.support)
        self.assertEqual(self.ticket.next_statuses, [CLOSED])
        self.ticket.change_status(CLOSED, self.support)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, CLOSED)
        self.assertEqual([(c.old_status, c.new_status) for c in self.ticket.status_changes.all()],
                         [(NEW, IN_PROGRESS), (IN_PROGRESS, CLOSED)])

    def test_steps_that_are_not_allowed(self):
        for target in (CLOSED, NEW, "lost"):
            with self.assertRaises(ValidationError):
                self.ticket.change_status(target, self.support)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, NEW)
        self.assertFalse(TicketStatusChange.objects.exists())

    def test_reopening_needs_a_reason(self):
        ticket = make_ticket(self.ticket.author, status=CLOSED)
        with self.assertRaises(ValidationError):
            ticket.change_status(IN_PROGRESS, self.support, "   ")
        change = ticket.change_status(IN_PROGRESS, self.support, " A hiba újra előjött. ")
        self.assertTrue(change.is_reopen)
        self.assertEqual((change.reason, change.changed_by), ("A hiba újra előjött.", self.support))

    def test_the_history_must_change_the_state(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            TicketStatusChange.objects.create(ticket=self.ticket, old_status=NEW, new_status=NEW)


class TicketStatusViewTests(TestCase):
    def setUp(self):
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.customer = make_user("anna@example.com")
        self.ticket = make_ticket(self.customer)
        self.client.force_login(self.support)

    def change(self, status, reason="", ticket=None):
        ticket = ticket or self.ticket
        return self.client.post(reverse("tickets:ticket_status", args=[ticket.pk]), {"status": status, "reason": reason})

    def test_support_sees_every_ticket_in_its_list_and_menu(self):
        response = self.client.get(reverse("tickets:support_tickets"))
        self.assertContains(response, self.ticket.subject)
        self.assertContains(response, f'href="{reverse("tickets:support_tickets")}"')

    def test_support_opens_any_ticket_with_the_state_form(self):
        response = self.client.get(reverse("tickets:ticket_detail", args=[self.ticket.pk]))
        self.assertContains(response, "anna@example.com")
        self.assertContains(response, 'name="status"')
        self.assertEqual([value for value, __ in response.context["status_form"].fields["status"].choices],
                         [IN_PROGRESS])

    def test_changing_the_state(self):
        response = self.change(IN_PROGRESS)
        self.assertRedirects(response, reverse("tickets:ticket_detail", args=[self.ticket.pk]))
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, IN_PROGRESS)
        change = self.ticket.status_changes.get()
        self.assertEqual((change.changed_by, change.old_status, change.new_status), (self.support, NEW, IN_PROGRESS))

    def test_a_step_that_is_not_allowed_is_refused(self):
        response = self.change(CLOSED)
        self.assertEqual(response.status_code, 400)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, NEW)

    def test_reopening_without_a_reason_is_refused(self):
        closed = make_ticket(self.customer, status=CLOSED)
        response = self.change(IN_PROGRESS, "", closed)
        self.assertEqual(response.status_code, 400)
        self.assertIn("reason", response.context["status_form"].errors)
        self.change(IN_PROGRESS, "A felhasználó újra jelezte.", closed)
        closed.refresh_from_db()
        self.assertEqual(closed.status, IN_PROGRESS)

    def test_the_history_shows_what_changed_and_when(self):
        self.change(IN_PROGRESS)
        self.change(CLOSED)
        self.change(IN_PROGRESS, "Újra előjött.")
        for user in (self.support, self.customer):
            self.client.force_login(user)
            response = self.client.get(reverse("tickets:ticket_detail", args=[self.ticket.pk]))
            self.assertContains(response, "Előzmények")
            self.assertContains(response, "Újranyitva")
            self.assertContains(response, "Újra előjött.")
            self.assertEqual(len(response.context["history"]), 3)

    def test_only_support_changes_the_state(self):
        for user in (self.customer, make_user("bela@example.com", Role.MASTER)):
            self.client.force_login(user)
            self.assertEqual(self.change(IN_PROGRESS).status_code, 403)
            self.assertEqual(self.client.get(reverse("tickets:support_tickets")).status_code, 403)
        self.client.force_login(self.customer)
        self.assertNotContains(self.client.get(reverse("tickets:ticket_detail", args=[self.ticket.pk])),
                               'name="status"')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, NEW)


class TicketStatusSeedTests(SeedTestCase):
    def test_seeded_tickets_have_their_history(self):
        self.seed()
        self.seed()
        closed = Ticket.objects.get(status=CLOSED)
        self.assertEqual([(c.old_status, c.new_status) for c in closed.status_changes.all()],
                         [(NEW, IN_PROGRESS), (IN_PROGRESS, CLOSED)])
        self.assertFalse(Ticket.objects.get(status=NEW).status_changes.exists())
