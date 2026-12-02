"""B1: egy mesternek több szakmája lehet; a keresés és a hirdetéslista mindegyikre működik."""

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from accounts.models import Company, MasterProfile, Role, User
from listings.forms import MasterProfileForm
from listings.geo import CITIES, nearby_masters
from listings.models import Category
from listings.tests.test_sprint1 import make_ad, make_master, make_user


class MultipleProfessionTests(TestCase):
    def setUp(self):
        self.master = make_master("bela@example.com", profession=["Vízszerelő", "Festő"])

    def test_found_by_each_of_its_trades(self):
        here = CITIES["Szabadka"]
        for trade in ("Vízszerelő", "Festő"):
            with self.subTest(trade=trade):
                found = nearby_masters(*here, 10, trade)
                self.assertEqual([(p.user, p.trade.name) for p in found], [(self.master, trade)])
        self.assertEqual(nearby_masters(*here, 10, "Asztalos"), [])
        self.assertEqual(len(nearby_masters(*here, 10)), 1)  # kategória nélkül egyszer, nem szakmánként

    def test_master_sees_open_ads_of_every_trade(self):
        owner = make_user("anna@example.com")
        wanted = {make_ad(owner, "Vízszerelő").pk, make_ad(owner, "Festő").pk}
        make_ad(owner, "Asztalos")
        self.client.force_login(self.master)
        response = self.client.get(reverse("listings:master_ads"))
        self.assertEqual({ad.pk for ad in response.context["ads"]}, wanted)

    def test_profile_form_saves_several_trades_and_needs_one(self):
        self.client.force_login(self.master)
        url = reverse("listings:master_profile")
        data = {"service_area": "Szabadka", "contact": "+381 60 000 000", "is_available": "on"}
        trades = list(Category.objects.filter(name__in=["Asztalos", "Lakatos", "Burkoló"]))
        self.assertRedirects(self.client.post(url, {**data, "professions": [c.pk for c in trades]}), url)
        self.assertEqual(set(self.master.master_profile.professions.all()), set(trades))

        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertIn("professions", response.context["form"].errors)
        self.assertEqual(self.master.master_profile.professions.count(), 3)

    def test_profile_form_keeps_a_company_set_meanwhile(self):
        # The form holds an older copy of the profile; an invitation accepted in the meantime set the company.
        stale = MasterProfile.objects.get(user=self.master)
        boss = User.objects.create_user(email="ceg@example.com", password="x", name="Cég", role=Role.COMPANY)
        company = Company.objects.create(user=boss, name="Cég Kft.", tax_number="101234567",
                                         registered_office="Szabadka", contact_person="Kiss Anna")
        MasterProfile.objects.filter(pk=stale.pk).update(company=company)
        form = MasterProfileForm({
            "service_area": "Szabadka", "contact": "+381 60 000 000", "is_available": "on",
            "professions": [Category.objects.get(name="Asztalos").pk],
        }, instance=stale)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        stale.refresh_from_db()
        self.assertEqual(stale.company, company)
        self.assertEqual([c.name for c in stale.professions.all()], ["Asztalos"])

    def test_registration_with_several_trades(self):
        trades = Category.objects.filter(name__in=["Asztalos", "Festő"])
        self.client.post(reverse("register"), {
            "name": "Kovács Béla", "email": "uj@example.com", "phone": "+381 60 222 333",
            "password1": "Hosszu-Jelszo-77", "password2": "Hosszu-Jelszo-77", "role": Role.MASTER,
            "professions": [c.pk for c in trades], "service_area": "Szabadka", "contact": "+381 60 222 333",
        })
        profile = MasterProfile.objects.get(user__email="uj@example.com")
        self.assertEqual(set(profile.professions.all()), set(trades))


# Before 0011, together with Sasa's parallel branch (0007_user_latitude…): going back to 0010 alone would keep that
# branch applied while the historical User lacks its NOT NULL location_text.
BEFORE = [("accounts", "0010_master_profile_company"),
          ("accounts", "0007_user_latitude_user_location_text_user_longitude_and_more")]


def migrate(*targets):
    MigrationExecutor(connection).migrate(list(targets))
    return MigrationExecutor(connection).loader.project_state(list(targets)).apps


class ProfessionMigrationTests(TransactionTestCase):
    serialized_rollback = True  # a listings 0002 kategóriái a későbbi tesztekhez

    def tearDown(self):
        call_command("flush", verbosity=0, interactive=False, inhibit_post_migrate=True)
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_existing_trade_is_kept_forward_and_back(self):
        old = migrate(*BEFORE)
        user = old.get_model("accounts", "User").objects.create(email="m@example.com", name="M", password="!")
        painter = old.get_model("listings", "Category").objects.get(name="Festő")
        profile = old.get_model("accounts", "MasterProfile").objects.create(
            user=user, profession=painter, service_area="Szabadka", contact="-",
        )

        new = migrate(("accounts", "0011_master_professions"))
        moved = new.get_model("accounts", "MasterProfile").objects.get(pk=profile.pk)
        self.assertEqual([c.name for c in moved.professions.all()], ["Festő"])
        moved.professions.add(new.get_model("listings", "Category").objects.get(name="Asztalos"))

        back = migrate(*BEFORE)
        # Visszafelé az első szakma (név szerint) marad.
        self.assertEqual(back.get_model("accounts", "MasterProfile").objects.get(pk=profile.pk).profession.name,
                         "Asztalos")
