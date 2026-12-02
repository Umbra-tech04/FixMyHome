from urllib.parse import urlsplit
from unittest.mock import patch

from axes.models import AccessAttempt
from django.contrib.auth import SESSION_KEY
from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from accounts.models import Company, CompanyStatus, Role, User


PASSWORD = "Jelszo-12345"


class CompanyRegistrationTests(TestCase):
    url = reverse("register_company")
    data = {
        "company_name": "Minta DOO",
        "tax_number": "012345678",
        "registered_office": "Szabadka, Fő utca 1.",
        "contact_person": "Minta Elek",
        "email": "CEG@Example.com",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }

    def setUp(self):
        cache.clear()

    def register_company(self, **overrides):
        return self.client.post(self.url, {**self.data, **overrides})

    def login_as_company(self, password=PASSWORD):
        return self.client.post(reverse("login"), {"username": self.data["email"], "password": password})

    def email_link(self):
        url = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith("http://testserver/"))
        return urlsplit(url).path

    def test_company_form_is_linked_and_uses_the_shared_template(self):
        self.assertContains(self.client.get(reverse("register")), f'href="{self.url}"')
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, "base.html")
        self.assertTemplateUsed(response, "listings/_field.html")  # V2: section by section, with the shared field template

    def test_registration_creates_pending_company_and_email_account(self):
        response = self.register_company(role=Role.SUPPORT, status=CompanyStatus.APPROVED)
        self.assertRedirects(response, reverse("company_verification_sent"))
        user = User.objects.get(email="ceg@example.com")
        self.assertEqual(user.role, Role.COMPANY)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.email_verified)
        company = user.company
        self.assertEqual(company.status, CompanyStatus.PENDING)
        self.assertEqual(company.tax_number, self.data["tax_number"])
        self.assertEqual(company.name, self.data["company_name"])
        self.assertEqual(company.registered_office, self.data["registered_office"])
        self.assertEqual(company.contact_person, self.data["contact_person"])
        self.assertEqual([message.to for message in mail.outbox], [[user.email]])
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_invalid_pib_shows_hungarian_field_error_without_saving(self):
        for value in ("12345678", "1234567890", "RS123456789", "123-456-789", "１２３４５６７８９"):
            with self.subTest(tax_number=value):
                response = self.register_company(tax_number=value)
                message = "A szerb adószám (PIB) pontosan 9 számjegyből áll."
                self.assertFormError(response.context["form"], "tax_number", message)
                self.assertContains(response, f'<p class="field-error" role="alert">{message}</p>', html=True)
                self.assertFalse(User.objects.exists())
                self.assertFalse(Company.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_required_fields_and_shared_credentials_validation(self):
        cases = (
            ("company_name", ""), ("tax_number", ""), ("registered_office", ""), ("contact_person", ""),
            ("email", "ceg@mailinator.com"), ("password2", "different-password"),
        )
        for field, value in cases:
            with self.subTest(field=field):
                response = self.register_company(**{field: value})
                self.assertIn(field, response.context["form"].errors)
        response = self.register_company(password1="12345678", password2="12345678")
        self.assertIn("password1", response.context["form"].errors)
        self.assertFalse(User.objects.exists())
        self.assertFalse(Company.objects.exists())

    def test_company_save_failure_rolls_back_user(self):
        with patch("accounts.forms.Company.objects.create", side_effect=IntegrityError("company save failed")):
            with self.assertRaisesMessage(IntegrityError, "company save failed"):
                self.register_company()
        self.assertFalse(User.objects.exists())
        self.assertFalse(Company.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_duplicate_email_creates_no_company_for_existing_user(self):
        user = User.objects.create_user(email="ceg@example.com", name="Minta Elek", password=PASSWORD)
        response = self.register_company()
        self.assertRedirects(response, reverse("company_verification_sent"))
        self.assertFalse(Company.objects.exists())
        self.assertEqual(User.objects.get().pk, user.pk)
        self.assertEqual(User.objects.get().role, Role.USER)

    def test_pending_company_cannot_log_in_before_or_after_email_verification(self):
        self.register_company()
        self.assertEqual(self.login_as_company().status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)
        response = self.client.get(self.email_link())
        self.assertRedirects(response, reverse("login"))
        self.assertTrue(User.objects.get().email_verified)
        self.assertEqual(Company.objects.get().status, CompanyStatus.PENDING)
        self.assertEqual(self.login_as_company().status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_password_reset_does_not_unlock_pending_company(self):
        self.register_company()
        response = self.client.post(reverse("password_reset"), {"email": self.data["email"]})
        self.assertRedirects(response, reverse("password_reset_sent"))
        token_page = self.client.get(self.email_link())
        new_password = "Another-strong-714"
        response = self.client.post(
            token_page["Location"], {"new_password1": new_password, "new_password2": new_password},
        )
        self.assertRedirects(response, reverse("login"))
        user = User.objects.get()
        self.assertTrue(user.check_password(new_password))
        self.assertTrue(user.email_verified)
        self.assertEqual(user.company.status, CompanyStatus.PENDING)
        self.assertEqual(self.login_as_company(new_password).status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_pending_sign_in_attempts_do_not_lock_out_company_after_approval(self):
        self.register_company()
        self.client.get(self.email_link())
        self.login_as_company("wrong-password")
        for _ in range(5):
            response = self.login_as_company()
            self.assertContains(response, "A cég fiókja jóváhagyás nélkül nem használható.")
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(AccessAttempt.objects.get().failures_since_start, 1)

        Company.objects.update(status=CompanyStatus.APPROVED)
        self.assertRedirects(self.login_as_company(), reverse("home"))

    def test_only_an_approved_and_verified_company_can_log_in(self):
        self.register_company()
        company = Company.objects.get()
        Company.objects.filter(pk=company.pk).update(status=CompanyStatus.APPROVED)
        self.assertEqual(self.login_as_company().status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)

        self.client.get(self.email_link())
        Company.objects.filter(pk=company.pk).update(status=CompanyStatus.REJECTED)
        self.assertEqual(self.login_as_company().status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)

        Company.objects.filter(pk=company.pk).update(status=CompanyStatus.APPROVED)
        self.assertRedirects(self.login_as_company(), reverse("home"))
        self.assertEqual(self.client.session[SESSION_KEY], str(company.user_id))

        Company.objects.filter(pk=company.pk).update(status=CompanyStatus.REJECTED)
        self.assertFalse(self.client.get(reverse("home")).wsgi_request.user.is_authenticated)

    def test_company_role_without_company_is_blocked(self):
        User.objects.create_user(email=self.data["email"], name="Minta Elek", password=PASSWORD, role=Role.COMPANY)
        self.assertEqual(self.login_as_company().status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)
