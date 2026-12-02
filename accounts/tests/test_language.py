"""User.language: kept up to date from the language the user browses in, and used for the e-mails other people
trigger (a company decision, an invitation; the moved job's e-mail is tested in listings test_job_reschedule)."""

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from accounts.invitations import issue_company_invitation
from accounts.models import Company, CompanyStatus, Role, User

PASSWORD = "Jelszo-12345"


def make(email, role=Role.USER, language="hu"):
    return User.objects.create_user(email=email, password=PASSWORD, name="Minta Elek", role=role, language=language)


def company_of(user):
    return Company.objects.create(user=user, name="Minta DOO", tax_number="012345678",
                                  registered_office="Szabadka", contact_person="Minta Elek")


class RememberLanguageTests(TestCase):
    def test_switching_the_language_is_remembered_for_the_logged_in_user(self):
        user = make("anna@example.com")
        self.client.force_login(user)
        self.client.post(reverse("set_language"), {"language": "sr-latn", "next": "/"})
        self.client.get(reverse("register"))
        user.refresh_from_db()
        self.assertEqual(user.language, "sr-latn")

    def test_an_account_registered_in_serbian_gets_serbian(self):
        cache.clear()
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"
        self.client.post(reverse("register_company"), {
            "company_name": "Minta DOO", "tax_number": "012345678", "registered_office": "Szabadka",
            "contact_person": "Minta Elek", "email": "ceg@example.com", "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertEqual(User.objects.get(email="ceg@example.com").language, "sr-latn")

    def test_outside_a_request_the_default_is_the_site_language(self):
        translation.deactivate()  # what a management command (seed_demo, createsuperuser) runs with
        self.assertEqual(User.objects.create_user(email="x@example.com", password=PASSWORD, name="X").language, "hu")


class RecipientLanguageTests(TestCase):
    def test_the_company_decision_is_in_the_companys_language_not_the_supports(self):
        company = company_of(make("ceg@example.com", Role.COMPANY, language="sr-latn"))
        self.client.force_login(make("ugyfel@example.com", Role.SUPPORT))  # browses in Hungarian
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("company_approve", args=[company.pk]))
        self.assertEqual(mail.outbox[-1].to, ["ceg@example.com"])
        self.assertEqual(mail.outbox[-1].subject, "Registracija tvoje firme je odobrena")

    def test_an_invitation_is_in_the_invited_masters_language_or_else_the_companys(self):
        company = company_of(make("ceg@example.com", Role.COMPANY))
        company.status = CompanyStatus.APPROVED
        company.save()
        make("mester@example.com", Role.MASTER, language="sr-latn")
        request = self.client.get(reverse("register")).wsgi_request  # a Hungarian request of the company
        issue_company_invitation(request, company, "mester@example.com")
        self.assertIn("Pozivnica za majstore", mail.outbox[-1].subject)
        issue_company_invitation(request, company, "uj@example.com")  # no account yet: the company's language
        self.assertIn("Mestermeghívó", mail.outbox[-1].subject)
