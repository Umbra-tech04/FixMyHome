"""Moving a job's time: the conflict warning (with a second, confirming button) and the e-mail to the owner."""

import smtplib
from datetime import datetime, timezone as dt_timezone
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import BadHeaderError
from django.urls import reverse

from accounts.models import Role
from listings import schedule
from listings.models import Ad, Application, Job
from listings.tests.test_job_schedule import NOW, at_now
from listings.tests.test_jobs import JobTestCase, make_ad, make_user

# Tuesday 2026-12-08, 10:00 and 14:00 in Belgrade (winter time, UTC+1).
TEN = datetime(2026, 12, 8, 9, 0, tzinfo=dt_timezone.utc)
FOURTEEN = datetime(2026, 12, 8, 13, 0, tzinfo=dt_timezone.utc)


class RescheduleTestCase(JobTestCase):
    """self.job is the job being moved; make_other() adds a second job of the same master."""

    def setUp(self):
        super().setUp()
        self.job = self.make_job(scheduled_at=FOURTEEN)

    def make_other(self, title="Villanyóra cseréje", master=None, **fields):
        ad = make_ad(self.owner, Ad.Status.IN_PROGRESS, title=title, chosen_master=master or self.master)
        return Job.objects.create(ad=ad, master=master or self.master, **fields)


class InspectionConflictTests(RescheduleTestCase):
    """An accepted on-site look of the master books its hour like a job does."""

    def setUp(self):
        super().setUp()
        self.url = reverse("listings:job_schedule", args=[self.job.pk])
        self.client.force_login(self.master)

    def make_look(self, at=TEN, status=Application.Inspection.ACCEPTED, master=None, ad_status=Ad.Status.OPEN):
        ad = make_ad(self.owner, ad_status, title="Lámpa felszerelése")
        return Application.objects.create(ad=ad, master=master or self.master, message="Megnézném.",
                                          inspection_at=at, inspection_status=status)

    def looks(self, start=TEN):
        return schedule.conflicting_inspections(self.job, start)

    def move(self, **data):
        with mock.patch("django.utils.timezone.now", return_value=NOW):
            return self.client.post(self.url, {"date": "2026-12-08", "hour": "10", **data})

    def test_an_accepted_look_in_the_same_hour_conflicts(self):
        look = self.make_look()
        self.assertEqual(self.looks(), [look])
        self.assertEqual(self.looks(FOURTEEN), [])

    def test_a_look_that_books_no_hour_does_not_conflict(self):
        self.make_look(status=Application.Inspection.PROPOSED)
        self.make_look(status=Application.Inspection.REJECTED)
        self.make_look(ad_status=Ad.Status.WITHDRAWN)
        self.make_look(ad_status=Ad.Status.IN_PROGRESS)
        self.make_look(master=make_user("masik@example.com", Role.MASTER))
        self.assertEqual(self.looks(), [])

    def test_the_form_warns_and_the_second_button_saves(self):
        self.make_look()
        response = self.move()
        self.assertContains(response, "Lámpa felszerelése")
        self.assertContains(response, "Helyszíni megtekintés")
        self.assertContains(response, "Mentés mégis")
        self.job.refresh_from_db()
        self.assertEqual(self.job.scheduled_at, FOURTEEN)
        self.assertEqual(self.move(confirm_conflict=response.context["confirm_value"]).status_code, 302)
        self.job.refresh_from_db()
        self.assertEqual(self.job.scheduled_at, TEN)

    def test_a_job_and_a_look_are_listed_together(self):
        self.make_other(scheduled_at=TEN)
        self.make_look()
        response = self.move()
        self.assertContains(response, "Villanyóra cseréje")
        self.assertContains(response, "Lámpa felszerelése")


class ConflictingJobsTests(RescheduleTestCase):
    def conflicts(self, start=TEN):
        return list(schedule.conflicting_jobs(self.job, start))

    def test_an_open_job_of_the_same_master_in_the_same_hour_conflicts(self):
        other = self.make_other(scheduled_at=TEN)
        self.assertEqual(self.conflicts(), [other])

    def test_any_minute_of_the_hour_counts_but_the_next_hour_does_not(self):
        inside = self.make_other("A", scheduled_at=datetime(2026, 12, 8, 9, 59, tzinfo=dt_timezone.utc))
        self.make_other("B", scheduled_at=datetime(2026, 12, 8, 10, 0, tzinfo=dt_timezone.utc))  # 11:00 local
        self.make_other("C", scheduled_at=datetime(2026, 12, 8, 8, 59, tzinfo=dt_timezone.utc))  # 09:59 local
        self.assertEqual(self.conflicts(), [inside])

    def test_in_progress_jobs_conflict_too(self):
        other = self.make_other(scheduled_at=TEN, status=Job.Status.IN_PROGRESS)
        self.assertEqual(self.conflicts(), [other])

    def test_a_done_job_does_not_conflict(self):
        self.make_other(scheduled_at=TEN, status=Job.Status.DONE)
        self.assertEqual(self.conflicts(), [])

    def test_another_masters_job_does_not_conflict(self):
        other_master = make_user("masik@example.com", Role.MASTER)
        self.make_other(master=other_master, scheduled_at=TEN)
        self.assertEqual(self.conflicts(), [])

    def test_a_job_without_a_time_does_not_conflict(self):
        self.make_other()
        self.assertEqual(self.conflicts(), [])

    def test_the_job_itself_is_not_its_own_conflict(self):
        self.assertEqual(self.conflicts(FOURTEEN), [])

    def test_conflicts_come_in_time_order(self):
        late = self.make_other("Késő", scheduled_at=datetime(2026, 12, 8, 9, 40, tzinfo=dt_timezone.utc))
        early = self.make_other("Korai", scheduled_at=datetime(2026, 12, 8, 9, 5, tzinfo=dt_timezone.utc))
        self.assertEqual(self.conflicts(), [early, late])


class RescheduleFormTests(RescheduleTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.master)
        self.url = reverse("listings:job_schedule", args=[self.job.pk])

    def post(self, day="2026-12-08", hour="10", **extra):
        with at_now(NOW):
            return self.client.post(self.url, {"date": day, "hour": hour, **extra})

    def saved_time(self):
        self.job.refresh_from_db()
        return self.job.scheduled_at

    def test_a_job_with_a_time_is_labelled_as_a_move(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Áthelyezés")
        self.assertNotContains(response, "Időpont megadása")

    def test_a_job_without_a_time_is_still_labelled_as_setting_one(self):
        Job.objects.filter(pk=self.job.pk).update(scheduled_at=None)
        response = self.client.get(self.url)
        self.assertContains(response, "Időpont megadása")
        self.assertNotContains(response, "Áthelyezés")

    def test_the_my_jobs_card_offers_the_move(self):
        response = self.client.get(reverse("listings:my_jobs"))
        self.assertContains(response, "Áthelyezés")
        self.assertNotContains(response, "Időpont módosítása")

    def test_no_conflict_saves_straight_away_without_a_warning(self):
        self.make_other(scheduled_at=datetime(2026, 12, 8, 11, 0, tzinfo=dt_timezone.utc))  # 12:00 local
        response = self.post()
        self.assertRedirects(response, reverse("listings:my_jobs"))
        self.assertEqual(self.saved_time(), TEN)

    def test_a_conflict_warns_with_the_other_job_and_does_not_save(self):
        self.make_other("Villanyóra cseréje", scheduled_at=TEN)
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Villanyóra cseréje")
        self.assertContains(response, "2026. december 8. 10:00")
        self.assertContains(response, 'name="confirm_conflict"')
        self.assertEqual([job.ad.title for job in response.context["conflicts"]], ["Villanyóra cseréje"])
        self.assertEqual(self.saved_time(), FOURTEEN)

    def test_the_warning_keeps_the_chosen_day_and_hour_in_the_form(self):
        self.make_other(scheduled_at=TEN)
        response = self.post()
        self.assertContains(response, 'value="2026-12-08"')
        self.assertContains(response, '<option value="10" selected>10:00</option>', html=True)

    def test_confirming_saves_despite_the_conflict(self):
        self.make_other(scheduled_at=TEN)
        response = self.post(confirm_conflict=self.post().context["confirm_value"])
        self.assertRedirects(response, reverse("listings:my_jobs"))
        self.assertEqual(self.saved_time(), TEN)

    def test_the_warning_page_has_the_second_button_with_the_warned_time(self):
        self.make_other(scheduled_at=TEN)
        response = self.post()
        self.assertContains(response, 'name="confirm_conflict" value="2026-12-08T10:00:00+01:00"')
        self.assertContains(response, "Mentés mégis")

    def test_confirming_a_different_time_than_the_warned_one_warns_again(self):
        # The master saw the warning for 10:00, changed the hour to 11:00 (which has a conflict of its own) and
        # pressed the confirm button: the old confirmation does not carry over.
        self.make_other(scheduled_at=TEN)
        self.make_other("Másik", scheduled_at=datetime(2026, 12, 8, 10, 0, tzinfo=dt_timezone.utc))  # 11:00 local
        response = self.post(hour="11", confirm_conflict="2026-12-08T10:00:00+01:00")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.saved_time(), FOURTEEN)

    def test_a_meaningless_confirmation_does_not_skip_the_warning(self):
        self.make_other(scheduled_at=TEN)
        for value in ("1", "", "igen"):
            self.assertEqual(self.post(confirm_conflict=value).status_code, 200, value)
        self.assertEqual(self.saved_time(), FOURTEEN)

    def test_the_confirmed_time_shows_at_once_on_my_jobs_and_in_the_calendar(self):
        self.make_other(scheduled_at=TEN)
        self.post(confirm_conflict="2026-12-08T10:00:00+01:00")
        self.assertContains(self.client.get(reverse("listings:my_jobs")), "2026. december 8. 10:00")
        calendar = self.client.get(reverse("listings:calendar"), {"nezet": "nap", "datum": "2026-12-08"})
        by_hour = {slot.hour: sorted(event.title for event in slot.events) for slot in calendar.context["slots"]}
        self.assertEqual(by_hour[10], ["Csöpög a csap", "Villanyóra cseréje"])
        self.assertEqual(by_hour[14], [])

    def test_confirming_cannot_get_round_the_other_rules(self):
        self.make_other(scheduled_at=TEN)
        response = self.post(day="2026-12-06", confirm_conflict="2026-12-06T10:00:00+01:00")  # past
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.saved_time(), FOURTEEN)

    def test_a_done_or_foreign_job_in_the_hour_gives_no_warning(self):
        self.make_other("Kész", scheduled_at=TEN, status=Job.Status.DONE)
        other_master = make_user("masik@example.com", Role.MASTER)
        self.make_other("Idegen", master=other_master, scheduled_at=TEN)
        self.assertRedirects(self.post(), reverse("listings:my_jobs"))

    def test_keeping_the_same_time_is_not_a_conflict_with_itself(self):
        self.assertRedirects(self.post(hour="14"), reverse("listings:my_jobs"))
        self.assertEqual(self.saved_time(), FOURTEEN)

    def test_saving_the_unchanged_time_does_not_warn_about_a_job_that_shares_its_hour(self):
        # Two jobs already share 14:00 (saved earlier, e.g. after a confirmed warning). Pressing save again
        # without changing anything changes nothing, so there is nothing to warn about.
        self.make_other(scheduled_at=FOURTEEN)
        self.assertRedirects(self.post(hour="14"), reverse("listings:my_jobs"))
        self.assertEqual(self.saved_time(), FOURTEEN)

    def test_moving_onto_the_hour_of_a_job_still_warns_when_the_old_time_was_in_a_shared_hour(self):
        self.make_other(scheduled_at=FOURTEEN)
        self.make_other("Harmadik", scheduled_at=TEN)
        self.assertEqual(self.post(hour="10").status_code, 200)

    def test_a_second_job_in_the_hour_of_a_job_that_became_done_is_fine(self):
        other = self.make_other(scheduled_at=TEN)
        Job.objects.filter(pk=other.pk).update(status=Job.Status.DONE)
        self.assertRedirects(self.post(), reverse("listings:my_jobs"))


class RescheduleEmailTests(RescheduleTestCase):
    """The owner is told about a move, once the transaction is committed (captureOnCommitCallbacks runs those)."""

    def setUp(self):
        super().setUp()
        self.master.name, self.master.phone = "Mester Mihály", "+381 60 111 2222"
        self.master.save()
        self.owner.phone = "+381 60 333 4444"
        self.owner.save()
        self.client.force_login(self.master)
        self.url = reverse("listings:job_schedule", args=[self.job.pk])

    def move(self, day="2026-12-09", hour="10", **extra):
        with self.captureOnCommitCallbacks(execute=True):
            with at_now(NOW):
                return self.client.post(self.url, {"date": day, "hour": hour, **extra}, secure=True)

    def test_a_move_sends_exactly_one_mail_to_the_owner(self):
        self.assertEqual(self.move().status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.owner.email])

    def test_the_mail_has_the_title_the_master_both_times_and_a_full_link_to_the_ad(self):
        self.move()
        message = mail.outbox[0]
        self.assertIn("Csöpög a csap", message.subject)
        self.assertIn("FixMyHome", message.subject)
        body = message.body
        self.assertIn("Szia, Teszt Elek!", body)
        self.assertIn("Csöpög a csap", body)
        self.assertIn("Mester Mihály", body)
        self.assertIn("2026. december 8. 14:00", body)  # the old time, Belgrade wall clock (stored 13:00 UTC)
        self.assertIn("2026. december 9. 10:00", body)  # the new one
        self.assertIn(f"https://testserver{reverse('listings:ad_detail', args=[self.ad.pk])}", body)

    def test_the_mail_is_in_the_owners_language_not_the_masters(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"  # the master browses in Serbian
        self.move()
        self.assertIn("Szia, Teszt Elek!", mail.outbox[0].body)
        self.assertIn("2026. december 9. 10:00", mail.outbox[0].body)

    def test_a_serbian_owner_gets_it_in_serbian_from_a_hungarian_master(self):
        self.owner.language = "sr-latn"
        self.owner.save()
        self.move()
        self.assertIn("Zdravo, Teszt Elek!", mail.outbox[0].body)
        self.assertNotIn("Szia", mail.outbox[0].body)

    def test_the_mail_has_no_phone_number_or_other_personal_data(self):
        self.move()
        message = mail.outbox[0]
        text = message.subject + message.body
        for private in (self.master.phone, self.owner.phone, self.master.email, "111 2222"):
            self.assertNotIn(private, text)
        self.assertEqual(message.cc + message.bcc, [])

    def test_the_mail_goes_out_only_after_the_commit(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            with at_now(NOW):
                self.client.post(self.url, {"date": "2026-12-09", "hour": "10"})
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(mail.outbox, [])
        callbacks[0]()
        self.assertEqual(len(mail.outbox), 1)

    def test_no_mail_when_the_time_is_set_for_the_first_time(self):
        Job.objects.filter(pk=self.job.pk).update(scheduled_at=None)
        self.assertEqual(self.move().status_code, 302)
        self.assertEqual(mail.outbox, [])

    def test_no_mail_when_the_time_does_not_change(self):
        self.assertEqual(self.move(day="2026-12-08", hour="14").status_code, 302)
        self.assertEqual(mail.outbox, [])

    def test_no_mail_for_an_inactive_owner_but_the_move_is_saved(self):
        self.owner.is_active = False
        self.owner.save()
        self.assertEqual(self.move().status_code, 302)
        self.assertEqual(mail.outbox, [])
        self.job.refresh_from_db()
        self.assertEqual(self.job.scheduled_at, datetime(2026, 12, 9, 9, 0, tzinfo=dt_timezone.utc))

    def test_no_mail_while_only_the_conflict_warning_is_shown(self):
        self.make_other(scheduled_at=datetime(2026, 12, 9, 9, 0, tzinfo=dt_timezone.utc))
        response = self.move()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mail.outbox, [])

    def test_a_confirmed_move_over_a_conflict_sends_one_mail(self):
        self.make_other(scheduled_at=datetime(2026, 12, 9, 9, 0, tzinfo=dt_timezone.utc))
        self.assertEqual(self.move(confirm_conflict="2026-12-09T10:00:00+01:00").status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_refused_time_sends_no_mail(self):
        self.assertEqual(self.move(day="2026-12-06").status_code, 400)
        self.assertEqual(mail.outbox, [])

    def test_a_new_line_in_the_title_cannot_break_the_subject(self):
        Ad.objects.filter(pk=self.ad.pk).update(title="Csap\nBcc: x@example.com")
        self.assertEqual(self.move().status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("\n", mail.outbox[0].subject)

    def test_any_other_delivery_error_after_the_commit_does_not_break_the_page_either(self):
        # on_commit runs after the save: whatever the mail backend raises (a bad configuration, a header error),
        # the move stays saved and the master gets the normal redirect, not a 500.
        for error in (ImproperlyConfigured("secret setting"), ValueError("secret text"), BadHeaderError("x")):
            with self.subTest(error=type(error).__name__):
                Job.objects.filter(pk=self.job.pk).update(scheduled_at=FOURTEEN)
                with mock.patch("listings.emails.send_mail", side_effect=error):
                    with self.assertLogs("listings.emails", level="ERROR") as logs:
                        response = self.move()
                self.assertRedirects(response, reverse("listings:my_jobs"))
                self.job.refresh_from_db()
                self.assertEqual(self.job.scheduled_at, datetime(2026, 12, 9, 9, 0, tzinfo=dt_timezone.utc))
                self.assertIn(type(error).__name__, " ".join(logs.output))
                self.assertNotIn("secret", " ".join(logs.output))

    def test_a_failing_delivery_keeps_the_move_and_logs_only_the_exception_type(self):
        error = smtplib.SMTPRecipientsRefused({self.owner.email: (550, b"no such user")})
        with mock.patch("listings.emails.send_mail", side_effect=error):
            with self.assertLogs("listings.emails", level="ERROR") as logs:
                response = self.move()
        self.assertRedirects(response, reverse("listings:my_jobs"))
        self.job.refresh_from_db()
        self.assertEqual(self.job.scheduled_at, datetime(2026, 12, 9, 9, 0, tzinfo=dt_timezone.utc))
        text = " ".join(logs.output)
        self.assertIn("SMTPRecipientsRefused", text)
        self.assertNotIn(self.owner.email, text)
        self.assertNotIn("no such user", text)
