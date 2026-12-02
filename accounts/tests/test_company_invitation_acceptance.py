import re
from datetime import timedelta
from urllib.parse import urlsplit

from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import resolve, reverse
from django.utils import timezone

from accounts.models import Company, CompanyInvitation, CompanyStatus, MasterProfile, Role, User
from accounts.tests.test_registration import PASSWORD, master_data
from listings.models import Category


class CompanyInvitationAcceptanceTests(TestCase):
    recipient = "invited@example.com"
    list_url = reverse("company_invitation_list")
    profile_url = reverse("listings:master_profile")

    @classmethod
    def setUpTestData(cls):
        cls.company = cls.create_company("Minta")
        cls.other_company = cls.create_company("Másik", email="other-company@example.com")
        cls.profession = Category.objects.get(name="Vízszerelő")

    @staticmethod
    def create_company(name, email="company@example.com"):
        owner = User.objects.create_user(email=email, name="Céges Kapcsolattartó", role=Role.COMPANY, password=PASSWORD)
        return Company.objects.create(
            user=owner, status=CompanyStatus.APPROVED, name=f"{name} Építő Kft.", tax_number="012345678",
            registered_office="Szabadka", contact_person=owner.name,
        )

    def setUp(self):
        cache.clear()
        self.company_client = Client()
        self.company_client.force_login(self.company.user)
        self.detail_url, self.accept_url, self.invitation = self.send_invitation()

    @staticmethod
    def last_email_url(path_prefix):
        url = next(
            urlsplit(link)
            for link in re.findall(r"^https?://\S+", mail.outbox[-1].body, re.MULTILINE)
            if urlsplit(link).path.startswith(path_prefix)
        )
        return url.path + (f"?{url.query}" if url.query else "")

    def send_invitation(self, company_client=None, company=None):
        company_client = company_client or self.company_client
        company = company or self.company
        self.assertRedirects(company_client.post(self.list_url, {"email": " INVITED@Example.com "}), self.list_url)
        self.assertEqual(mail.outbox[-1].to, [self.recipient])
        detail_url = self.last_email_url("/mestermeghivo/")
        token = resolve(detail_url).kwargs["token"]
        return detail_url, reverse("company_invitation_accept", args=[token]), CompanyInvitation.objects.get(company=company)

    def create_master(self, email=None, **fields):
        user = User.objects.create_user(
            email=email or self.recipient, name="Meghívott Mester", password=PASSWORD, role=Role.MASTER, **fields,
        )
        profile = MasterProfile.objects.create(
            user=user, profession=self.profession, service_area="Szabadka", contact="+38160222333",
        )
        return user, profile

    def sign_in(self, client, login_url, email=None):
        form = client.get(login_url).context
        return client.post(login_url, {
            "username": email or self.recipient, "password": PASSWORD, "next": form["next"],
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
        })

    def assert_unconsumed(self):
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.accepted_at)
        self.assertFalse(self.company.masters.exists())

    def assert_membership_visible(self, client, profile):
        profile.refresh_from_db()
        self.invitation.refresh_from_db()
        self.assertEqual(profile.company, self.company)
        self.assertIsNotNone(self.invitation.accepted_at)
        self.assertContains(client.get(self.profile_url), self.company.name)
        roster = self.company_client.get(self.list_url)
        self.assertEqual(list(roster.context["masters"]), [profile])
        self.assertContains(roster, profile.user.name)

    def test_existing_master_opens_email_logs_in_and_accepts_exactly_once(self):
        user, profile = self.create_master()
        User.objects.filter(pk=user.pk).update(email="Invited@EXAMPLE.com")
        client = Client(enforce_csrf_checks=True)
        detail = client.get(self.detail_url)
        self.assertContains(detail, self.company.name)
        self.assert_unconsumed()
        self.assertRedirects(self.sign_in(client, detail.context["login_url"]), self.detail_url)
        self.assertContains(client.get(self.detail_url), "Meghívó elfogadása")
        self.assertEqual(client.get(self.accept_url).status_code, 405)
        self.assertEqual(client.post(self.accept_url).status_code, 403)
        self.assert_unconsumed()

        # Legacy imports may leave whitespace, which is ignored when matching a signed-in account.
        User.objects.filter(pk=user.pk).update(email=" Invited@EXAMPLE.com ")
        data = {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}
        self.assertRedirects(client.post(self.accept_url, data), self.profile_url)
        self.assert_membership_visible(client, profile)
        original_timestamp = self.invitation.accepted_at
        self.assertContains(client.post(self.accept_url, data), "már felhasználták", status_code=404)
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.accepted_at, original_timestamp)

    def test_new_master_registers_confirms_in_a_fresh_browser_and_accepts(self):
        signup_client = Client()
        register_url = signup_client.get(self.detail_url).context["register_url"]
        self.assertContains(signup_client.get(register_url), self.company.name)
        response = signup_client.post(register_url, master_data(email="tampered@example.com", role=Role.USER), follow=True)
        self.assertContains(response, "Elküldtük a levelet")
        user = User.objects.get(email=self.recipient)
        self.assertEqual(user.role, Role.MASTER)
        self.assertFalse(user.email_verified)
        self.assertFalse(User.objects.filter(email="tampered@example.com").exists())
        self.assertEqual(mail.outbox[-1].to, [self.recipient])
        self.assert_unconsumed()

        client = Client()
        confirmation = client.get(self.last_email_url("/email-megerosites/"))
        user.refresh_from_db()
        self.assertTrue(user.email_verified)
        self.assertNotIn("_auth_user_id", client.session)
        self.assertRedirects(self.sign_in(client, confirmation.url), self.detail_url)
        self.assert_unconsumed()
        self.assertRedirects(client.post(self.accept_url), self.profile_url)
        self.assert_membership_visible(client, user.master_profile)

        visitor = Client()
        visitor.force_login(User.objects.create_user(email="customer@example.com", name="Ügyfél"))
        visitor.post(reverse("listings:save_location"), {"location_text": "Szabadka"})
        self.assertContains(visitor.get(reverse("listings:nearby_masters")), self.company.name)

    def test_wrong_address_and_wrong_role_cannot_accept(self):
        wrong_address, _ = self.create_master(email="other@example.com")
        wrong_role = User.objects.create_user(email=self.recipient, name="Meghívott Ügyfél", role=Role.USER)
        for user, message in ((wrong_address, "másik e-mail-címre"), (wrong_role, "csak mesterfiókkal")):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertContains(self.client.get(self.detail_url), message)
                self.assertContains(self.client.post(self.accept_url), message, status_code=403)
                self.assert_unconsumed()

    def test_registration_cannot_convert_an_existing_customer(self):
        customer = User.objects.create_user(email=self.recipient, name="Meghívott Ügyfél", role=Role.USER, password=PASSWORD)
        register_url = self.client.get(self.detail_url).context["register_url"]
        self.client.post(register_url, master_data())
        customer.refresh_from_db()
        self.assertEqual(customer.role, Role.USER)
        self.assertFalse(MasterProfile.objects.filter(user=customer).exists())
        self.assert_unconsumed()

    def test_unverified_master_can_resend_confirmation_and_resume_the_invitation(self):
        self.create_master(email_verified=False)
        login_url = self.client.get(self.detail_url).context["login_url"]
        failed_login = self.sign_in(self.client, login_url)
        resend_url = reverse("resend_verification", query={"invitation": resolve(self.detail_url).kwargs["token"]})
        self.assertContains(failed_login, resend_url)
        self.assertEqual(self.client.get(resend_url).context["form"]["email"].value(), self.recipient)
        self.client.post(resend_url, {"email": self.recipient})
        confirmation = self.client.get(self.last_email_url("/email-megerosites/"))
        self.assertRedirects(confirmation, login_url)
        self.assert_unconsumed()

    def test_malformed_continuation_cannot_create_an_account(self):
        query = {"invitation": "/invalid/"}
        response = self.client.post(reverse("register", query=query), master_data())
        self.assertContains(response, "Érvénytelen meghívólink", status_code=404)
        self.assertFalse(User.objects.filter(role=Role.MASTER).exists())
        self.assertEqual(self.client.get(reverse("verification_sent", query=query)).status_code, 200)

    def test_terminal_and_invalid_links_show_distinct_messages_on_get_and_post(self):
        user, _ = self.create_master()
        self.client.force_login(user)
        now = timezone.now()
        for fields, message in (
            ({"expires_at": now - timedelta(seconds=1)}, "meghívó lejárt"),
            ({"revoked_at": now}, "visszavonta ezt a meghívót"),
            ({"accepted_at": now}, "már felhasználták"),
        ):
            with self.subTest(fields=fields):
                CompanyInvitation.objects.filter(pk=self.invitation.pk).update(
                    **{"expires_at": now + timedelta(days=1), "revoked_at": None, "accepted_at": None, **fields},
                )
                self.assertContains(self.client.get(self.detail_url), message, status_code=404)
                self.assertContains(self.client.post(self.accept_url), message, status_code=404)
        self.assertContains(self.client.get(reverse("company_invitation_detail", args=["unknown"])),
                            "Érvénytelen meghívólink", status_code=404)
        self.assertContains(self.client.post(reverse("company_invitation_accept", args=["unknown"])),
                            "Érvénytelen meghívólink", status_code=404)
        self.assertFalse(self.company.masters.exists())

    def test_company_must_still_be_approved_and_active_on_post(self):
        user, _ = self.create_master()
        self.client.force_login(user)
        self.assertContains(self.client.get(self.detail_url), "Meghívó elfogadása")
        for status, active in ((CompanyStatus.REJECTED, True), (CompanyStatus.APPROVED, False)):
            with self.subTest(status=status, active=active):
                Company.objects.filter(pk=self.company.pk).update(status=status)
                User.objects.filter(pk=self.company.user_id).update(is_active=active)
                self.assertContains(self.client.post(self.accept_url), "cég jelenleg nem aktív", status_code=404)
                self.assert_unconsumed()

    def test_existing_membership_is_preserved(self):
        user, profile = self.create_master()
        self.client.force_login(user)
        for company, message in ((self.other_company, "másik céghez tartozol"), (self.company, "ehhez a céghez tartozol")):
            with self.subTest(company=company):
                MasterProfile.objects.filter(pk=profile.pk).update(company=company)
                self.assertContains(self.client.post(self.accept_url), message, status_code=403)
                profile.refresh_from_db()
                self.invitation.refresh_from_db()
                self.assertEqual(profile.company, company)
                self.assertIsNone(self.invitation.accepted_at)
