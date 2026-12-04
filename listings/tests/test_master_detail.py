"""Mester és cég adatlapja (US-6, 2. sprint): a mester adatlapján a profilkép, a név, a szakmák, a képzettség, a
bemutatkozás, hol dolgozik és a cége (linkkel a cég oldalára), a korábbi (lezárt) munkái a hirdetés képeivel és a
referenciaképei; a cég oldalán a cég mesterei. A közeli mesterek listájából (így a térképről is) és a jelentkezők
közül is el lehet jutni ide."""

from datetime import timedelta

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import Company, CompanyStatus, MasterProfile, Role, User
from listings.geo import CITIES
from listings.models import Ad, AdImage, Application, Job
from listings.tests.test_references import MEDIA, make_reference, picture
from listings.tests.test_sprint1 import make_ad, make_master, make_user


def make_company(name="Fix Kft.", status=CompanyStatus.APPROVED):
    owner = make_user(f"ceg{Company.objects.count()}@example.com", Role.COMPANY)
    return Company.objects.create(
        user=owner, name=name, tax_number="100000001", registered_office="Szabadka, Fő utca 1.",
        contact_person="Kovács Péter", status=status,
    )


def detail_url(master):
    return reverse("listings:master_detail", args=[master.pk])


@override_settings(MEDIA_ROOT=MEDIA)
class MasterDetailTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.master = make_master("bela@example.com", ["Vízszerelő", "Villanyszerelő"])
        MasterProfile.objects.filter(user=self.master).update(
            qualification="Okleveles vízszerelő", bio="20 éve szerelek.", company=self.company,
        )
        self.customer = make_user("anna@example.com")
        self.client.force_login(self.customer)

    def test_shows_the_profile_card(self):
        make_reference(self.master, "Fürdőszoba felújítás")
        response = self.client.get(detail_url(self.master))
        self.assertEqual(response.status_code, 200)
        for text in ("bela", "Vízszerelő", "Villanyszerelő", "Okleveles vízszerelő", "20 éve szerelek.",
                     "Szabadka", "Fürdőszoba felújítás", '<span class="avatar avatar-lg"'):
            self.assertContains(response, text)
        self.assertContains(response, f'<a href="{reverse("listings:company_detail", args=[self.company.pk])}">Fix Kft.</a>',
                            html=True)

    def test_without_optional_data_there_is_no_error(self):
        plain = make_master("cili@example.com")
        response = self.client.get(detail_url(plain))
        self.assertContains(response, "A mester még nem írt bemutatkozást.")
        self.assertContains(response, "Még nincs referenciakép.")
        self.assertNotContains(response, reverse("listings:company_detail", args=[self.company.pk]))

    def test_unapproved_company_is_not_linked(self):
        Company.objects.filter(pk=self.company.pk).update(status=CompanyStatus.PENDING)
        response = self.client.get(detail_url(self.master))
        self.assertContains(response, "Fix Kft.")
        self.assertNotContains(response, reverse("listings:company_detail", args=[self.company.pk]))

    def test_only_active_masters_have_a_card(self):
        self.assertEqual(self.client.get(detail_url(self.customer)).status_code, 404)
        User.objects.filter(pk=self.master.pk).update(is_active=False)
        self.assertEqual(self.client.get(detail_url(self.master)).status_code, 404)
        self.assertEqual(self.client.get(reverse("listings:master_detail", args=[9999])).status_code, 404)

    def test_every_logged_in_role_can_see_it_but_not_anonymous(self):
        for role in (Role.MASTER, Role.SUPPORT):
            self.client.force_login(make_user(f"{role}@example.com", role))
            self.assertEqual(self.client.get(detail_url(self.master)).status_code, 200)
        self.client.force_login(self.company.user)  # an approved company sees its masters' cards
        self.assertEqual(self.client.get(detail_url(self.master)).status_code, 200)
        self.client.logout()
        self.assertRedirects(self.client.get(detail_url(self.master)),
                             f"{reverse('login')}?next={detail_url(self.master)}", fetch_redirect_response=False)

    def test_nearby_list_and_map_link_to_the_card_and_the_company(self):
        session = self.client.session
        session["location"] = {"lat": CITIES["Szabadka"][0], "lng": CITIES["Szabadka"][1], "text": "Szabadka"}
        session.save()
        response = self.client.get(reverse("listings:nearby_masters"), {"r": 20})
        # The map's sheet is a copy of the list item, so the same link is there too.
        self.assertContains(response, f'href="{detail_url(self.master)}"')
        self.assertContains(response, f'href="{reverse("listings:company_detail", args=[self.company.pk])}"')

    def test_applicants_link_to_the_card(self):
        ad = make_ad(self.customer)
        Application.objects.create(ad=ad, master=self.master)
        response = self.client.get(reverse("listings:ad_detail", args=[ad.pk]))
        self.assertContains(response, f'href="{detail_url(self.master)}"')

    def test_own_profile_links_to_the_card(self):
        self.client.force_login(self.master)
        self.assertContains(self.client.get(reverse("listings:profile")), f'href="{detail_url(self.master)}"')


@override_settings(MEDIA_ROOT=MEDIA)
class PastJobsTests(TestCase):
    """Korábbi munkák az adatlapon (US-6): a lezárt munkák a hirdetés képeivel, értékelés helyett „Még nincs
    értékelés”; a még nem lezárt munkák és más mesterek munkái nem látszanak."""

    def setUp(self):
        self.master = make_master("bela@example.com")
        self.customer = make_user("anna@example.com")
        self.client.force_login(self.customer)

    def job(self, title, status=Job.Status.DONE, master=None, closed_at=None, images=0):
        ad = make_ad(self.customer, status=Ad.Status.DONE if status == Job.Status.DONE else Ad.Status.IN_PROGRESS)
        Ad.objects.filter(pk=ad.pk).update(title=title)
        for _ in range(images):
            AdImage.objects.create(ad=ad, image=picture())
        if status == Job.Status.DONE and closed_at is None:
            closed_at = timezone.now()
        return Job.objects.create(ad=ad, master=master or self.master, status=status, closed_at=closed_at)

    def test_closed_jobs_with_the_ad_pictures_newest_first(self):
        old = self.job("Régi csap", closed_at=timezone.now() - timedelta(days=30), images=1)
        new = self.job("Új bojler", images=6)
        response = self.client.get(detail_url(self.master))
        self.assertContains(response, "Korábbi munkák (2)")
        content = response.content.decode()
        self.assertLess(content.index("Új bojler"), content.index("Régi csap"))
        for picture_ in list(new.ad.images.all())[:4] + list(old.ad.images.all()):
            self.assertContains(response, picture_.image.url)
        self.assertNotContains(response, list(new.ad.images.all())[4].image.url)
        self.assertContains(response, '<li class="ref-more">+2</li>', html=True)
        self.assertContains(response, "Még nincs értékelés", count=3)  # the card and the two jobs

    def test_open_jobs_and_other_masters_jobs_are_left_out(self):
        self.job("Folyamatban lévő", status=Job.Status.IN_PROGRESS)
        self.job("Cili munkája", master=make_master("cili@example.com"))
        response = self.client.get(detail_url(self.master))
        self.assertContains(response, "Korábbi munkák (0)")
        self.assertContains(response, "Még nincs lezárt munkája az appban.")
        self.assertNotContains(response, "Folyamatban lévő")
        self.assertNotContains(response, "Cili munkája")

    def test_job_without_closing_date_or_pictures_shows_no_error(self):
        Job.objects.create(ad=make_ad(self.customer, status=Ad.Status.DONE), master=self.master,
                           status=Job.Status.DONE)
        response = self.client.get(detail_url(self.master))
        self.assertContains(response, "Korábbi munkák (1)")
        self.assertContains(response, "Csöpög a csap")

    def test_references_are_shown_too(self):
        make_reference(self.master, "Fürdőszoba felújítás")
        self.job("Új bojler")
        response = self.client.get(detail_url(self.master))
        self.assertContains(response, "Új bojler")
        self.assertContains(response, "Fürdőszoba felújítás")

    def test_no_extra_query_per_job(self):
        self.job("Első", images=2)
        self.client.get(detail_url(self.master))
        with CaptureQueriesContext(connection) as first:
            self.client.get(detail_url(self.master))
        self.job("Második", images=2)
        self.job("Harmadik", images=1)
        with self.assertNumQueries(len(first)):
            self.client.get(detail_url(self.master))


class CompanyDetailTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.url = reverse("listings:company_detail", args=[self.company.pk])
        self.bela = make_master("bela@example.com")
        self.cili = make_master("cili@example.com", "Villanyszerelő", available=False)
        MasterProfile.objects.filter(user__in=[self.bela, self.cili]).update(company=self.company)
        make_master("dora@example.com")  # not at the company
        self.client.force_login(make_user("anna@example.com"))

    def test_lists_the_companys_masters_with_links(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Fix Kft.")
        self.assertContains(response, "Szabadka, Fő utca 1.")
        self.assertContains(response, f'href="{detail_url(self.bela)}"')
        self.assertContains(response, f'href="{detail_url(self.cili)}"')
        self.assertNotContains(response, "dora")

    def test_inactive_masters_are_left_out(self):
        User.objects.filter(pk=self.cili.pk).update(is_active=False)
        self.assertNotContains(self.client.get(self.url), detail_url(self.cili))

    def test_company_without_masters(self):
        other = make_company("Üres Kft.")
        response = self.client.get(reverse("listings:company_detail", args=[other.pk]))
        self.assertContains(response, "A cégnek még nincs mestere.")

    def test_only_approved_active_companies_have_a_page(self):
        for status in (CompanyStatus.PENDING, CompanyStatus.REJECTED):
            Company.objects.filter(pk=self.company.pk).update(status=status)
            self.assertEqual(self.client.get(self.url).status_code, 404)
        Company.objects.filter(pk=self.company.pk).update(status=CompanyStatus.APPROVED)
        User.objects.filter(pk=self.company.user_id).update(is_active=False)
        self.assertEqual(self.client.get(self.url).status_code, 404)
