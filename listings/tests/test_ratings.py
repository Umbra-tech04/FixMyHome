from django.db import IntegrityError, transaction
from django.db.models import F
from django.test import TestCase
from django.urls import reverse

from listings import ratings
from listings.models import Application, Job, Rating
from listings.templatetags.fmh import rating as rating_tag, stars
from listings.tests.test_job_confirm import finish_job
from listings.tests.test_seed_demo import SeedTestCase
from listings.tests.test_sprint1 import make_ad, make_master, make_user


def done_job(owner, master, title="Csöpög a csap"):
    ad = make_ad(owner)
    ad.title = title
    ad.save(update_fields=["title"])
    ad.choose(master)
    return finish_job(Job.objects.get(ad=ad))


def rate(job, stars_given, comment=""):
    return Rating.objects.create(job=job, stars=stars_given, comment=comment)


class RatingModelTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.job = done_job(self.owner, self.master)

    def test_stars_are_between_one_and_five(self):
        for bad in (0, 6):
            with self.assertRaises(IntegrityError), transaction.atomic():
                rate(self.job, bad)

    def test_one_rating_per_job(self):
        rate(self.job, 5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            rate(self.job, 4)

    def test_summary_counts_from_the_table(self):
        self.assertEqual(ratings.summary(self.master), ratings.NO_RATING)
        rate(self.job, 5)
        rate(done_job(self.owner, self.master, "Második"), 4)
        summary = ratings.summary(self.master)
        self.assertEqual((summary.average, summary.count), (4.5, 2))
        other = make_master("cili@example.com")
        self.assertEqual(ratings.summaries([self.master.pk, other.pk])[other.pk].count, 0)

    def test_the_tag_texts(self):
        self.assertIn("Még nincs értékelés", rating_tag(ratings.NO_RATING))
        text = rating_tag(ratings.RatingSummary(4.5, 2))
        self.assertIn("4,5", text)
        self.assertIn("2 értékelés", text)
        self.assertEqual(stars(4), "★★★★☆")


class RatingPagesTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.job = done_job(self.owner, self.master)
        self.client.force_login(self.owner)

    def profile(self):
        return self.client.get(reverse("listings:master_detail", args=[self.master.pk]))

    def nearby(self):
        session = self.client.session
        session["location"] = {"lat": 46.1003, "lng": 19.6656, "text": "Szabadka"}
        session.save()
        return self.client.get(reverse("listings:nearby_masters"))

    def test_without_ratings_the_old_text_stays(self):
        self.assertContains(self.profile(), "Még nincs értékelés", count=2)
        self.assertContains(self.nearby(), "Még nincs értékelés")

    def test_the_profile_shows_the_average_and_the_latest_ratings(self):
        rate(self.job, 4, "Gyors és pontos.")
        response = self.profile()
        self.assertContains(response, "4,0")
        self.assertContains(response, "1 értékelés")
        self.assertContains(response, "Értékelések (1)")
        self.assertContains(response, "Gyors és pontos.")
        self.assertContains(response, "★★★★☆")
        self.assertNotContains(response, "Még nincs értékelés")

    def test_a_new_rating_updates_the_average_everywhere_at_once(self):
        rate(self.job, 5)
        self.assertContains(self.profile(), "5,0")
        self.assertContains(self.nearby(), "5,0")
        rate(done_job(self.owner, self.master, "Második munka"), 2)
        for response in (self.profile(), self.nearby()):
            self.assertContains(response, "3,5")
            self.assertContains(response, "2 értékelés")

    def test_the_applicants_show_the_average(self):
        rate(self.job, 3)
        ad = make_ad(self.owner)
        Application.objects.create(ad=ad, master=self.master, message="Vállalom.")
        Application.objects.create(ad=ad, master=make_master("cili@example.com"), message="Én is.")
        response = self.client.get(reverse("listings:ad_detail", args=[ad.pk]))
        self.assertContains(response, "3,0")
        self.assertContains(response, "Még nincs értékelés")

    def test_the_rating_of_a_job_is_only_on_its_master(self):
        rate(self.job, 1)
        other = make_master("cili@example.com")
        response = self.client.get(reverse("listings:master_detail", args=[other.pk]))
        self.assertNotContains(response, "1,0")


class RatingSeedTests(SeedTestCase):
    def test_seed_rates_the_done_demo_job_once(self):
        self.seed()
        self.seed()
        self.assertEqual(Rating.objects.count(), 4)
        rating = Rating.objects.get(job__ad__title="Villanyóra-szekrény cseréje")
        self.assertEqual(rating.stars, 5)
        self.assertFalse(Rating.objects.exclude(author=F("job__ad__owner")).exists())
