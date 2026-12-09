from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Role
from listings.tests.test_sprint1 import make_ad, make_master, make_user
from tickets.models import Ticket, TicketMessage
from tickets.tests.test_models import make_ticket

LIST = reverse("tickets:support_tickets")


class SupportTicketListTests(TestCase):
    def setUp(self):
        self.support = make_user("ugyfel@example.com", Role.SUPPORT)
        self.customer = make_user("anna@example.com")
        self.old = make_ticket(self.customer, subject="Régi gond", status=Ticket.Status.CLOSED)
        Ticket.objects.filter(pk=self.old.pk).update(created_at=timezone.now() - timedelta(days=3))
        self.new = make_ticket(make_master("bela@example.com"), subject="Új gond")
        self.client.force_login(self.support)

    def test_the_list_shows_state_subject_sender_and_time(self):
        response = self.client.get(LIST)
        for text in ("Régi gond", "Új gond", "anna", "bela", "Lezárva", "Mester", "anna@example.com"):
            self.assertContains(response, text)
        self.assertContains(response, reverse("tickets:ticket_detail", args=[self.new.pk]))

    def test_newest_first_by_default_and_oldest_first_on_request(self):
        self.assertEqual(list(self.client.get(LIST).context["tickets"]), [self.new, self.old])
        self.assertEqual(list(self.client.get(LIST, {"rendezes": "regi"}).context["tickets"]), [self.old, self.new])

    def test_filter_by_state(self):
        response = self.client.get(LIST, {"allapot": "closed"})
        self.assertEqual(list(response.context["tickets"]), [self.old])
        self.assertEqual(list(self.client.get(LIST, {"allapot": "new"}).context["tickets"]), [self.new])
        self.assertEqual(list(self.client.get(LIST, {"allapot": "in_progress"}).context["tickets"]), [])
        self.assertContains(self.client.get(LIST, {"allapot": "in_progress"}), "Nincs hibajegy")

    def test_the_tabs_count_the_tickets(self):
        filters = {key: count for key, __, count in self.client.get(LIST).context["filters"]}
        self.assertEqual(filters, {"all": 2, "new": 1, "in_progress": 0, "closed": 1})

    def test_unknown_values_fall_back(self):
        response = self.client.get(LIST, {"allapot": "lost", "rendezes": "x"})
        self.assertEqual((response.context["selected"], response.context["order"]), ("all", "uj"))
        self.assertEqual(len(response.context["tickets"]), 2)

    def test_the_filter_and_the_order_are_kept_together(self):
        response = self.client.get(LIST, {"allapot": "closed", "rendezes": "regi"})
        self.assertContains(response, "?allapot=new&amp;rendezes=regi")
        self.assertContains(response, "?allapot=closed&amp;rendezes=uj")

    def test_opened_it_shows_the_description_the_job_and_the_messages(self):
        ad = make_ad(self.customer)
        ad.choose(make_master("cili@example.com"))
        ticket = make_ticket(self.customer, job=ad.job, description="A csap megint csöpög.")
        TicketMessage.objects.create(ticket=ticket, author=self.customer, body="Kérem, nézzék meg.")
        response = self.client.get(reverse("tickets:ticket_detail", args=[ticket.pk]))
        self.assertContains(response, "A csap megint csöpög.")
        self.assertContains(response, reverse("listings:ad_detail", args=[ad.pk]))
        self.assertContains(response, "Kérem, nézzék meg.")

    def test_only_support_reaches_the_list(self):
        for user in (self.customer, make_user("dora@example.com", Role.MASTER)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(LIST).status_code, 403)
        self.client.logout()
        self.assertRedirects(self.client.get(LIST), f"{reverse('login')}?next={LIST}")
