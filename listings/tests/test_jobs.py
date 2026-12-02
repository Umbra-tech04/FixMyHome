"""listings.Job: the work done for an ad, from the master taking it to the owner closing it."""

from unittest import mock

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


class ChooseCreatesJobTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_user("mester@example.com", Role.MASTER)
        self.ad = make_ad(self.owner)

    def test_choose_creates_an_assigned_job_for_the_master(self):
        self.ad.choose(self.master)
        job = Job.objects.get(ad=self.ad)
        self.assertEqual((job.master, job.status), (self.master, Job.Status.ASSIGNED))
        self.assertEqual(self.ad.job, job)
        self.assertEqual(list(self.master.jobs.all()), [job])

    def test_choosing_twice_keeps_one_job_and_the_first_master(self):
        other = make_user("masik@example.com", Role.MASTER)
        self.ad.choose(self.master)
        with self.assertRaises(ValidationError):
            self.ad.choose(other)
        self.assertEqual(Job.objects.filter(ad=self.ad).count(), 1)
        self.assertEqual(Job.objects.get(ad=self.ad).master, self.master)

    def test_a_failing_job_insert_rolls_the_ad_back(self):
        # Same transaction: if the Job cannot be created, the ad must not stay "in progress".
        Job.objects.create(ad=self.ad, master=self.master)  # stale row, e.g. from a parallel request
        fresh = Ad.objects.get(pk=self.ad.pk)
        with self.assertRaises(IntegrityError):
            fresh.choose(self.master)
        self.ad.refresh_from_db()
        self.assertEqual(self.ad.status, Ad.Status.OPEN)
        self.assertIsNone(self.ad.chosen_master)


class JobStartAndCloseTests(JobTestCase):
    def test_start_moves_assigned_to_in_progress_and_saves(self):
        job = self.make_job()
        job.start()
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.IN_PROGRESS)
        self.assertIsNone(job.closed_at)

    def test_start_twice_is_refused(self):
        job = self.make_job(status=Job.Status.IN_PROGRESS)
        with self.assertRaises(ValidationError):
            job.start()

    def test_close_from_in_progress_fills_closed_at_and_customer_confirmation(self):
        job = self.make_job(status=Job.Status.IN_PROGRESS)
        job.close()
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.DONE)
        self.assertIsNotNone(job.closed_at)
        self.assertEqual(job.customer_confirmed_at, job.closed_at)
        self.assertIsNone(job.master_confirmed_at)

    def test_close_from_assigned_walks_through_both_steps(self):
        job = self.make_job()
        with mock.patch.object(Job, "transition_to", autospec=True, side_effect=Job.transition_to) as spy:
            job.close()
        self.assertEqual([call.args[1] for call in spy.call_args_list], [Job.Status.IN_PROGRESS, Job.Status.DONE])
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.DONE)

    def test_close_on_a_done_job_is_refused_and_keeps_closed_at(self):
        job = self.make_job()
        job.close()
        closed_at = job.closed_at
        with self.assertRaises(ValidationError):
            job.close()
        job.refresh_from_db()
        self.assertEqual(job.closed_at, closed_at)


class AdCloseTests(JobTestCase):
    def test_closing_the_ad_closes_its_job(self):
        job = self.make_job()
        self.ad.close()
        self.ad.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(self.ad.status, Ad.Status.DONE)
        self.assertEqual(job.status, Job.Status.DONE)
        self.assertIsNotNone(job.closed_at)
        self.assertIsNotNone(job.customer_confirmed_at)

    def test_closing_an_ad_without_a_job_still_works(self):
        # The master's account was deleted: chosen_master and the job are gone, the ad is still in progress.
        self.ad.close()
        self.ad.refresh_from_db()
        self.assertEqual(self.ad.status, Ad.Status.DONE)

    def test_a_refused_ad_transition_leaves_the_job_alone(self):
        ad = make_ad(self.owner, Ad.Status.OPEN, title="Másik")
        job = Job.objects.create(ad=ad, master=self.master)
        with self.assertRaises(ValidationError):
            ad.close()
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ASSIGNED)
