import re
from datetime import timedelta
from smtplib import SMTPRecipientsRefused
from unittest.mock import patch
from urllib.parse import urlsplit

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Company, CompanyInvitation, CompanyInvitationStatus, CompanyStatus, Role, User
from accounts.tokens import company_invitation_from_token


class CompanyInvitationTests(TestCase):
    list_url = reverse("company_invitation_list")
    password = "Strong-company-password-714"
    email = "mester@example.com"

    @classmethod
    def setUpTestData(cls):
        cls.company = cls.create_company("Elso")
        cls.other = cls.create_company("Masik")

    @classmethod
    def create_company(cls, name, status=CompanyStatus.APPROVED, *, is_active=True):
        user = User.objects.create_user(
            email=f"{name}@example.com", password=cls.password, name=f"{name} Kapcsolattartó",
            role=Role.COMPANY, is_active=is_active,
        )
        return Company.objects.create(
            user=user, name=f"{name} Építő Kft.", tax_number="012345678",
            registered_office="Szabadka", contact_person=user.name, status=status,
        )

    def setUp(self):
        self.client.force_login(self.company.user)

    def send_invitation(self, email=None, **kwargs):
        return self.client.post(self.list_url, {"email": self.email if email is None else email}, **kwargs)

    def invitation_link(self, message_index=-1):
        return urlsplit(re.search(r"^https?://\S+", mail.outbox[message_index].body, re.MULTILINE).group())

    @staticmethod
    def revoke_url(invitation):
        return reverse("company_invitation_revoke", args=[invitation.pk])

    def test_company_can_send_list_open_and_revoke_the_emailed_invitation(self):
        self.client.logout()
        response = self.client.post(reverse("login"), {"username": self.company.user.email, "password": self.password})
        self.assertRedirects(response, reverse("home"))
        home = self.client.get(reverse("home"))
        self.assertContains(home, self.list_url)
        self.assertTemplateUsed(home, "accounts/company_invitation_list.html")  # its masters and invitations

        response = self.send_invitation("  Mester@EXAMPLE.COM  ", follow=True)
        self.assertRedirects(response, self.list_url)
        self.assertContains(response, "A meghívót elküldtük.")
        self.assertContains(response, self.email)
        self.assertContains(response, "Küldés ideje")
        self.assertContains(response, "Aktív")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.email])
        self.assertIn(self.company.name, mail.outbox[0].body)
        self.assertIn("7 napig", mail.outbox[0].body)

        invitation = CompanyInvitation.objects.get(company=self.company, email=self.email)
        self.assertEqual(invitation.expires_at - invitation.created_at, timedelta(days=7))
        link = self.invitation_link()
        self.assertEqual((link.scheme, link.netloc), ("http", "testserver"))
        token = link.path.strip("/").rsplit("/", 1)[-1]
        self.assertEqual(link.path, reverse("company_invitation_detail", args=[token]))
        self.assertNotEqual(invitation.token_digest, token)
        self.assertNotContains(response, token)

        guest = Client()
        detail = guest.get(link.path)
        self.assertContains(detail, self.company.name)
        self.assertContains(detail, self.email)
        self.assertEqual(detail["Referrer-Policy"], "same-origin")
        self.assertIn("no-store", detail["Cache-Control"])
        self.assertEqual(company_invitation_from_token(token), invitation)
        invitation.refresh_from_db()
        self.assertIsNone(invitation.accepted_at)

        self.assertEqual(self.client.get(self.revoke_url(invitation)).status_code, 405)
        response = self.client.post(self.revoke_url(invitation), follow=True)
        self.assertContains(response, "Visszavont")
        self.assertNotContains(response, self.revoke_url(invitation))
        invitation.refresh_from_db()
        self.assertIsNotNone(invitation.revoked_at)
        self.assertIsNone(company_invitation_from_token(token))
        self.assertEqual(guest.get(link.path).status_code, 404)
        self.client.post(self.revoke_url(invitation))
        self.assertEqual(CompanyInvitation.objects.get(pk=invitation.pk).revoked_at, invitation.revoked_at)

    def test_expiration_at_seven_days_allows_a_new_invitation_and_preserves_history(self):
        self.send_invitation()
        expired = CompanyInvitation.objects.get()
        original_link = self.invitation_link()

        with patch("django.utils.timezone.now", return_value=expired.expires_at):
            self.assertEqual(Client().get(original_link.path).status_code, 404)
            self.assertContains(self.client.get(self.list_url), "Lejárt")
            self.client.post(self.revoke_url(expired))
            self.assertRedirects(self.send_invitation(), self.list_url)
            self.assertEqual(CompanyInvitation.objects.active().count(), 1)

        expired.refresh_from_db()
        self.assertIsNone(expired.revoked_at)
        self.assertEqual(expired.status, CompanyInvitationStatus.EXPIRED)
        self.assertEqual(CompanyInvitation.objects.count(), 2)
        self.assertEqual(Client().get(original_link.path).status_code, 404)
        self.assertEqual(Client().get(self.invitation_link().path).status_code, 200)

    def test_duplicate_normalized_address_does_not_send_or_replace_an_active_invitation(self):
        self.send_invitation()
        original_link = self.invitation_link()
        response = self.send_invitation("  MESTER@Example.COM ")
        self.assertContains(response, "már van aktív meghívód")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(CompanyInvitation.objects.count(), 1)
        self.assertEqual(Client().get(original_link.path).status_code, 200)

    def test_new_invitation_after_revocation_leaves_original_link_inactive(self):
        self.send_invitation()
        old_link = self.invitation_link()
        self.client.post(self.revoke_url(CompanyInvitation.objects.get()))
        self.assertRedirects(self.send_invitation(), self.list_url)
        self.assertEqual(CompanyInvitation.objects.count(), 2)
        self.assertEqual(CompanyInvitation.objects.active().count(), 1)
        self.assertEqual(Client().get(old_link.path).status_code, 404)
        self.assertEqual(Client().get(self.invitation_link().path).status_code, 200)

    def test_companies_cannot_list_or_revoke_each_others_invitations(self):
        self.send_invitation("first@example.com")
        self.send_invitation()
        original = CompanyInvitation.objects.get(company=self.company, email=self.email)
        self.client.force_login(self.other.user)
        self.assertNotContains(self.client.get(self.list_url), "first@example.com")
        self.assertEqual(self.client.post(self.revoke_url(original)).status_code, 404)
        self.assertRedirects(self.send_invitation(), self.list_url)
        original.refresh_from_db()
        self.assertIsNone(original.revoked_at)
        self.assertEqual(CompanyInvitation.objects.active().filter(email=self.email).count(), 2)

    @override_settings(AUTHENTICATION_BACKENDS=["django.contrib.auth.backends.ModelBackend"])
    def test_management_requires_an_approved_active_company(self):
        pending = self.create_company("Pending", CompanyStatus.PENDING)
        rejected = self.create_company("Rejected", CompanyStatus.REJECTED)
        inactive = self.create_company("Inactive", is_active=False)
        master = User.objects.create_user(email="other@example.com", name="Másik Mester", role=Role.MASTER)
        for user, status in (
            (pending.user, 403), (rejected.user, 403), (inactive.user, 302), (master, 403), (None, 302),
        ):
            with self.subTest(user=user):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(self.list_url).status_code, status)
                self.assertEqual(self.send_invitation().status_code, status)
                self.assertEqual(
                    self.client.post(reverse("company_invitation_revoke", args=[1])).status_code, status,
                )
        self.assertFalse(CompanyInvitation.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_send_and_revoke_require_csrf_tokens(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.company.user)
        self.assertEqual(csrf_client.post(self.list_url, {"email": self.email}).status_code, 403)
        csrf_client.get(self.list_url)
        csrf_token = csrf_client.cookies["csrftoken"].value
        self.assertRedirects(
            csrf_client.post(self.list_url, {"email": self.email, "csrfmiddlewaretoken": csrf_token}),
            self.list_url,
        )
        invitation = CompanyInvitation.objects.get()
        self.assertEqual(csrf_client.post(self.revoke_url(invitation)).status_code, 403)
        invitation.refresh_from_db()
        self.assertIsNone(invitation.revoked_at)
        self.assertRedirects(
            csrf_client.post(self.revoke_url(invitation), {"csrfmiddlewaretoken": csrf_token}), self.list_url,
        )

    def test_invalid_input_and_unknown_token(self):
        response = self.send_invitation("not-an-email")
        self.assertTrue(response.context["form"].errors["email"])
        self.assertFalse(CompanyInvitation.objects.exists())
        self.assertEqual(mail.outbox, [])
        self.assertEqual(Client().get(reverse("company_invitation_detail", args=["invalid-token"])).status_code, 404)

    def test_accepted_invitation_is_terminal(self):
        self.send_invitation()
        invitation = CompanyInvitation.objects.get()
        CompanyInvitation.objects.active().filter(pk=invitation.pk).update(accepted_at=timezone.now())
        self.assertContains(self.client.get(self.list_url), "Elfogadott")
        self.assertEqual(Client().get(self.invitation_link().path).status_code, 404)
        self.client.post(self.revoke_url(invitation))
        invitation.refresh_from_db()
        self.assertIsNone(invitation.revoked_at)

    def test_mail_failure_does_not_show_success_and_can_be_retried(self):
        refused = SMTPRecipientsRefused({self.email: (550, b"Mailbox unavailable")})
        for result, side_effect in ((0, None), (None, refused)):
            with self.subTest(side_effect=side_effect):
                with patch("accounts.emails.send_mail", return_value=result, side_effect=side_effect):
                    with self.assertLogs("accounts.emails", level="ERROR") as logs:
                        response = self.send_invitation()
                self.assertContains(response, "A meghívó küldése nem sikerült.")
                self.assertNotContains(response, "A meghívót elküldtük.")
                self.assertNotIn(self.email, "\n".join(logs.output))
                self.assertFalse(CompanyInvitation.objects.exists())
        self.assertRedirects(self.send_invitation(), self.list_url)
        self.assertEqual(CompanyInvitation.objects.active().count(), 1)
