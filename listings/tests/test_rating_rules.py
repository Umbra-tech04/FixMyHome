from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from listings import ratings
from listings.models import Job, Rating
from listings.tests.test_job_confirm import finish_job
from listings.tests.test_sprint1 import make_ad, make_master, make_user


def job_for(owner, master, title="Csöpög a csap"):
    ad = make_ad(owner)
    ad.title = title
    ad.save(update_fields=["title"])
    ad.choose(master)
    return Job.objects.get(ad=ad)


def done_job(owner, master, title="Csöpög a csap"):
    job = job_for(owner, master, title)
    return finish_job(job)


class RatingRulesBase(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.stranger = make_user("dani@example.com")
        self.master = make_master("bela@example.com")


class CanRateTests(RatingRulesBase):
    def test_open_job_cannot_be_rated(self):
        job = job_for(self.owner, self.master)
        self.assertFalse(ratings.can_rate(self.owner, job))
        rating = Rating(job=job, stars=5, author=self.owner)
        with self.assertRaises(ValidationError):
            rating.full_clean()

    def test_done_job_can_be_rated_by_the_owner_only(self):
        job = done_job(self.owner, self.master)
        self.assertTrue(ratings.can_rate(self.owner, job))
        self.assertFalse(ratings.can_rate(self.master, job))
        self.assertFalse(ratings.can_rate(self.stranger, job))

    def test_one_rating_per_job(self):
        job = done_job(self.owner, self.master)
        Rating.objects.create(job=job, stars=5, comment="", author=self.owner)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Rating.objects.create(job=job, stars=4, comment="", author=self.owner)
        self.assertFalse(ratings.can_rate(self.owner, job))


class EditWindowTests(RatingRulesBase):
    def setUp(self):
        super().setUp()
        job = done_job(self.owner, self.master)
        self.rating = Rating.objects.create(job=job, stars=5, comment="", author=self.owner)
        self.created = Rating.objects.get(pk=self.rating.pk).created_at

    def test_editable_within_48_hours(self):
        self.assertTrue(self.rating.is_editable(now=self.created + timedelta(hours=47)))

    def test_not_editable_after_48_hours(self):
        self.assertFalse(self.rating.is_editable(now=self.created + timedelta(hours=49)))

    def test_boundary_is_exactly_the_edit_window(self):
        self.assertEqual(ratings.EDIT_WINDOW, timedelta(hours=48))
        self.assertFalse(self.rating.is_editable(now=self.created + ratings.EDIT_WINDOW))


class ValidationRulesTests(RatingRulesBase):
    def setUp(self):
        super().setUp()
        self.job = done_job(self.owner, self.master)

    def test_comment_of_501_characters_is_rejected_by_model_and_database(self):
        too_long = "a" * 501
        with self.assertRaises(ValidationError):
            Rating(job=self.job, stars=5, comment=too_long, author=self.owner).full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Rating.objects.create(job=self.job, stars=5, comment=too_long, author=self.owner)

    def test_comment_of_500_characters_is_accepted(self):
        self.assertEqual(ratings.RATING_COMMENT_MAX, 500)
        Rating(job=self.job, stars=5, comment="a" * 500, author=self.owner).full_clean()

    def test_stars_zero_and_six_are_rejected_by_model_and_database(self):
        for bad in (0, 6):
            with self.assertRaises(ValidationError):
                Rating(job=self.job, stars=bad, comment="", author=self.owner).full_clean()
            with self.assertRaises(IntegrityError), transaction.atomic():
                Rating.objects.create(job=self.job, stars=bad, comment="", author=self.owner)


class AverageTests(RatingRulesBase):
    def test_average_and_count_per_master(self):
        for stars in (5, 4, 3):
            job = done_job(self.owner, self.master, title=f"Munka {stars}")
            Rating.objects.create(job=job, stars=stars, comment="", author=self.owner)
        summary = ratings.summary(self.master)
        self.assertEqual(summary.average, 4.0)
        self.assertEqual(summary.count, 3)

    def test_other_masters_ratings_do_not_count(self):
        job = done_job(self.owner, self.master)
        Rating.objects.create(job=job, stars=5, comment="", author=self.owner)
        other = make_master("cili@example.com")
        other_job = done_job(self.owner, other, title="Mási munka")
        Rating.objects.create(job=other_job, stars=1, comment="", author=self.owner)
        summary = ratings.summary(self.master)
        self.assertEqual((summary.average, summary.count), (5.0, 1))
