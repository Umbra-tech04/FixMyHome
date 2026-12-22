"""US-3: the page where the ad's owner rates the finished job."""

from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from accounts.models import Role
from listings import ratings
from listings.models import Job, Rating
from listings.tests.test_ratings import done_job
from listings.tests.test_sprint1 import make_ad, make_master, make_user


class RateJobTests(TestCase):
    def setUp(self):
        self.addCleanup(translation.activate, settings.LANGUAGE_CODE)
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.job = done_job(self.owner, self.master)
        self.url = reverse("listings:rate_job", args=[self.job.pk])
        self.ad_url = reverse("listings:ad_detail", args=[self.job.ad_id])
        self.client.force_login(self.owner)

    def rate(self, stars=5, comment="Gyors munka."):
        return self.client.post(self.url, {"stars": stars, "comment": comment})

    def expire(self):
        Rating.objects.update(created_at=timezone.now() - ratings.EDIT_WINDOW - timedelta(minutes=1))

    def test_the_owner_rates_the_job(self):
        self.assertContains(self.client.get(self.ad_url), f'href="{self.url}"')
        self.assertContains(self.client.get(self.url), 'type="radio"', count=5)
        self.assertRedirects(self.rate(4, "Gyors munka."), self.ad_url)
        rating = Rating.objects.get()
        self.assertEqual((rating.job, rating.author, rating.stars, rating.comment), (self.job, self.owner, 4, "Gyors munka."))
        self.assertEqual(ratings.summary(self.master).average, 4)
        page = self.client.get(self.ad_url)
        self.assertContains(page, "Az értékelésed:")
        self.assertContains(page, "Gyors munka.")
        self.assertContains(page, "Értékelés szerkesztése")

    def test_the_comment_is_optional_but_the_stars_are_not(self):
        response = self.client.post(self.url, {"comment": "Csak szöveg."})
        self.assertContains(response, "Válaszd ki, hány csillagot adsz.")
        self.assertContains(response, "Csak szöveg.")
        self.assertFalse(Rating.objects.exists())
        self.assertRedirects(self.rate(3, ""), self.ad_url)

    def test_bad_stars_and_a_too_long_comment_are_refused(self):
        for stars in (0, 6, "x", "4.5"):
            self.assertContains(self.rate(stars), "Válaszd ki, hány csillagot adsz.")
        self.assertContains(self.rate(5, "x" * 501), "field-error")
        self.assertFalse(Rating.objects.exists())

    def test_a_line_break_counts_as_one_character(self):
        self.assertRedirects(self.rate(5, "a" * 249 + "\r\n" + "b" * 250), self.ad_url)
        self.assertEqual(len(Rating.objects.get().comment), 500)

    def test_editing_within_48_hours_keeps_one_rating_and_its_time(self):
        self.rate(2, "Lassú.")
        created = Rating.objects.get().created_at
        page = self.client.get(self.url)
        self.assertContains(page, "Eddig módosíthatod")
        self.assertContains(page, "Lassú.")
        self.assertRedirects(self.rate(5, "Mégis jó."), self.ad_url)
        rating = Rating.objects.get()
        self.assertEqual((rating.stars, rating.comment, rating.created_at), (5, "Mégis jó.", created))

    def test_no_editing_after_48_hours(self):
        self.rate(2, "Lassú.")
        self.expire()
        self.assertRedirects(self.client.get(self.url), self.ad_url)
        self.assertRedirects(self.rate(5, "Mégis jó."), self.ad_url)
        self.assertEqual(Rating.objects.get().stars, 2)
        page = self.client.get(self.ad_url)
        self.assertContains(page, "Az értékelésed:")
        self.assertNotContains(page, self.url)

    def test_an_unfinished_job_cannot_be_rated(self):
        ad = make_ad(self.owner)
        ad.choose(self.master)
        job = Job.objects.get(ad=ad)
        url = reverse("listings:rate_job", args=[job.pk])
        for status in (Job.Status.ASSIGNED, Job.Status.IN_PROGRESS, Job.Status.DISPUTED):
            Job.objects.filter(pk=job.pk).update(status=status)
            self.assertNotContains(self.client.get(reverse("listings:ad_detail", args=[ad.pk])), url)
            self.assertEqual(self.client.post(url, {"stars": 5}).status_code, 302)
        self.assertFalse(Rating.objects.exists())

    def test_only_the_owner_can_rate(self):
        for user, status in ((make_user("cili@example.com"), 404), (self.master, 403),
                             (make_user("ugyfel@example.com", Role.SUPPORT), 403)):
            self.client.force_login(user)
            self.assertEqual(self.rate().status_code, status)
        self.client.logout()
        self.assertIn(reverse("login"), self.rate().url)
        self.assertFalse(Rating.objects.exists())

    def test_the_master_has_no_rating_button(self):
        self.client.force_login(self.master)
        self.assertNotContains(self.client.get(self.ad_url), self.url)

    def test_a_parallel_double_click_is_no_error_page(self):
        with mock.patch.object(Rating, "save", side_effect=IntegrityError):
            self.assertRedirects(self.rate(), self.ad_url)

    def test_the_comment_is_escaped(self):
        self.rate(5, "<script>alert(1)</script>")
        self.assertNotContains(self.client.get(self.ad_url), "<script>alert(1)</script>")

    def test_the_page_is_serbian_too(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"
        page = self.client.get(self.url)
        for text in ("Koliko zvezdica daješ?", "Mišljenje o majstoru", "Pošalji ocenu", "Majstor: <strong>bela</strong>"):
            self.assertContains(page, text)
        self.assertNotContains(page, "csillag")
