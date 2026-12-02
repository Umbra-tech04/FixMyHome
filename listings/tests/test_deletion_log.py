"""Törlési napló: minden törlés bekerül, az ügyfélszolgálat látja, de nem módosíthatja."""

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.models import Application, Category, DeletionLog, ServiceListing
from listings.tests.test_sprint1 import User, make_ad, make_master, make_user


class OwnDeletionTests(TestCase):
    def setUp(self):
        self.master = make_master("bela@example.com")
        self.ad = make_ad(make_user("anna@example.com"))
        self.client.force_login(self.master)

    def test_deleting_a_service_is_logged(self):
        service = ServiceListing.objects.create(
            master=self.master, title="Csapcsere", description="Gyorsan.", category=Category.objects.get(name="Vízszerelő"),
            service_area="Szabadka", price_category=ServiceListing.PriceCategory.LOW,
        )
        url = reverse("listings:service_delete", args=[service.pk])
        self.client.get(url)  # a megerősítő oldal még nem töröl
        self.assertFalse(DeletionLog.objects.exists())
        self.client.post(url)
        entry = DeletionLog.objects.get()
        self.assertEqual((entry.deleted_by, entry.reason), (self.master, "Saját törlés"))
        self.assertIn("árkategória (régi): Olcsó", entry.object_repr)
        self.assertIn("ár (din): –", entry.object_repr)
        self.assertNotIn("None", entry.object_repr)  # the empty exact price and unit are dashes, not "None"

    def test_deleting_a_service_with_an_exact_price_logs_the_price(self):
        service = ServiceListing.objects.create(
            master=self.master, title="Csapcsere", description="Gyorsan.", category=Category.objects.get(name="Vízszerelő"),
            service_area="Szabadka", price_amount=3000, price_unit="hour", price_from=True,
        )
        self.client.post(reverse("listings:service_delete", args=[service.pk]))
        text = DeletionLog.objects.get().object_repr
        self.assertIn("ár (din): 3000", text)
        self.assertIn("egység: óra", text)
        self.assertIn("kiinduló ár („-tól”): igen", text)
        self.assertIn("árkategória (régi): –", text)

    def test_withdrawing_an_application_is_logged_once(self):
        Application.objects.create(ad=self.ad, master=self.master, message="Holnap ráérek.")
        url = reverse("listings:withdraw_application", args=[self.ad.pk])
        self.client.post(url)
        self.client.post(url)
        self.assertFalse(Application.objects.exists())
        self.assertIn("Holnap ráérek.", DeletionLog.objects.get().object_repr)


class AdminDeletionTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(email="admin@example.com", password="Jelszo-12345", name="Admin")
        self.master = make_master("bela@example.com")
        self.ad = make_ad(make_user("anna@example.com"))
        Application.objects.create(ad=self.ad, master=self.master)
        self.client.force_login(self.admin)

    def logged_types(self):
        return sorted(DeletionLog.objects.values_list("object_type", flat=True))

    def test_delete_logs_related_records_too(self):
        self.client.post(reverse("admin:listings_ad_delete", args=[self.ad.pk]), {"post": "yes"})
        self.assertEqual(self.logged_types(), ["hirdetés", "jelentkezés"])
        self.assertEqual(DeletionLog.objects.first().reason, "Törlés az admin felületen")

    def test_bulk_delete_is_logged_without_password_hash(self):
        self.client.post(reverse("admin:accounts_user_changelist"), {
            "action": "delete_selected", "_selected_action": [self.master.pk], "post": "yes",
        })
        self.assertFalse(User.objects.filter(pk=self.master.pk).exists())
        self.assertEqual(self.logged_types(), ["felhasználó", "jelentkezés", "master profile", "szakma"])
        self.assertNotIn(self.master.password, "".join(DeletionLog.objects.values_list("object_repr", flat=True)))


class DeletionLogAccessTests(TestCase):
    def setUp(self):
        self.url = reverse("listings:deletion_log")
        self.entry = DeletionLog.objects.create(
            deleted_by_label="Béla (bela@example.com)", reason="Saját törlés", object_type="jelentkezés",
            object_id=1, object_repr="Próba\n<script>x</script>",
        )

    def test_only_support_sees_the_log(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        for role in (Role.USER, Role.MASTER):
            self.client.force_login(make_user(f"{role}@example.com", role))
            self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(make_user("support@example.com", Role.SUPPORT))
        response = self.client.get(self.url)
        self.assertContains(response, "Saját törlés")
        self.assertNotContains(response, "<script>x")
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_entries_cannot_be_changed_or_deleted(self):
        for change in (
            self.entry.save, self.entry.delete,
            lambda: DeletionLog.objects.update(reason="más"), lambda: DeletionLog.objects.all().delete(),
        ):
            with self.assertRaises(PermissionDenied):
                change()
        self.assertEqual(DeletionLog.objects.get().reason, "Saját törlés")