"""listings.Job: the work done for an ad, from the master taking it to the owner closing it."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Role, User
from listings.models import Ad, Application, Category, Job
from listings.tests.test_job_confirm import finish_job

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


class OwnerPhoneTests(JobTestCase):
    """The master of an unfinished job sees the owner's phone number on the ad page; nobody else does."""

    PHONE = "+381641234567"

    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.owner.pk).update(phone=self.PHONE)

    def page(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("listings:ad_detail", args=[self.ad.pk]))

    def test_the_master_of_the_job_sees_it_as_a_call_link(self):
        for status in (Job.Status.ASSIGNED, Job.Status.IN_PROGRESS, Job.Status.DISPUTED):
            Job.objects.all().delete()
            self.make_job(status=status)
            self.assertContains(self.page(self.master), f'<a href="tel:{self.PHONE}">{self.PHONE}</a>', html=True)

    def test_other_masters_and_the_support_do_not_see_it(self):
        self.make_job()
        for user in (make_user("masik@example.com", Role.MASTER), make_user("ugyfel@example.com", Role.SUPPORT)):
            self.assertNotContains(self.page(user), self.PHONE)

    def test_an_applicant_does_not_see_it_before_being_chosen(self):
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.OPEN, chosen_master=None)
        Application.objects.create(ad=self.ad, master=self.master, message="Ráérek.")
        self.assertNotContains(self.page(self.master), self.PHONE)

    def test_it_disappears_when_the_job_is_closed(self):
        self.make_job(status=Job.Status.DONE)
        self.assertNotContains(self.page(self.master), self.PHONE)

    def test_no_empty_row_without_a_phone_number(self):
        User.objects.filter(pk=self.owner.pk).update(phone="")
        self.make_job()
        self.assertNotContains(self.page(self.master), "tel:")

    def test_the_owner_is_told_before_choosing(self):
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.OPEN, chosen_master=None)
        Application.objects.create(ad=self.ad, master=self.master, message="Ráérek.")
        self.assertContains(self.page(self.owner), "A kiválasztott mester látni fogja a telefonszámodat.")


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

    # Confirming and closing a job (both sides, US-4): test_job_confirm.


class AdCloseTests(JobTestCase):
    def test_the_owner_alone_cannot_close_an_ad_with_an_open_job(self):
        for status in (Job.Status.ASSIGNED, Job.Status.IN_PROGRESS):
            job = Job.objects.update_or_create(ad=self.ad, defaults={"master": self.master, "status": status})[0]
            with self.assertRaises(ValidationError):
                Ad.objects.get(pk=self.ad.pk).close()
            self.ad.refresh_from_db()
            job.refresh_from_db()
            self.assertEqual((self.ad.status, job.status, job.closed_at), (Ad.Status.IN_PROGRESS, status, None))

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


class OwnerViewTests(JobTestCase):
    def test_choosing_a_master_in_the_view_creates_the_job(self):
        ad = make_ad(self.owner, title="Új hirdetés")
        application = Application.objects.create(ad=ad, master=self.master)
        self.client.force_login(self.owner)
        self.client.post(reverse("listings:choose_master", args=[ad.pk, application.pk]))
        self.assertEqual(Job.objects.get(ad=ad).status, Job.Status.ASSIGNED)

    def test_a_job_that_already_exists_gives_a_message_not_a_server_error(self):
        # A parallel double click: the ad was open when this request read it, but the Job exists by now.
        ad = make_ad(self.owner, title="Új hirdetés")
        application = Application.objects.create(ad=ad, master=self.master)
        Job.objects.create(ad=ad, master=self.master)
        self.client.force_login(self.owner)
        response = self.client.post(reverse("listings:choose_master", args=[ad.pk, application.pk]), follow=True)
        self.assertEqual(response.status_code, 200)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.OPEN)
        self.assertContains(response, "már van munka")

    def test_owner_closing_the_ad_of_a_job_is_refused_with_a_message(self):
        # Two-sided confirmation (US-4): the owner's "Kész" is only one of the two.
        job = self.make_job(status=Job.Status.IN_PROGRESS)
        self.client.force_login(self.owner)
        response = self.client.post(reverse("listings:ad_set_status", args=[self.ad.pk]), {"status": "done"},
                                    follow=True)
        self.assertContains(response, "Kész")
        job.refresh_from_db()
        self.ad.refresh_from_db()
        self.assertEqual((self.ad.status, job.status), (Ad.Status.IN_PROGRESS, Job.Status.IN_PROGRESS))

    def test_owner_closing_an_ad_without_a_job(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("listings:ad_set_status", args=[self.ad.pk]), {"status": "done"})
        self.ad.refresh_from_db()
        self.assertEqual(self.ad.status, Ad.Status.DONE)

    def test_an_integrity_error_other_than_an_existing_job_is_not_reported_as_one(self):
        # Here the master is the ad's owner: the database refuses it, and that must not read "already has a job".
        ad = make_ad(self.owner, title="Új hirdetés")
        application = Application.objects.create(ad=ad, master=self.owner)
        self.client.force_login(self.owner)
        with self.assertRaises(IntegrityError):
            self.client.post(reverse("listings:choose_master", args=[ad.pk, application.pk]))
        self.assertFalse(Job.objects.filter(ad=ad).exists())


class JobStartViewTests(JobTestCase):
    def url(self, job):
        return reverse("listings:job_start", args=[job.pk])

    def test_master_starts_their_own_job(self):
        job = self.make_job()
        self.client.force_login(self.master)
        response = self.client.post(self.url(job))
        self.assertRedirects(response, reverse("listings:my_jobs"))
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.IN_PROGRESS)

    def test_another_masters_job_is_a_404_and_stays_unchanged(self):
        job = self.make_job()
        self.client.force_login(make_user("masik@example.com", Role.MASTER))
        self.assertEqual(self.client.post(self.url(job)).status_code, 404)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ASSIGNED)

    def test_non_masters_cannot_start_a_job(self):
        job = self.make_job()
        for user in (self.owner, make_user("tamogatas@example.com", Role.SUPPORT)):
            self.client.force_login(user)
            self.assertEqual(self.client.post(self.url(job)).status_code, 403, user.role)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ASSIGNED)

    def test_anonymous_is_sent_to_login_and_nothing_changes(self):
        job = self.make_job()
        response = self.client.post(self.url(job))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/belepes/"), response["Location"])
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ASSIGNED)

    def test_get_does_not_start_it(self):
        job = self.make_job()
        self.client.force_login(self.master)
        self.assertEqual(self.client.get(self.url(job)).status_code, 405)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ASSIGNED)

    def test_a_started_or_closed_job_cannot_be_started_again(self):
        self.client.force_login(self.master)
        for status in (Job.Status.IN_PROGRESS, Job.Status.DONE):
            job = self.make_job(status=status)
            response = self.client.post(self.url(job), follow=True)
            self.assertContains(response, "Ez az állapotváltás nem lehetséges")
            job.refresh_from_db()
            self.assertEqual(job.status, status)
            job.delete()


class MyJobsViewTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.assigned = self.make_job()
        self.started = Job.objects.create(
            ad=make_ad(self.owner, Ad.Status.IN_PROGRESS, title="Folyamatban lévő", chosen_master=self.master),
            master=self.master, status=Job.Status.IN_PROGRESS,
        )
        self.done = Job.objects.create(
            ad=make_ad(self.owner, Ad.Status.DONE, title="Lezárt munka", chosen_master=self.master),
            master=self.master, status=Job.Status.DONE,
        )
        other = make_user("masik@example.com", Role.MASTER)
        Job.objects.create(ad=make_ad(self.owner, Ad.Status.IN_PROGRESS, title="Más munkája", chosen_master=other),
                           master=other)
        self.client.force_login(self.master)

    def titles(self, **params):
        response = self.client.get(reverse("listings:my_jobs"), params)
        self.assertEqual(response.status_code, 200)
        return {job.ad.title for job in response.context["jobs"]}

    def test_default_tab_is_all_of_my_jobs_and_never_another_masters(self):
        self.assertEqual(self.titles(), {"Csöpög a csap", "Folyamatban lévő", "Lezárt munka"})

    def test_tabs_filter_by_the_job_status(self):
        self.assertEqual(self.titles(allapot="assigned"), {"Csöpög a csap"})
        self.assertEqual(self.titles(allapot="in_progress"), {"Folyamatban lévő"})
        self.assertEqual(self.titles(allapot="closed"), {"Lezárt munka"})
        self.assertEqual(len(self.titles(allapot="all")), 3)

    def test_unknown_tab_falls_back_to_all(self):
        self.assertEqual(len(self.titles(allapot="bármi")), 3)

    def test_tab_bar_has_the_four_tabs_with_all_selected_by_default(self):
        response = self.client.get(reverse("listings:my_jobs"))
        self.assertEqual([label for _, label in response.context["filters"]],
                         ["Elvállalva", "Folyamatban", "Lezárva", "Mind"])
        self.assertEqual(response.context["selected"], "all")

    def test_card_shows_the_job_status_and_the_start_button_only_for_assigned_jobs(self):
        response = self.client.get(reverse("listings:my_jobs"))
        self.assertContains(response, 'class="badge badge-accepted">Elvállalva<')
        self.assertContains(response, 'class="badge badge-progress">Folyamatban<')
        self.assertContains(response, 'class="badge badge-closed">Lezárva<')
        self.assertContains(response, "Még nincs időpont")
        self.assertContains(response, reverse("listings:job_start", args=[self.assigned.pk]))
        self.assertNotContains(response, reverse("listings:job_start", args=[self.started.pk]))
        self.assertNotContains(response, reverse("listings:job_start", args=[self.done.pk]))
        self.assertContains(response, "Munka megkezdése", count=1)

    def test_an_ad_without_a_job_is_not_listed(self):
        # chosen_master alone no longer makes a job: the page reads the Job table.
        Job.objects.filter(pk=self.assigned.pk).delete()
        self.assertNotIn("Csöpög a csap", self.titles())

    def test_users_and_anonymous_cannot_open_it(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("listings:my_jobs")).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("listings:my_jobs")).status_code, 302)


class AdCloseWithDoneJobTests(JobTestCase):
    def test_a_job_that_is_already_done_does_not_block_closing_the_ad(self):
        # Possible after an admin edit: the ad is still in progress, its job is already done.
        job = finish_job(self.make_job())
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.IN_PROGRESS)
        closed_at = job.closed_at
        self.ad.close()
        self.ad.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(self.ad.status, Ad.Status.DONE)
        self.assertEqual(job.closed_at, closed_at)


class JobAdminTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_superuser(email="admin@example.com", password=PASSWORD, name="Admin"))

    def test_changelist_lists_ad_master_and_status(self):
        self.make_job()
        response = self.client.get(reverse("admin:listings_job_changelist"))
        self.assertContains(response, "Csöpög a csap")
        self.assertContains(response, "mester@example.com")
        self.assertContains(response, "Elvállalva")

    def test_admin_shows_the_message_for_a_closing_time_on_an_open_job(self):
        job = self.make_job()
        response = self.client.post(reverse("admin:listings_job_change", args=[job.pk]), {
            "ad": self.ad.pk, "master": self.master.pk, "status": Job.Status.IN_PROGRESS,
            "closed_at_0": "2026-12-01", "closed_at_1": "10:00:00",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Csak lezárt munkának lehet lezárási ideje.")
        job.refresh_from_db()
        self.assertEqual((job.status, job.closed_at), (Job.Status.ASSIGNED, None))


class StaleAdTests(TestCase):
    """The ad was read, then changed by another request; the saved status must not be overwritten blindly."""

    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_user("mester@example.com", Role.MASTER)

    def test_choosing_on_a_stale_open_ad_that_was_withdrawn_meanwhile_is_refused(self):
        ad = make_ad(self.owner)
        stale = Ad.objects.get(pk=ad.pk)
        Ad.objects.filter(pk=ad.pk).update(status=Ad.Status.WITHDRAWN)
        with self.assertRaises(ValidationError):
            stale.choose(self.master)
        ad.refresh_from_db()
        self.assertEqual((ad.status, ad.chosen_master), (Ad.Status.WITHDRAWN, None))
        self.assertFalse(Job.objects.exists())

    def test_closing_a_stale_in_progress_ad_that_was_closed_meanwhile_is_refused(self):
        ad = make_ad(self.owner)
        ad.choose(self.master)
        stale = Ad.objects.get(pk=ad.pk)
        closed_at = finish_job(Job.objects.get(ad=ad)).closed_at
        with self.assertRaises(ValidationError):
            stale.close()
        self.assertEqual(Job.objects.get(ad=ad).closed_at, closed_at)


class JobFormAndTextTests(JobTestCase):
    def test_start_needs_a_csrf_token(self):
        from django.test import Client
        job = self.make_job()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.master)
        self.assertEqual(client.post(reverse("listings:job_start", args=[job.pk])).status_code, 403)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ASSIGNED)
        page = client.get(reverse("listings:my_jobs"))
        self.assertContains(page, "csrfmiddlewaretoken")

    def test_each_empty_tab_says_what_is_missing(self):
        self.client.force_login(self.master)
        texts = {
            "assigned": "Nincs elvállalt, még meg nem kezdett munkád.",
            "in_progress": "Most nincs folyamatban lévő munkád.",
            "closed": "Még egy munkát sem zártak le.",
        }
        for tab, text in texts.items():
            self.assertContains(self.client.get(reverse("listings:my_jobs"), {"allapot": tab}), text)
