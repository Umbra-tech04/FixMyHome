"""seed_demo fits the database rules (accounts 0006, listings 0004) and can run more than once."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import MasterProfile, User
from listings.models import Ad, Application, Category, Job, ServiceListing


class SeedDemoTests(TestCase):
    def seed(self):
        call_command("seed_demo", stdout=StringIO())

    def test_runs_twice_on_the_constrained_schema(self):
        self.seed()
        counts = [m.objects.count() for m in (User, MasterProfile, Ad, Application, ServiceListing, Job)]
        self.seed()
        self.assertEqual([m.objects.count() for m in (User, MasterProfile, Ad, Application, ServiceListing, Job)], counts)
        self.assertEqual(counts, [6, 4, 8, 3, 1, 2])

    def test_every_seeded_row_passes_the_rule_checks(self):
        # The database already refused any breaking row; this also runs the same rules through Django's
        # validate_constraints, which the admin uses, so seeded rows can be edited and saved there.
        self.seed()
        for model in (User, MasterProfile, Ad, ServiceListing, Category, Job):
            for obj in model.objects.all():
                with self.subTest(model=model.__name__, pk=obj.pk):
                    obj.validate_constraints()

    def test_in_progress_and_done_ads_have_a_job_for_their_master(self):
        self.seed()
        started = Job.objects.get(ad__title="Kiégett a konyhai biztosíték")
        closed = Job.objects.get(ad__title="Villanyóra-szekrény cseréje")
        self.assertEqual((started.status, started.master.email), (Job.Status.ASSIGNED, "villanyszerelo@fixmyhome.test"))
        self.assertEqual((closed.status, closed.master.email), (Job.Status.DONE, "villanyszerelo@fixmyhome.test"))
        self.assertIsNone(started.closed_at)
        self.assertIsNotNone(closed.closed_at)
        self.assertIsNotNone(closed.customer_confirmed_at)
        self.assertEqual(Job.objects.filter(ad__status=Ad.Status.OPEN).count(), 0)

    def test_the_master_sees_the_jobs_on_the_my_jobs_page(self):
        self.seed()
        self.client.force_login(User.objects.get(email="villanyszerelo@fixmyhome.test"))
        response = self.client.get(reverse("listings:my_jobs"))
        self.assertContains(response, "Kiégett a konyhai biztosíték")
        self.assertContains(response, "Villanyóra-szekrény cseréje")

    def test_a_second_run_does_not_touch_an_existing_job(self):
        self.seed()
        job = Job.objects.get(ad__title="Kiégett a konyhai biztosíték")
        job.start()
        self.seed()
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.IN_PROGRESS)

    def test_the_seeded_service_has_an_exact_price(self):
        self.seed()
        service = ServiceListing.objects.get()
        self.assertEqual(service.price_text, "3 000 din/óra")
        self.assertIsNone(service.price_category)

    def test_a_service_seeded_with_only_the_old_category_gets_the_exact_price_and_keeps_the_category(self):
        self.seed()
        ServiceListing.objects.update(price_amount=None, price_unit=None, price_category="medium")
        self.seed()
        service = ServiceListing.objects.get()
        self.assertEqual((service.price_amount, service.price_unit, service.price_category), (3000, "hour", "medium"))
        self.assertEqual(ServiceListing.objects.count(), 1)
