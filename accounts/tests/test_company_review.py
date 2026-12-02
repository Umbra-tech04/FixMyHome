from smtplib import SMTPException
from unittest.mock import patch

from django.contrib.auth import SESSION_KEY
from django.core import mail
from django.core.cache import cache
from django.db import transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from accounts.models import Company, CompanyStatus, Role, User


class CompanyReviewTests(TestCase):
    password = "Strong-company-password-714"
    list_url = reverse("company_review_list")

    @classmethod
    def setUpTestData(cls):
        cls.support = User.objects.create_user(email="support@example.com", name="Ügyfélszolgálat", role=Role.SUPPORT)
        cls.company = cls.create_company("pending", CompanyStatus.PENDING)
        cls.approved = cls.create_company("approved", CompanyStatus.APPROVED)
        cls.rejected = cls.create_company("rejected", CompanyStatus.REJECTED)

    @classmethod
    def create_company(cls, name, status):
        user = User.objects.create_user(
            email=f"{name}@example.com", name="Minta Elek", role=Role.COMPANY, password=cls.password,
        )
        return Company.objects.create(
            user=user, name=f"Company {name}", tax_number="012345678",
            registered_office="Szabadka, Fő utca 1.", contact_person=user.name, status=status,
            rejection_reason="Korábbi indoklás" if status == CompanyStatus.REJECTED else "",
        )

    def setUp(self):
        cache.clear()
        self.client.force_login(self.support)
        self.approve_url = reverse("company_approve", args=[self.company.pk])
        self.reject_url = reverse("company_reject", args=[self.company.pk])

    def assert_pending(self):
        self.company.refresh_from_db()
        self.assertEqual(self.company.status, CompanyStatus.PENDING)
        self.assertEqual(self.company.rejection_reason, "")
        self.assertEqual(mail.outbox, [])

    def login_as_company(self):
        client = Client()
        response = client.post(reverse("login"), {"username": self.company.user.email, "password": self.password})
        return response, client

    def test_list_shows_pending_registration_data_and_uses_shared_layout(self):
        response = self.client.get(self.list_url)
        self.assertTemplateUsed(response, "base.html")
        for value in (
            self.company.name, self.company.tax_number, self.company.registered_office,
            self.company.contact_person, self.company.user.email, self.approve_url, self.reject_url,
        ):
            self.assertContains(response, value)
        self.assertNotContains(response, self.approved.name)
        self.assertNotContains(response, self.rejected.name)

    def test_anonymous_and_other_roles_cannot_list_or_decide(self):
        for role in (None, Role.USER, Role.MASTER, Role.COMPANY):
            client = Client()
            status = 302 if role is None else 403
            if role is not None:
                user = self.approved.user if role == Role.COMPANY else User.objects.create_user(
                    email=f"{role}@example.com", name="Minta Elek", role=role, is_staff=True, is_superuser=True,
                )
                client.force_login(user)
            with self.subTest(role=role):
                self.assertEqual(client.get(self.list_url).status_code, status)
                self.assertEqual(client.post(self.approve_url).status_code, status)
                self.assertEqual(client.post(self.reject_url, {"reason": "Indok"}).status_code, status)
        self.assert_pending()

    def test_decisions_require_post_and_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.support)
        response = client.get(self.list_url)
        self.assertContains(response, 'name="csrfmiddlewaretoken"', count=4)  # logout, language switcher and both decisions
        for url in (self.approve_url, self.reject_url):
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 405)
                self.assertEqual(client.post(url, {"reason": "Indok"}).status_code, 403)
        self.assert_pending()
        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(self.approve_url, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertRedirects(response, self.list_url)

    def test_approval_activates_company_and_sends_email_after_commit(self):
        response, client = self.login_as_company()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_KEY, client.session)

        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.client.post(self.approve_url)
            self.company.refresh_from_db()
            self.assertEqual(self.company.status, CompanyStatus.APPROVED)
            self.assertEqual(self.company.rejection_reason, "")
            self.assertEqual(mail.outbox, [])
        self.assertEqual(len(callbacks), 1)
        self.assertRedirects(response, self.list_url)
        self.assertEqual([message.to for message in mail.outbox], [[self.company.user.email]])
        self.assertEqual(mail.outbox[0].subject, "Jóváhagytuk a cégregisztrációdat")
        self.assertIn(self.company.name, mail.outbox[0].body)
        self.assertIn(reverse("login"), mail.outbox[0].body)

        User.objects.filter(pk=self.company.user_id).update(email_verified=False)
        response, client = self.login_as_company()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_KEY, client.session)
        User.objects.filter(pk=self.company.user_id).update(email_verified=True)
        response, client = self.login_as_company()
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)
        self.assertEqual(client.session[SESSION_KEY], str(self.company.user_id))

    def test_rejection_saves_trimmed_reason_and_sends_it_to_company(self):
        reason = "A megadott adatok eltérnek: A & B."
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.reject_url, {"reason": f"  {reason}\n"})
            self.company.refresh_from_db()
            self.assertEqual(self.company.status, CompanyStatus.REJECTED)
            self.assertEqual(self.company.rejection_reason, reason)
            self.assertEqual(mail.outbox, [])
        self.assertRedirects(response, self.list_url)
        self.assertEqual([message.to for message in mail.outbox], [[self.company.user.email]])
        self.assertEqual(mail.outbox[0].subject, "Elutasítottuk a cégregisztrációdat")
        self.assertIn(reason, mail.outbox[0].body)
        response, client = self.login_as_company()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_KEY, client.session)

    def test_missing_or_blank_reason_keeps_company_pending(self):
        for data in ({}, {"reason": ""}, {"reason": " \t\n\u00a0"}):
            with self.subTest(data=data), self.captureOnCommitCallbacks(execute=True) as callbacks:
                response = self.client.post(self.reject_url, data)
                self.assertContains(response, "Add meg az elutasítás indoklását.", status_code=400)
            self.assertEqual(callbacks, [])
        self.assert_pending()

    def test_repeated_decisions_cannot_replace_either_outcome_or_send_again(self):
        for company in (self.approved, self.rejected):
            status, reason = company.status, company.rejection_reason
            with self.subTest(status=status), self.captureOnCommitCallbacks(execute=True) as callbacks:
                for view in ("company_approve", "company_reject"):
                    response = self.client.post(reverse(view, args=[company.pk]), {"reason": "Új indok"}, follow=True)
                    self.assertContains(response, "Erről a cégregisztrációról már született döntés.")
                company.refresh_from_db()
                self.assertEqual(company.status, status)
                self.assertEqual(company.rejection_reason, reason)
            self.assertEqual(callbacks, [])
        self.assertEqual(mail.outbox, [])

    def test_unknown_company_returns_404(self):
        company_id = self.rejected.pk + 1
        for view in ("company_approve", "company_reject"):
            self.assertEqual(self.client.post(reverse(view, args=[company_id]), {"reason": "Indok"}).status_code, 404)
        self.assert_pending()


class CompanyReviewCommitTests(TransactionTestCase):
    # Preserve the migrated data for the repository's subsequent migration tests.
    serialized_rollback = True

    def test_failed_email_keeps_saved_decision_and_shows_warning(self):
        support = User.objects.create_user(email="support@example.com", name="Ügyfélszolgálat", role=Role.SUPPORT)
        company = CompanyReviewTests.create_company("pending", CompanyStatus.PENDING)
        self.client.force_login(support)

        def fail_sending(*args):
            company.refresh_from_db()
            self.assertEqual(company.status, CompanyStatus.APPROVED)
            self.assertTrue(transaction.get_autocommit())
            raise SMTPException("SMTP unavailable")

        with patch("accounts.emails.send_mail", side_effect=fail_sending) as send:
            with self.assertLogs("accounts.emails", level="ERROR"):
                response = self.client.post(reverse("company_approve", args=[company.pk]), follow=True)
            self.assertContains(response, "A cégregisztrációt jóváhagytuk. Az értesítő e-mail küldése nem sikerült.")
            self.client.post(reverse("company_reject", args=[company.pk]), {"reason": "Másik döntés"})
        send.assert_called_once()
        company.refresh_from_db()
        self.assertEqual(company.status, CompanyStatus.APPROVED)
        self.assertEqual(company.rejection_reason, "")
        self.assertEqual(mail.outbox, [])
