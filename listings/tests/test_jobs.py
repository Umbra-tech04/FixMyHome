"""listings.Job: the work done for an ad, from the master taking it to the owner closing it."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import Role, User
from listings.models import Ad, Category, Job

PASSWORD = "Jelszo-12345"


def make_user(email, role=Role.USER):
    return User.objects.create_user(email=email, password=PASSWORD, name="Teszt Elek", role=role)


def make_ad(owner, status=Ad.Status.OPEN, **fields):
    values = dict(
        owner=owner, title="Csöpög a csap", description="Folyik a konyhai csap.",
        category=Category.objects.get(name="Vízszerelő"), location_text="Szabadka", status=status,
    )
    return Ad.objects.create(**{**values, **fields})


class JobTestCase(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_user("mester@example.com", Role.MASTER)
        self.ad = make_ad(self.owner, Ad.Status.IN_PROGRESS, chosen_master=self.master)

    def make_job(self, **fields):
        return Job.objects.create(**{"ad": self.ad, "master": self.master, **fields})


class JobTransitionTests(JobTestCase):
    def test_new_job_is_assigned_with_no_dates_filled(self):
        job = self.make_job()
        self.assertEqual(job.status, Job.Status.ASSIGNED)
        self.assertEqual(job.get_status_display(), "Elvállalva")
        self.assertIsNotNone(job.created_at)
        for field in ("scheduled_at", "closed_at", "customer_confirmed_at", "master_confirmed_at"):
            self.assertIsNone(getattr(job, field), field)

    def test_only_forward_in_order(self):
        job = self.make_job()
        self.assertTrue(job.can_transition_to(Job.Status.IN_PROGRESS))
        self.assertFalse(job.can_transition_to(Job.Status.DONE))  # no skipping a step
        self.assertFalse(job.can_transition_to(Job.Status.ASSIGNED))
        job.status = Job.Status.IN_PROGRESS
        self.assertTrue(job.can_transition_to(Job.Status.DONE))
        self.assertFalse(job.can_transition_to(Job.Status.ASSIGNED))  # no going back
        self.assertFalse(job.can_transition_to(Job.Status.IN_PROGRESS))

    def test_done_is_final(self):
        job = self.make_job(status=Job.Status.DONE)
        for status in Job.Status.values:
            self.assertFalse(job.can_transition_to(status), status)

    def test_transition_to_sets_the_status(self):
        job = self.make_job()
        job.transition_to(Job.Status.IN_PROGRESS)
        self.assertEqual(job.status, Job.Status.IN_PROGRESS)

    def test_forbidden_transition_raises_a_readable_error_and_keeps_the_status(self):
        job = self.make_job()
        with self.assertRaises(ValidationError) as ctx:
            job.transition_to(Job.Status.DONE)
        self.assertIn("Elvállalva → Lezárva", ctx.exception.messages[0])
        self.assertEqual(job.status, Job.Status.ASSIGNED)

    def test_every_status_has_a_badge_class(self):
        self.assertEqual(set(Job.BADGE_CLASSES), set(Job.Status.values))
        self.assertEqual(self.make_job().badge_class, Job.BADGE_CLASSES[Job.Status.ASSIGNED])


class JobRuleTests(JobTestCase):
    def test_one_job_per_ad(self):
        self.make_job()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_job()

    def test_unknown_status_is_rejected_by_the_database(self):
        job = self.make_job()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Job.objects.filter(pk=job.pk).update(status="archived")

    def test_closed_at_only_on_a_done_job_in_the_database(self):
        job = self.make_job()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Job.objects.filter(pk=job.pk).update(closed_at=timezone.now())
        with self.assertRaises(IntegrityError), transaction.atomic():
            Job.objects.filter(pk=job.pk).update(status=Job.Status.IN_PROGRESS, closed_at=timezone.now())

    def test_allowed_combinations(self):
        job = self.make_job()
        Job.objects.filter(pk=job.pk).update(status=Job.Status.DONE, closed_at=timezone.now())
        # A done job without closed_at is fine too: migrated jobs have none.
        Job.objects.filter(pk=job.pk).update(closed_at=None)

    def test_full_clean_gives_the_friendly_messages(self):
        job = Job(ad=self.ad, master=self.master, status="archived")
        with self.assertRaises(ValidationError) as ctx:
            job.validate_constraints()
        self.assertIn("Érvénytelen állapot.", ctx.exception.messages)
        job = Job(ad=self.ad, master=self.master, closed_at=timezone.now())
        with self.assertRaises(ValidationError) as ctx:
            job.validate_constraints()
        self.assertIn("Csak lezárt munkának lehet lezárási ideje.", ctx.exception.messages)
