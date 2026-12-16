from datetime import timedelta

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from listings import ratings
from listings.models import Job, Rating
from listings.tests.test_ratings import done_job
from listings.tests.test_sprint1 import make_ad, make_master, make_user


class RatingRulesTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.job = done_job(self.owner, self.master)

    def new(self, **fields):
        return Rating(job=self.job, author=self.owner, stars=4, **fields)

    def test_the_names_exist(self):
        self.assertEqual(ratings.RATING_COMMENT_MAX, 500)
        self.assertEqual(ratings.EDIT_WINDOW, timedelta(hours=48))

    def test_the_owner_can_rate_a_done_job_once(self):
        self.assertTrue(ratings.can_rate(self.owner, self.job))
        self.new().save()
        self.assertFalse(ratings.can_rate(self.owner, self.job))

    def test_nobody_else_can_rate(self):
        for user in (self.master, make_user("cili@example.com"), AnonymousUser(), None):
            self.assertFalse(ratings.can_rate(user, self.job))

    def test_an_unfinished_job_cannot_be_rated(self):
        ad = make_ad(self.owner)
        ad.choose(self.master)
        job = Job.objects.get(ad=ad)
        self.assertFalse(ratings.can_rate(self.owner, job))
        with self.assertRaisesMessage(ValidationError, "Csak lezárt munkát lehet értékelni."):
            Rating(job=job, author=self.owner, stars=3).full_clean()

    def test_only_the_owner_can_be_the_author(self):
        for author in (self.master, None):
            with self.assertRaises(ValidationError):
                Rating(job=self.job, author=author, stars=3).full_clean()
        self.new().full_clean()

    def test_stars_are_validated(self):
        for bad in (0, 6):
            with self.assertRaises(ValidationError) as caught:
                Rating(job=self.job, author=self.owner, stars=bad).full_clean()
            self.assertIn("stars", caught.exception.error_dict)

    def test_the_comment_limit(self):
        self.new(comment="é" * 500).full_clean()
        with self.assertRaises(ValidationError) as caught:
            self.new(comment="x" * 501).full_clean()
        self.assertIn("comment", caught.exception.error_dict)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.new(comment="x" * 501).save()
        self.new(comment="é" * 500).save()

    def test_is_editable_for_48_hours(self):
        rating = self.new()
        rating.save()
        start = rating.created_at
        self.assertTrue(rating.is_editable())
        self.assertTrue(rating.is_editable(start + timedelta(hours=47, minutes=59)))
        self.assertFalse(rating.is_editable(start + timedelta(hours=48)))
        self.assertFalse(rating.is_editable(timezone.now() + timedelta(days=3)))
