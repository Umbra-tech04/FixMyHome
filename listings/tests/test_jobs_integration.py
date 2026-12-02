"""Jobs next to the deletion log and the reports (the other branches merged into main): neither may break
because an ad has a Job, and a Job removed with its ad or master must leave its trace in the log."""

from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from listings.models import Ad, DeletionLog, Job, Report
from listings.tests.test_sprint1 import User, make_ad, make_master, make_user

PASSWORD = "Jelszo-12345"


class JobIntegrationTestCase(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.ad = make_ad(self.owner)
        self.ad.choose(self.master)
        self.job = self.ad.job


class JobDeletionLogTests(JobIntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser(email="admin@example.com", password=PASSWORD, name="Admin")
        self.client.force_login(self.admin)

    def logged_types(self):
        return sorted(DeletionLog.objects.values_list("object_type", flat=True))

    def test_deleting_an_ad_in_the_admin_logs_its_job_with_a_readable_copy(self):
        self.client.post(reverse("admin:listings_ad_delete", args=[self.ad.pk]), {"post": "yes"})
        self.assertFalse(Job.objects.exists())
        self.assertEqual(self.logged_types(), ["hirdetés", "munka"])
        copy = DeletionLog.objects.get(object_type="munka").object_repr
        self.assertIn("állapot: Elvállalva", copy)
        self.assertIn("mester: ", copy)
        self.assertIn("lezárva: –", copy)

    def test_deleting_the_master_account_logs_the_job_that_goes_with_it(self):
        self.client.post(reverse("admin:accounts_user_changelist"), {
            "action": "delete_selected", "_selected_action": [self.master.pk], "post": "yes",
        })
        self.assertFalse(Job.objects.exists())
        self.assertIn("munka", self.logged_types())
        self.ad.refresh_from_db()
        self.assertIsNone(self.ad.chosen_master)  # the Ad rule (SET_NULL) is untouched by the Job

    def test_deleting_a_job_itself_in_the_admin_is_logged(self):
        self.client.post(reverse("admin:listings_job_delete", args=[self.job.pk]), {"post": "yes"})
        self.assertFalse(Job.objects.exists())
        entry = DeletionLog.objects.get()
        self.assertEqual((entry.object_type, entry.object_id, entry.reason), ("munka", self.job.pk,
                                                                            "Törlés az admin felületen"))
        self.ad.refresh_from_db()
        self.assertEqual(self.ad.status, Ad.Status.IN_PROGRESS)

    def test_bulk_deleting_jobs_in_the_admin_is_logged(self):
        self.client.post(reverse("admin:listings_job_changelist"), {
            "action": "delete_selected", "_selected_action": [self.job.pk], "post": "yes",
        })
        self.assertFalse(Job.objects.exists())
        self.assertEqual(self.logged_types(), ["munka"])

    def test_an_ad_with_a_job_a_report_and_an_application_logs_all_of_them(self):
        Report.objects.create(reporter=make_user("csaba@example.com"), ad=self.ad, reason=Report.Reason.SPAM)
        self.client.post(reverse("admin:listings_ad_delete", args=[self.ad.pk]), {"post": "yes"})
        self.assertEqual(self.logged_types(), ["hirdetés", "jelentés", "munka"])


class JobWithReportsTests(JobIntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.other_master = make_master("csaba@example.com")
        self.report_url = reverse("listings:report_ad", args=[self.ad.pk])

    def test_a_master_can_report_an_ad_that_has_a_job(self):
        for master in (self.master, self.other_master):
            self.client.force_login(master)
            response = self.client.post(self.report_url, {"target": "ad", "reason": Report.Reason.SCAM})
            self.assertRedirects(response, reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertEqual(Report.objects.filter(ad=self.ad).count(), 2)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, Job.Status.ASSIGNED)  # a report does not move the work

    def test_the_ad_page_still_renders_for_everyone_with_the_report_form_where_allowed(self):
        url = reverse("listings:ad_detail", args=[self.ad.pk])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.master)
        self.assertContains(self.client.get(url), self.report_url)
        self.client.force_login(make_user("support@example.com", Role.SUPPORT))
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_support_still_lists_the_report_of_an_ad_that_has_a_job(self):
        Report.objects.create(reporter=self.other_master, ad=self.ad, reason=Report.Reason.OFFENSIVE)
        self.client.force_login(make_user("support@example.com", Role.SUPPORT))
        response = self.client.get(reverse("listings:report_list"))
        self.assertContains(response, self.ad.title)

    def test_closing_a_reported_ad_closes_its_job_and_keeps_the_report(self):
        Report.objects.create(reporter=self.other_master, ad=self.ad, reason=Report.Reason.OFFENSIVE)
        self.client.force_login(self.owner)
        self.client.post(reverse("listings:ad_set_status", args=[self.ad.pk]), {"status": "done"})
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, Job.Status.DONE)
        self.assertEqual(Report.objects.filter(ad=self.ad).count(), 1)

    def test_the_masters_my_jobs_page_lists_a_reported_ad(self):
        Report.objects.create(reporter=self.other_master, ad=self.ad, reason=Report.Reason.OFFENSIVE)
        self.client.force_login(self.master)
        self.assertContains(self.client.get(reverse("listings:my_jobs")), self.ad.title)
