from django.core import mail
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.tests.test_sprint1 import make_user
from tickets.models import Ticket, TicketMessage
from tickets.tests.test_models import make_ticket


def message_url(ticket):
    return reverse("tickets:ticket_message", args=[ticket.pk])


def detail_url(ticket):
    return reverse("tickets:ticket_detail", args=[ticket.pk])


class TicketReplyTests(TestCase):
    def setUp(self):
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.customer = make_user("anna@example.com")
        self.ticket = make_ticket(self.customer, subject="Nem jön az e-mail")

    def reply(self, user, body):
        self.client.force_login(user)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(message_url(self.ticket), {"body": body})

    def test_support_sees_the_reply_form(self):
        self.client.force_login(self.support)
        response = self.client.get(detail_url(self.ticket))
        self.assertContains(response, 'name="body"')
        self.assertContains(response, "Válasz küldése")

    def test_support_replies_and_the_sender_gets_an_email(self):
        response = self.reply(self.support, " Melyik hirdetésnél? ")
        self.assertRedirects(response, detail_url(self.ticket), fetch_redirect_response=False)
        message = self.ticket.messages.get()
        self.assertEqual((message.author, message.body), (self.support, "Melyik hirdetésnél?"))
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ["anna@example.com"])
        self.assertIn("Nem jön az e-mail", email.subject)
        self.assertIn("Melyik hirdetésnél?", email.body)
        self.assertIn(detail_url(self.ticket), email.body)

    def test_the_sender_sees_the_reply_and_writes_back(self):
        self.reply(self.support, "Melyik hirdetésnél?")
        self.client.force_login(self.customer)
        mine = self.client.get(reverse("tickets:my_tickets"))
        self.assertContains(mine, "1 válasz")
        self.assertContains(self.client.get(detail_url(self.ticket)), "Melyik hirdetésnél?")
        self.reply(self.customer, "A csapcserénél.")
        self.assertEqual(len(mail.outbox), 1)
        self.client.force_login(self.support)
        response = self.client.get(detail_url(self.ticket))
        self.assertContains(response, "A csapcserénél.")
        self.assertEqual([m.author for m in self.ticket.messages.all()], [self.support, self.customer])

    def test_the_own_messages_are_not_counted_as_replies(self):
        TicketMessage.objects.create(ticket=self.ticket, author=self.customer, body="Még valami.")
        self.client.force_login(self.customer)
        self.assertContains(self.client.get(reverse("tickets:my_tickets")), "0 válasz")

    def test_no_reply_on_a_closed_ticket(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(status=Ticket.Status.CLOSED)
        self.client.force_login(self.support)
        self.assertNotContains(self.client.get(detail_url(self.ticket)), 'name="body"')
        self.reply(self.support, "Késő")
        self.assertFalse(TicketMessage.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_an_empty_reply_is_refused(self):
        response = self.reply(self.support, "   ")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(TicketMessage.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_no_email_to_an_inactive_sender(self):
        self.customer.is_active = False
        self.customer.save()
        self.reply(self.support, "Megoldottuk.")
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(TicketMessage.objects.exists())

    def test_others_cannot_write_on_the_ticket(self):
        response = self.reply(make_user("dora@example.com"), "Belenézek")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(TicketMessage.objects.exists())
