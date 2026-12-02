"""seed_demo fits the database rules (accounts 0006, listings 0004/0010), can run more than once, and loads what the
sprint 2 demo needs (jobs in every state with times in the current week, a conflicting pair, exact prices, images)."""

import re
import shutil
import tempfile
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import MasterProfile, User
from listings.models import Ad, AdImage, Application, Category, Job, ServiceListing
from listings.tests.test_job_schedule import at_now

BELGRADE = ZoneInfo("Europe/Belgrade")
NBSP = " "
MASTER = "villanyszerelo@fixmyhome.test"
# The demo accounts of the README ("Bemutató adatok"), mail addresses only.
README_ACCOUNTS = re.compile(r"[a-z0-9.]+@fixmyhome\.test")
MODELS = (User, MasterProfile, Ad, Application, ServiceListing, Job, AdImage)


def noon(day):
    """A Wednesday-like fixed moment for "now": the given day at 12:00 Belgrade time."""
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=BELGRADE)


# DEBUG on (the command refuses to run otherwise), a fast password hasher (the seed sets seven passwords per run)
# and a throw-away MEDIA_ROOT (it saves images).
class SeedTestCase(TestCase):
    @classmethod
    def setUpClass(cls):
        cls._media = tempfile.mkdtemp(prefix="fmh-seed-media-")
        cls._override = override_settings(
            MEDIA_ROOT=cls._media, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], DEBUG=True,
        )
        cls._override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)

    def seed(self, now=None):
        if now is None:
            call_command("seed_demo", stdout=StringIO())
        else:
            with at_now(now):
                call_command("seed_demo", stdout=StringIO())

    def counts(self):
        return [model.objects.count() for model in MODELS]


class SeedOnlyLocallyTests(SeedTestCase):
    """The demo accounts all share one known password, so the command must not run where DEBUG is off (a tunnel or
    a live site: README "Alagút és éles futtatás" needs DEBUG=0 there)."""

    def test_it_refuses_to_run_with_debug_off_and_changes_nothing(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError) as ctx:
                self.seed()
        self.assertIn("DEBUG", str(ctx.exception))
        self.assertEqual(self.counts(), [0] * len(MODELS))
        self.assertFalse(User.objects.filter(email__endswith="@fixmyhome.test").exists())

    def test_it_runs_with_debug_on(self):
        self.seed()
        self.assertTrue(User.objects.filter(email=MASTER).exists())


class SeedDemoTests(SeedTestCase):
    def test_runs_twice_on_the_constrained_schema(self):
        self.seed()
        counts = self.counts()
        self.seed()
        self.assertEqual(self.counts(), counts)
        self.assertEqual(counts, [7, 4, 10, 5, 6, 4, 2])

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
        self.assertEqual((started.status, started.master.email), (Job.Status.ASSIGNED, MASTER))
        self.assertEqual((closed.status, closed.master.email), (Job.Status.DONE, MASTER))
        self.assertIsNone(started.closed_at)
        self.assertIsNotNone(closed.closed_at)
        self.assertIsNotNone(closed.customer_confirmed_at)
        self.assertEqual(Job.objects.filter(ad__status=Ad.Status.OPEN).count(), 0)

    def test_the_master_sees_the_jobs_on_the_my_jobs_page(self):
        self.seed()
        self.client.force_login(User.objects.get(email=MASTER))
        response = self.client.get(reverse("listings:my_jobs"))
        for title in ("Kiégett a konyhai biztosíték", "Villanyóra-szekrény cseréje", "Lámpák cseréje az irodában",
                      "Kábelezés a garázsban"):
            self.assertContains(response, title)

    def test_a_second_run_does_not_touch_the_status_of_an_existing_job(self):
        self.seed()
        job = Job.objects.get(ad__title="Kiégett a konyhai biztosíték")
        job.start()
        self.seed()
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.IN_PROGRESS)

    def test_existing_data_stays(self):
        stranger = User.objects.create_user(email="idegen@example.com", password="x", name="Idegen")
        ad = Ad.objects.create(owner=stranger, title="Saját hirdetés", description="-", location_text="Zenta",
                               category=Category.objects.get(name="Festő"))
        self.seed()
        self.seed()
        self.assertTrue(User.objects.filter(pk=stranger.pk).exists())
        self.assertTrue(Ad.objects.filter(pk=ad.pk, title="Saját hirdetés").exists())


class SeedJobsTests(SeedTestCase):
    """Jobs in every state, times counted from the day the seed runs, and a pair that conflicts when moved."""

    WEDNESDAY = noon(date(2026, 12, 9))  # the week of Monday 2026-12-07

    def job(self, title):
        return Job.objects.get(ad__title=title)

    def local(self, job):
        return job.scheduled_at.astimezone(BELGRADE)

    def test_all_three_states_are_there_with_a_time_each(self):
        self.seed(self.WEDNESDAY)
        self.assertEqual(set(Job.objects.values_list("status", flat=True)),
                         {Job.Status.ASSIGNED, Job.Status.IN_PROGRESS, Job.Status.DONE})
        self.assertEqual(Job.objects.filter(scheduled_at__isnull=True).count(), 0)
        self.assertEqual(self.job("Lámpák cseréje az irodában").status, Job.Status.IN_PROGRESS)
        self.assertEqual(self.job("Villanyóra-szekrény cseréje").status, Job.Status.DONE)

    def test_the_times_are_counted_from_the_day_of_the_run(self):
        self.seed(self.WEDNESDAY)
        expected = {
            "Lámpák cseréje az irodában": (date(2026, 12, 9), 9),  # today
            "Villanyóra-szekrény cseréje": (date(2026, 12, 7), 8),  # Monday of the week
            "Kiégett a konyhai biztosíték": (date(2026, 12, 10), 10),  # tomorrow
            "Kábelezés a garázsban": (date(2026, 12, 10), 14),
        }
        for title, (day, hour) in expected.items():
            local = self.local(self.job(title))
            self.assertEqual((local.date(), local.hour, local.minute), (day, hour, 0), title)

    def test_all_the_times_are_within_the_hours_the_form_accepts(self):
        from listings import schedule
        for now in (self.WEDNESDAY, noon(date(2026, 12, 13)), noon(date(2027, 3, 28))):  # Sunday; summer time day
            self.seed(now)
            for job in Job.objects.all():
                self.assertIn(self.local(job).hour, schedule.HOURS)

    def test_the_calendar_shows_jobs_in_the_current_week_on_every_weekday(self):
        for offset in range(7):  # Monday .. Sunday of the week of the seed run
            day = date(2026, 12, 7 + offset)
            self.seed(noon(day))
            with at_now(noon(day)):  # the login too: the session is valid only for the (patched) "now"
                self.client.force_login(User.objects.get(email=MASTER))
                response = self.client.get(reverse("listings:calendar"))
            self.assertEqual(response.status_code, 200, day)
            events = [event for week_day in response.context["days"] for event in week_day.events]
            self.assertGreaterEqual(len(events), 2, day)  # at least the job of today and the one of Monday
            self.assertTrue(any(week_day.is_today and week_day.events for week_day in response.context["days"]), day)

    def test_the_calendar_of_the_real_clock_is_not_empty_this_week(self):
        self.seed()
        self.client.force_login(User.objects.get(email=MASTER))
        response = self.client.get(reverse("listings:calendar"))
        self.assertTrue(any(week_day.events for week_day in response.context["days"]))

    def test_a_second_run_in_a_later_week_moves_the_times_but_not_the_states(self):
        self.seed(self.WEDNESDAY)
        started = self.job("Kiégett a konyhai biztosíték")
        started.start()
        self.seed(noon(date(2026, 12, 16)))
        started.refresh_from_db()
        self.assertEqual(started.status, Job.Status.IN_PROGRESS)
        self.assertEqual(self.local(started).date(), date(2026, 12, 17))
        self.assertEqual(self.local(self.job("Villanyóra-szekrény cseréje")).date(), date(2026, 12, 14))

    def test_moving_one_job_onto_the_hour_of_the_other_shows_the_conflict_warning(self):
        self.seed(self.WEDNESDAY)
        first, second = self.job("Kiégett a konyhai biztosíték"), self.job("Kábelezés a garázsban")
        self.assertEqual(first.master, second.master)  # the same master has both
        self.assertEqual([self.local(first).hour, self.local(second).hour], [10, 14])  # no clash as seeded
        self.client.force_login(first.master)
        url = reverse("listings:job_schedule", args=[second.pk])
        data = {"date": "2026-12-10", "hour": "10"}
        with at_now(self.WEDNESDAY):
            warned = self.client.post(url, data)
        self.assertEqual(warned.status_code, 200)
        self.assertContains(warned, "Kiégett a konyhai biztosíték")
        second.refresh_from_db()
        self.assertEqual(self.local(second).hour, 14)
        with at_now(self.WEDNESDAY):
            saved = self.client.post(url, {**data, "confirm_conflict": warned.context["confirm_value"]})
        self.assertEqual(saved.status_code, 302)
        second.refresh_from_db()
        self.assertEqual(self.local(second).hour, 10)


class SeedServicesTests(SeedTestCase):
    def texts(self):
        return {service.title: service.price_text for service in ServiceListing.objects.all()}

    def test_services_have_exact_prices_in_several_units_and_one_is_a_from_price(self):
        self.seed()
        services = ServiceListing.objects.exclude(price_amount=None)
        self.assertEqual({service.price_unit for service in services}, set(ServiceListing.PriceUnit.values))
        self.assertEqual(services.filter(price_from=True).count(), 1)
        self.assertEqual(self.texts()["Villanyszerelés, hibaelhárítás"], f"3{NBSP}000{NBSP}din/óra")
        self.assertTrue(any(text.endswith("-tól") for text in self.texts().values()))
        for service in services:
            self.assertIsNone(service.price_category)

    def test_one_old_style_service_without_a_price_shows_price_by_agreement(self):
        self.seed()
        old = ServiceListing.objects.get(price_amount=None)
        self.assertEqual((old.price_category, old.price_text), ("low", "Ár egyeztetés alapján"))

    def test_the_prices_show_on_the_customers_cards(self):
        self.seed()
        customer = User.objects.get(email="felhasznalo@fixmyhome.test")
        self.client.force_login(customer)
        session = self.client.session
        session["location"] = {"lat": 46.1003, "lng": 19.6656, "text": "Szabadka"}
        session.save()
        response = self.client.get(reverse("listings:nearby_masters"), {"r": 50})
        self.assertContains(response, f"3{NBSP}000{NBSP}din/óra")

    def test_a_second_run_restores_the_price_but_keeps_the_old_category(self):
        self.seed()
        ServiceListing.objects.filter(title="Villanyszerelés, hibaelhárítás").update(
            price_amount=None, price_unit=None, price_category="medium")
        self.seed()
        service = ServiceListing.objects.get(title="Villanyszerelés, hibaelhárítás")
        self.assertEqual((service.price_amount, service.price_unit, service.price_category), (3000, "hour", "medium"))

    def test_a_priced_old_service_is_not_reset_by_a_new_run(self):
        self.seed()
        old = ServiceListing.objects.get(price_amount=None)
        ServiceListing.objects.filter(pk=old.pk).update(price_amount=900, price_unit="job")
        self.seed()
        old.refresh_from_db()
        self.assertEqual((old.price_amount, old.price_unit), (900, "job"))


class SeedImagesTests(SeedTestCase):
    def test_a_few_small_generated_images_are_attached_once(self):
        self.seed()
        images = list(AdImage.objects.select_related("ad"))
        self.assertEqual(len(images), 2)
        for image in images:
            path = Path(image.image.path)
            self.assertTrue(path.is_relative_to(settings.MEDIA_ROOT))
            self.assertLess(path.stat().st_size, 20_000)
            with Image.open(path) as picture:
                picture.verify()
        files = sorted(path.name for path in Path(settings.MEDIA_ROOT).rglob("*") if path.is_file())
        self.seed()
        self.assertEqual(AdImage.objects.count(), 2)
        self.assertEqual(sorted(path.name for path in Path(settings.MEDIA_ROOT).rglob("*") if path.is_file()), files)

    def test_no_image_is_kept_in_the_repository_by_the_command(self):
        # Generated with Pillow into MEDIA_ROOT (media/, ignored by git); the command ships no binary file.
        source = Path(settings.BASE_DIR, "listings", "management", "commands", "seed_demo.py").read_text(encoding="utf-8")
        self.assertIn("from PIL import", source)
        self.assertEqual([p for p in Path(settings.BASE_DIR, "listings", "management").rglob("*")
                          if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"}], [])


class SeedReadmeTests(SeedTestCase):
    def readme_accounts(self):
        text = Path(settings.BASE_DIR, "README.md").read_text(encoding="utf-8")
        section = text.split("## Bemutató adatok", 1)[1].split("\n## ", 1)[0]
        return set(README_ACCOUNTS.findall(section))

    def test_every_account_the_readme_lists_exists_and_every_seeded_account_is_listed(self):
        self.seed()
        listed = self.readme_accounts()
        self.assertGreaterEqual(len(listed), 7)
        self.assertEqual(listed, set(User.objects.values_list("email", flat=True)))

    def test_the_readme_keeps_the_local_only_warning(self):
        text = Path(settings.BASE_DIR, "README.md").read_text(encoding="utf-8")
        section = text.split("## Bemutató adatok", 1)[1].split("\n## ", 1)[0]
        self.assertIn("alagutas környezetben tilos futtatni", section)
