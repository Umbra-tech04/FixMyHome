import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import Role
from listings.tests.test_master_detail import make_company
from listings.tests.test_sprint1 import make_master, make_user
from tickets.models import Ticket, TicketMessage
from tickets.tests.test_models import make_ticket

MEDIA = tempfile.mkdtemp(prefix="fmh-tickets-media-")
CREATE = reverse("tickets:ticket_create")
MINE = reverse("tickets:my_tickets")


def detail(ticket):
    return reverse("tickets:ticket_detail", args=[ticket.pk])


def png(name="hiba.png", size=(40, 30)):
    out = BytesIO()
    Image.new("RGB", size, "red").save(out, "PNG")
    return SimpleUploadedFile(name, out.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA)
class TicketSubmitTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.customer = make_user("anna@example.com")
        self.client.force_login(self.customer)

    def test_the_menu_has_the_help_form_and_the_own_tickets(self):
        response = self.client.get(MINE)
        self.assertContains(response, f'href="{CREATE}"')
        self.assertContains(response, "Segítség / hibajelentés")
        self.assertContains(response, "Saját hibajegyeim")

    def test_sending_a_ticket(self):
        response = self.client.post(CREATE, {"subject": "  Nem jön az e-mail ", "description": "Nem kapok értesítést."})
        ticket = Ticket.objects.get()
        self.assertRedirects(response, detail(ticket))
        self.assertEqual((ticket.author, ticket.subject, ticket.status), (self.customer, "Nem jön az e-mail", "new"))
        self.assertIsNone(ticket.job)
        self.assertFalse(ticket.image)

    def test_with_a_picture(self):
        self.client.post(CREATE, {"subject": "Hiba", "description": "Lásd a képet.", "image": png()})
        ticket = Ticket.objects.get()
        self.assertTrue(ticket.image.name.endswith(".jpg"))
        self.assertContains(self.client.get(detail(ticket)), ticket.image.url)

    def test_subject_and_description_are_required(self):
        response = self.client.post(CREATE, {"subject": "  ", "description": ""})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.context["form"].errors), {"subject", "description"})
        self.assertFalse(Ticket.objects.exists())

    def test_a_file_that_is_not_a_picture_is_refused(self):
        bogus = SimpleUploadedFile("hiba.txt", b"nem kep", content_type="text/plain")
        response = self.client.post(CREATE, {"subject": "Hiba", "description": "x", "image": bogus})
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.context["form"].errors)

    def test_masters_and_companies_can_send_too_support_cannot(self):
        master = make_master("bela@example.com")
        company = make_company().user
        for user in (master, company):
            self.client.force_login(user)
            self.assertEqual(self.client.get(CREATE).status_code, 200)
            self.client.post(CREATE, {"subject": f"{user.role} gondja", "description": "x"})
            self.assertContains(self.client.get(MINE), f"{user.role} gondja")
        self.client.force_login(make_user("ugyfel@example.com", Role.SUPPORT))
        self.assertEqual(self.client.get(CREATE).status_code, 403)
        self.assertEqual(self.client.get(MINE).status_code, 403)

    def test_login_is_required(self):
        self.client.logout()
        self.assertRedirects(self.client.get(MINE), f"{reverse('login')}?next={MINE}")

    def test_own_tickets_with_their_state_newest_first(self):
        old = make_ticket(self.customer, subject="Régi gond", status=Ticket.Status.CLOSED)
        new = make_ticket(self.customer, subject="Új gond")
        make_ticket(make_user("dora@example.com"), subject="Dóra gondja")
        response = self.client.get(MINE)
        self.assertEqual(list(response.context["tickets"]), [new, old])
        self.assertContains(response, "Lezárva")
        self.assertContains(response, '<span class="badge badge-open">Új</span>', html=True)
        self.assertNotContains(response, "Dóra gondja")

    def test_empty_list(self):
        self.assertContains(self.client.get(MINE), "Még nincs hibajegyed")

    def test_the_ticket_shows_its_messages(self):
        ticket = make_ticket(self.customer)
        support = make_user("ugyfel@example.com", Role.SUPPORT)
        TicketMessage.objects.create(ticket=ticket, author=support, body="Melyik hirdetésnél?")
        response = self.client.get(detail(ticket))
        self.assertContains(response, "Nem kapok értesítést.")
        self.assertContains(response, "Melyik hirdetésnél?")
        self.assertContains(response, "<b>Ügyfélszolgálat</b>", html=True)

    def test_another_users_ticket_is_not_found(self):
        other = make_ticket(make_user("dora@example.com"))
        self.assertEqual(self.client.get(detail(other)).status_code, 404)
        response = self.client.post(reverse("tickets:ticket_message", args=[other.pk]), {"body": "Belenézek"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(TicketMessage.objects.exists())

    def test_the_sender_can_answer(self):
        ticket = make_ticket(self.customer)
        response = self.client.post(reverse("tickets:ticket_message", args=[ticket.pk]), {"body": " Holnapra. "})
        self.assertRedirects(response, detail(ticket))
        message = ticket.messages.get()
        self.assertEqual((message.author, message.body), (self.customer, "Holnapra."))

    def test_an_empty_answer_is_refused(self):
        ticket = make_ticket(self.customer)
        response = self.client.post(reverse("tickets:ticket_message", args=[ticket.pk]), {"body": "   "})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(TicketMessage.objects.exists())

    def test_a_closed_ticket_takes_no_more_messages(self):
        ticket = make_ticket(self.customer, status=Ticket.Status.CLOSED)
        self.assertNotContains(self.client.get(detail(ticket)), 'name="body"')
        self.client.post(reverse("tickets:ticket_message", args=[ticket.pk]), {"body": "Még valami"})
        self.assertFalse(TicketMessage.objects.exists())
