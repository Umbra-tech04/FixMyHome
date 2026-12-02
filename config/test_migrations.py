"""The database-rule migrations (accounts 0006, listings 0004), the Job backfill (listings 0008) and the exact service
price (listings 0010) on existing data.

Each test steps the schema back to the state before them, writes rows with the historical models (no save()
normalisation, no validation, as old data or a raw import would be), then migrates forward.
"""

from importlib import import_module

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from config.migration_checks import DataCheckError

BEFORE = [("accounts", "0005_user_email_verified"), ("listings", "0003_application_message_alter_ad_status")]
# The state just before the Job table; accounts must be at its latest too, or the historical User would not
# match the real table. Stopping at listings 0006 (not 0004) keeps the rollback to the Job table alone: the
# deletion log and the reports of 0005 and 0006 stay.
BEFORE_JOBS = [("accounts", "0006_db_constraints"), ("listings", "0006_report")]
# Just before the exact service price (listings 0010): every service has a price_category and nothing else.
BEFORE_PRICES = [("accounts", "0006_db_constraints"), ("listings", "0009_application_wants_more_images")]


def migrate(targets):
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


def latest():
    return MigrationExecutor(connection).loader.graph.leaf_nodes()


class ConstraintMigrationTestCase(TransactionTestCase):
    # The data migration listings 0002 (categories) is restored for later TransactionTestCases.
    serialized_rollback = True
    before = BEFORE

    def setUp(self):
        # Registered first, so it runs even if a test (or the rest of setUp) fails: the other tests need the
        # latest schema. Rows left behind could break the forward migration, so they go first.
        self.addCleanup(self._back_to_latest)
        self.old = migrate(self.before)

    def _back_to_latest(self):
        call_command("flush", verbosity=0, interactive=False, inhibit_post_migrate=True)
        migrate(latest())

    def make_user(self, email, **fields):
        User = self.old.get_model("accounts", "User")
        return User.objects.create(email=email, name="Teszt Elek", password="!", **fields)

    def migrate_forward(self):
        return migrate(latest())


class ForwardAndBackTests(ConstraintMigrationTestCase):
    def test_valid_data_migrates_forward_back_and_forward_again(self):
        self.make_user("anna@example.com")
        self.make_user("bela@example.com")

        new = self.migrate_forward()
        self.assertEqual(new.get_model("accounts", "User").objects.count(), 2)
        migrate(BEFORE)
        new = self.migrate_forward()
        self.assertEqual(new.get_model("accounts", "User").objects.count(), 2)


class CaseOnlyDuplicateEmailTests(ConstraintMigrationTestCase):
    def test_stops_with_a_readable_message_and_keeps_both_accounts(self):
        first = self.make_user("Anna@Example.com")
        second = self.make_user("anna@example.com")

        with self.assertRaises(DataCheckError) as ctx:
            self.migrate_forward()

        message = str(ctx.exception)
        self.assertIn("A migráció leállt", message)
        self.assertIn(f"#{first.pk} Anna@Example.com", message)
        self.assertIn(f"#{second.pk} anna@example.com", message)
        User = self.old.get_model("accounts", "User")
        self.assertEqual(
            sorted(User.objects.values_list("email", flat=True)), ["Anna@Example.com", "anna@example.com"],
        )


class BrokenValueRuleTests(ConstraintMigrationTestCase):
    def test_bad_master_coordinates_and_role_stop_the_migration_and_stay_unchanged(self):
        master = self.make_user("mester@example.com", role="master")
        stranger = self.make_user("bela@example.com", role="boss")
        Category = self.old.get_model("listings", "Category")
        MasterProfile = self.old.get_model("accounts", "MasterProfile")
        profile = MasterProfile.objects.create(
            user=master, profession=Category.objects.get(name="Vízszerelő"), service_area="Szabadka",
            contact="-", latitude=95.0, longitude=None,
        )

        with self.assertRaises(DataCheckError) as ctx:
            self.migrate_forward()

        message = str(ctx.exception)
        self.assertIn("A migráció leállt", message)
        self.assertIn(f"accounts_user_role_valid): Érvénytelen szerepkör. Sorok: #{stranger.pk}", message)
        self.assertIn(f"accounts_masterprofile_latitude_range): A szélesség -90 és 90 fok között lehet. "
                      f"Sorok: #{profile.pk}", message)
        self.assertIn(f"accounts_masterprofile_coordinates_together)", message)
        profile.refresh_from_db()
        self.assertEqual((profile.latitude, profile.longitude), (95.0, None))

    def test_bad_ads_and_services_stop_the_migration_and_stay_unchanged(self):
        owner = self.make_user("anna@example.com")
        category = self.old.get_model("listings", "Category").objects.get(name="Vízszerelő")
        Ad = self.old.get_model("listings", "Ad")
        self_chosen = Ad.objects.create(
            owner=owner, chosen_master=owner, title="Saját magam", description="-", category=category,
            location_text="Szabadka", status="in_progress",
        )
        no_title = Ad.objects.create(
            owner=owner, title="", description="-", category=category, location_text="Szabadka", status="archived",
        )
        service = self.old.get_model("listings", "ServiceListing").objects.create(
            master=owner, title="Csapcsere", description="-", category=category, service_area="Szabadka",
            price_category="free",
        )

        with self.assertRaises(DataCheckError) as ctx:
            self.migrate_forward()

        message = str(ctx.exception)
        self.assertIn(f"listings_ad_owner_not_chosen_master): A hirdetés gazdája nem lehet a kiválasztott mester. "
                      f"Sorok: #{self_chosen.pk}", message)
        self.assertIn(f"listings_ad_title_not_empty): A cím nem lehet üres. Sorok: #{no_title.pk}", message)
        self.assertIn(f"listings_ad_status_valid): Érvénytelen állapot. Sorok: #{no_title.pk}", message)
        self.assertIn(f"listings_servicelisting_price_category_valid): Érvénytelen árkategória. "
                      f"Sorok: #{service.pk}", message)
        self.assertEqual(Ad.objects.filter(chosen_master=owner, owner=owner).count(), 1)


class JobBackfillTests(ConstraintMigrationTestCase):
    before = BEFORE_JOBS

    def setUp(self):
        super().setUp()
        self.owner = self.make_user("anna@example.com")
        self.master = self.make_user("mester@example.com", role="master")
        self.category = self.old.get_model("listings", "Category").objects.get(name="Vízszerelő")
        self.Ad = self.old.get_model("listings", "Ad")

    def make_ad(self, title, status, chosen_master=None):
        return self.Ad.objects.create(
            owner=self.owner, title=title, description="-", category=self.category, location_text="Szabadka",
            status=status, chosen_master=chosen_master,
        )

    def make_old_ads(self):
        return {
            "started": self.make_ad("Folyamatban", "in_progress", self.master),
            "closed": self.make_ad("Lezárt", "done", self.master),
            "open": self.make_ad("Nyitott", "open"),
            "withdrawn": self.make_ad("Visszavont", "withdrawn"),
            "orphan_started": self.make_ad("Mester nélkül folyamatban", "in_progress"),
            "orphan_closed": self.make_ad("Mester nélkül lezárt", "done"),
        }

    def test_ads_with_a_chosen_master_get_a_job_and_the_others_do_not(self):
        ads = self.make_old_ads()

        Job = self.migrate_forward().get_model("listings", "Job")

        jobs = {job.ad_id: job for job in Job.objects.all()}
        self.assertEqual(set(jobs), {ads["started"].pk, ads["closed"].pk})
        started, closed = jobs[ads["started"].pk], jobs[ads["closed"].pk]
        self.assertEqual((started.status, started.master_id), ("assigned", self.master.pk))
        self.assertEqual((closed.status, closed.master_id), ("done", self.master.pk))
        for job in jobs.values():
            self.assertEqual((job.scheduled_at, job.closed_at, job.customer_confirmed_at, job.master_confirmed_at),
                             (None, None, None, None))

    def test_the_ads_themselves_are_not_changed(self):
        ads = self.make_old_ads()
        before = list(self.Ad.objects.order_by("pk").values_list("pk", "status", "chosen_master_id"))

        new = self.migrate_forward()

        self.assertEqual(list(new.get_model("listings", "Ad").objects.order_by("pk")
                              .values_list("pk", "status", "chosen_master_id")), before)
        self.assertEqual(len(before), len(ads))

    def test_running_the_backfill_again_does_not_duplicate_jobs(self):
        self.make_old_ads()
        new = self.migrate_forward()
        backfill = import_module("listings.migrations.0008_backfill_jobs").backfill_jobs

        backfill(new, None)

        self.assertEqual(new.get_model("listings", "Job").objects.count(), 2)

    def test_forward_back_and_forward_again(self):
        self.make_old_ads()
        self.migrate_forward()

        back = migrate(BEFORE_JOBS)  # drops the Job table
        self.assertEqual(self.Ad.objects.count(), 6)
        with self.assertRaises(LookupError):
            back.get_model("listings", "Job")

        Job = self.migrate_forward().get_model("listings", "Job")
        self.assertEqual(Job.objects.count(), 2)

    def test_undoing_only_the_backfill_keeps_the_jobs(self):
        # The backfill's reverse does nothing: a job made after the migration must not be deleted by it.
        self.make_old_ads()
        self.migrate_forward()

        after_schema = migrate([("listings", "0007_job")])

        self.assertEqual(after_schema.get_model("listings", "Job").objects.count(), 2)


class ServiceExactPriceTests(ConstraintMigrationTestCase):
    """listings 0010: the exact price columns; the old price_category stays (and may be NULL), no service is lost."""

    before = BEFORE_PRICES

    def setUp(self):
        super().setUp()
        self.master = self.make_user("mester@example.com", role="master")
        self.category = self.old.get_model("listings", "Category").objects.get(name="Vízszerelő")
        self.Service = self.old.get_model("listings", "ServiceListing")

    def make_old_service(self, title, price_category):
        return self.Service.objects.create(
            master=self.master, title=title, description="-", category=self.category, service_area="Szabadka",
            price_category=price_category,
        )

    def test_old_services_survive_with_their_category_and_no_exact_price(self):
        cheap, dear = self.make_old_service("Olcsó", "low"), self.make_old_service("Drága", "high")

        new = self.migrate_forward()

        rows = {row.pk: row for row in new.get_model("listings", "ServiceListing").objects.all()}
        self.assertEqual(set(rows), {cheap.pk, dear.pk})
        self.assertEqual((rows[cheap.pk].price_category, rows[dear.pk].price_category), ("low", "high"))
        for row in rows.values():
            self.assertEqual((row.price_amount, row.price_unit, row.price_from), (None, None, False))

    def test_an_old_service_shows_price_by_agreement_and_asks_for_the_price_when_edited(self):
        old = self.make_old_service("Régi csapcsere", "medium")
        self.migrate_forward()

        from accounts.models import User  # the real model: the schema is the latest again
        self.client.force_login(User.objects.get(email="mester@example.com"))
        page = self.client.get("/szolgaltatasaim/")
        self.assertContains(page, "Régi csapcsere")
        self.assertContains(page, "Ár egyeztetés alapján")
        self.assertNotContains(page, "Közepes")
        edit = self.client.get(f"/szolgaltatasaim/{old.pk}/szerkesztes/")
        self.assertContains(edit, "még nincs pontos ár")
        refused = self.client.post(f"/szolgaltatasaim/{old.pk}/szerkesztes/", {
            "title": "Régi csapcsere", "category": self.category.pk, "description": "-", "service_area": "Szabadka",
        })
        self.assertContains(refused, "Add meg az árat.")

    def test_the_new_rules_are_in_the_database_and_let_old_rows_through(self):
        self.make_old_service("Régi", "low")
        new = self.migrate_forward()
        Service = new.get_model("listings", "ServiceListing")
        old_row = Service.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Service.objects.filter(pk=old_row.pk).update(price_amount=0, price_unit="hour")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Service.objects.filter(pk=old_row.pk).update(price_amount=500)  # no unit
        with self.assertRaises(IntegrityError), transaction.atomic():
            Service.objects.filter(pk=old_row.pk).update(price_amount=500, price_unit="furlong")
        Service.objects.filter(pk=old_row.pk).update(price_amount=500, price_unit="hour", price_category=None)

    def test_back_fills_the_missing_category_and_forward_again_keeps_the_rows(self):
        old = self.make_old_service("Régi", "high")
        new = self.migrate_forward()
        Service = new.get_model("listings", "ServiceListing")
        fresh = Service.objects.create(
            master_id=self.master.pk, title="Új", description="-", category_id=self.category.pk,
            service_area="Szabadka", price_amount=3000, price_unit="hour", price_from=True,
        )  # a service made after the migration: no price_category at all

        back = migrate(BEFORE_PRICES)
        Service = back.get_model("listings", "ServiceListing")
        categories = dict(Service.objects.values_list("pk", "price_category"))
        # The old row keeps its category; the new one gets "medium" only so the old schema is valid again.
        self.assertEqual(categories, {old.pk: "high", fresh.pk: "medium"})
        self.assertFalse(hasattr(Service.objects.first(), "price_amount"))  # the exact prices are gone

        Service = self.migrate_forward().get_model("listings", "ServiceListing")
        self.assertEqual(Service.objects.count(), 2)
        self.assertEqual(set(Service.objects.values_list("price_amount", flat=True)), {None})
        self.assertEqual(Service.objects.get(pk=old.pk).price_category, "high")
