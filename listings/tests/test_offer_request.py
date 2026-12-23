from django.core import mail
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.models import Ad, Category
from listings.tests.test_sprint1 import make_master, make_user


def create_url(master=None, category=None):
    url = reverse("listings:ad_create")
    params = []
    if category:
        params.append(f"kat={category.pk}")
    if master:
        params.append(f"mester={master.pk}")
    return url + ("?" + "&".join(params) if params else "")


class OfferRequestTests(TestCase):
    def setUp(self):
        self.master = make_master("bela@example.com")
        self.customer = make_user("anna@example.com")
        self.plumbing = Category.objects.get(name="Vízszerelő")
        self.client.force_login(self.customer)

    def post_ad(self, **extra):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("listings:ad_create"), {
                "title": "Csöpög a csap", "description": "Folyik a konyhai csap.", "category": self.plumbing.pk,
                "location_text": "Szabadka", **extra,
            })

    def test_the_button_on_the_list_carries_the_master(self):
        session = self.client.session
        session["location"] = {"lat": 46.1003, "lng": 19.6656, "text": "Szabadka"}
        session.save()
        response = self.client.get(reverse("listings:nearby_masters"))
        self.assertContains(response, f"mester={self.master.pk}")

    def test_the_master_profile_has_the_button(self):
        response = self.client.get(reverse("listings:master_detail", args=[self.master.pk]))
        self.assertContains(response, f"kat={self.plumbing.pk}&amp;mester={self.master.pk}")

    def test_the_form_shows_whom_the_offer_is_asked_from(self):
        response = self.client.get(create_url(self.master, self.plumbing))
        self.assertContains(response, "Ajánlatot kérsz tőle")
        self.assertContains(response, "<b>bela</b>")
        self.assertContains(response, f'<input type="hidden" name="mester" value="{self.master.pk}">', html=True)

    def test_the_page_is_an_offer_request_not_a_plain_ad_form(self):
        """#110: the button must not look like it dropped the user on the ad posting page."""
        html = self.client.get(create_url(self.master, self.plumbing)).content.decode()
        self.assertInHTML('<h1 class="page-title">Ajánlatkérés</h1>', html)
        self.assertInHTML('<button type="submit" class="btn btn-primary btn-block">Ajánlatkérés elküldése</button>', html)
        self.assertInHTML(
            f'<a class="btn btn-ghost" href="{reverse("listings:master_detail", args=[self.master.pk])}">Mégse</a>', html)
        self.assertIn("más mesterek is jelentkezhetnek", html)  # the request is still a public ad: say so
        self.assertNotIn("Mi a gond otthon?", html)
        self.assertNotIn('aria-current="page">Hirdetés feladása', html)

    def test_the_plain_ad_form_keeps_its_own_labels(self):
        html = self.client.get(create_url()).content.decode()
        self.assertInHTML('<h1 class="page-title">Mi a gond otthon?</h1>', html)
        self.assertInHTML('<button type="submit" class="btn btn-primary btn-block">Hirdetés feladása</button>', html)
        self.assertIn('aria-current="page">Hirdetés feladása', html)

    def test_posting_tells_the_master(self):
        response = self.post_ad(mester=self.master.pk)
        ad = Ad.objects.get()
        self.assertRedirects(response, reverse("listings:ad_detail", args=[ad.pk]), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["bela@example.com"])
        self.assertIn("Csöpög a csap", mail.outbox[0].body)
        self.assertIn(reverse("listings:ad_detail", args=[ad.pk]), mail.outbox[0].body)
        self.assertIn("értesítést kapott", self.client.get(response.url).content.decode())

    def test_an_invalid_form_keeps_the_master(self):
        response = self.client.post(reverse("listings:ad_create"), {"title": "", "mester": self.master.pk})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ajánlatot kérsz tőle")
        self.assertContains(response, "Ajánlatkérés elküldése")
        self.assertEqual(len(mail.outbox), 0)

    def test_without_a_master_nothing_changes(self):
        self.assertNotContains(self.client.get(create_url(category=self.plumbing)), "Ajánlatot kérsz tőle")
        self.post_ad()
        self.assertEqual(len(mail.outbox), 0)

    def test_an_unknown_inactive_or_non_master_id_is_ignored(self):
        inactive = make_master("cili@example.com")
        inactive.is_active = False
        inactive.save()
        other_customer = make_user("dora@example.com", Role.USER)
        for value in ("999", "abc", inactive.pk, other_customer.pk):
            self.assertNotContains(self.client.get(reverse("listings:ad_create") + f"?mester={value}"),
                                   "Ajánlatot kérsz tőle")
            self.post_ad(mester=value)
        self.assertEqual(len(mail.outbox), 0)
