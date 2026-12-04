"""Helyszíni megtekintés (US-8, 2. sprint): a mester jelentkezéskor (vagy később) időpontot javasol, a hirdető
elfogadja vagy elutasítja, az elfogadott időpont mindkettőjüknél és a mester naptárában is látszik."""

from datetime import datetime, time, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from listings import schedule
from listings.models import Ad, Application, Job
from listings.tests.test_sprint1 import make_ad, make_master, make_user


def future_slot(days=3, hour=10):
    day = timezone.localdate() + timedelta(days=days)
    return day, hour, timezone.make_aware(datetime.combine(day, time(hour)))


def slot_data(days=3, hour=10, prefix="inspection-"):
    day, hour, _ = future_slot(days, hour)
    return {f"{prefix}date": day.isoformat(), f"{prefix}hour": str(hour)}


class InspectionModelTests(TestCase):
    def setUp(self):
        self.ad = make_ad(make_user("anna@example.com"))
        self.application = Application.objects.create(ad=self.ad, master=make_master("bela@example.com"))

    def test_propose_then_accept(self):
        at = future_slot()[2]
        self.application.propose_inspection(at)
        self.assertEqual((self.application.inspection_at, self.application.inspection_status), (at, "proposed"))
        self.application.answer_inspection(True)
        self.assertEqual(self.application.inspection_status, "accepted")

    def test_rejected_can_be_proposed_again_but_accepted_cannot(self):
        self.application.propose_inspection(future_slot()[2])
        self.application.answer_inspection(False)
        self.application.propose_inspection(future_slot(4)[2])
        self.assertEqual(self.application.inspection_status, "proposed")
        self.application.answer_inspection(True)
        with self.assertRaises(ValidationError):
            self.application.propose_inspection(future_slot(5)[2])

    def test_nothing_to_answer_without_proposal(self):
        with self.assertRaises(ValidationError):
            self.application.answer_inspection(True)

    def test_past_proposal_cannot_be_accepted_only_rejected(self):
        self.application.propose_inspection(timezone.now() - timedelta(hours=1))
        with self.assertRaises(ValidationError):
            self.application.answer_inspection(True)
        self.application.answer_inspection(False)
        self.assertEqual(self.application.inspection_status, "rejected")

    def test_database_refuses_time_without_status_and_status_without_time(self):
        for fields in ({"inspection_at": timezone.now()}, {"inspection_status": "proposed"}, {"inspection_status": "x",
                                                                                              "inspection_at": timezone.now()}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                Application.objects.filter(pk=self.application.pk).update(**fields)


class ApplyWithInspectionTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.master = make_master("bela@example.com")
        self.client.force_login(self.master)
        self.url = reverse("listings:apply", args=[self.ad.pk])

    def test_apply_without_inspection_is_still_fine(self):
        self.client.post(self.url, {"message": "Vállalom."})
        application = Application.objects.get()
        self.assertEqual((application.inspection_at, application.inspection_status), (None, ""))

    def test_apply_with_inspection_time_proposes_it(self):
        self.client.post(self.url, {"message": "Megnézném előbb.", **slot_data()})
        application = Application.objects.get()
        self.assertEqual(application.inspection_status, "proposed")
        self.assertEqual(application.inspection_at, future_slot()[2])

    def test_half_filled_time_is_an_error_and_nothing_is_saved(self):
        day = slot_data()["inspection-date"]
        response = self.client.post(self.url, {"message": "x", "inspection-date": day})
        self.assertContains(response, "Add meg a megtekintés óráját is.", status_code=400)
        self.assertFalse(Application.objects.exists())

    def test_past_time_is_an_error(self):
        response = self.client.post(self.url, {"message": "x", **slot_data(days=-2)})
        self.assertContains(response, "Múltbeli időpontot nem adhatsz meg.", status_code=400)
        self.assertFalse(Application.objects.exists())

    def test_apply_form_offers_the_time(self):
        response = self.client.get(reverse("listings:ad_detail", args=[self.ad.pk]))
        self.assertContains(response, 'name="inspection-date"')
        self.assertContains(response, 'name="inspection-hour"')
        self.assertContains(response, "Helyszíni megtekintés (nem kötelező)")


class ProposeAndAnswerTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.ad = make_ad(self.owner)
        self.master = make_master("bela@example.com")
        self.application = Application.objects.create(ad=self.ad, master=self.master)
        self.detail = reverse("listings:ad_detail", args=[self.ad.pk])
        self.propose_url = reverse("listings:propose_inspection", args=[self.ad.pk])
        self.answer_url = reverse("listings:answer_inspection", args=[self.ad.pk, self.application.pk])

    def propose(self, **kwargs):
        self.client.force_login(self.master)
        return self.client.post(self.propose_url, slot_data(**kwargs))

    def answer(self, accept):
        self.client.force_login(self.owner)
        return self.client.post(self.answer_url, {"accept": "1" if accept else "0"})

    def refresh(self):
        self.application.refresh_from_db()
        return self.application

    def test_master_proposes_after_applying(self):
        self.assertRedirects(self.propose(), self.detail)
        self.assertEqual(self.refresh().inspection_status, "proposed")

    def test_owner_sees_proposal_and_answer_buttons(self):
        self.propose()
        self.client.force_login(self.owner)
        response = self.client.get(self.detail)
        self.assertContains(response, "Helyszíni megtekintés")
        self.assertContains(response, self.answer_url, count=2)
        self.assertContains(response, "Javasolva")

    def test_owner_accepts_and_both_see_it(self):
        self.propose()
        self.assertRedirects(self.answer(True), self.detail)
        self.assertEqual(self.refresh().inspection_status, "accepted")
        response = self.client.get(self.detail)
        self.assertContains(response, "Elfogadva")
        self.assertNotContains(response, self.answer_url)
        self.client.force_login(self.master)
        response = self.client.get(self.detail)
        self.assertContains(response, "A hirdető elfogadta")
        self.assertNotContains(response, self.propose_url)  # an accepted time is final

    def test_owner_rejects_and_master_can_propose_again(self):
        self.propose()
        self.answer(False)
        self.assertEqual(self.refresh().inspection_status, "rejected")
        self.client.force_login(self.master)
        self.assertContains(self.client.get(self.detail), "Új időpont javaslása")
        self.propose(days=5)
        self.assertEqual(self.refresh().inspection_status, "proposed")
        self.assertEqual(self.application.inspection_at, future_slot(5)[2])

    def test_answer_without_proposal_changes_nothing(self):
        self.answer(True)
        self.assertEqual(self.refresh().inspection_status, "")

    def test_unknown_answer_changes_nothing(self):
        self.propose()
        self.client.force_login(self.owner)
        self.client.post(self.answer_url, {"accept": "talán"})
        self.assertEqual(self.refresh().inspection_status, "proposed")

    def test_invalid_proposal_shows_error(self):
        self.client.force_login(self.master)
        response = self.client.post(self.propose_url, {"inspection-date": "", "inspection-hour": "10"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.refresh().inspection_status, "")

    def test_no_proposal_or_answer_once_the_ad_is_not_open(self):
        self.propose()
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.WITHDRAWN)
        self.answer(True)
        self.assertEqual(self.refresh().inspection_status, "proposed")
        self.answer(False)
        self.propose(days=6)
        self.assertEqual(self.refresh().inspection_at, future_slot()[2])

    def test_master_without_application_gets_404(self):
        self.client.force_login(make_master("cili@example.com"))
        self.assertEqual(self.client.post(self.propose_url, slot_data()).status_code, 404)

    def test_only_the_owner_answers(self):
        self.propose()
        self.client.force_login(make_user("dora@example.com"))
        self.assertEqual(self.client.post(self.answer_url, {"accept": "1"}).status_code, 404)
        self.client.force_login(self.master)
        self.assertEqual(self.client.post(self.answer_url, {"accept": "1"}).status_code, 403)
        self.assertEqual(self.refresh().inspection_status, "proposed")

    def test_get_is_not_allowed(self):
        self.client.force_login(self.master)
        self.assertEqual(self.client.get(self.propose_url).status_code, 405)


class InspectionCalendarTests(TestCase):
    def setUp(self):
        self.owner = make_user("anna@example.com")
        self.master = make_master("bela@example.com")
        self.ad = make_ad(self.owner)
        self.at = future_slot()[2]
        self.application = Application.objects.create(
            ad=self.ad, master=self.master, inspection_at=self.at, inspection_status="accepted",
        )

    def events(self):
        start, end = schedule.bounds(timezone.localdate(), 30)
        return schedule.events_between(self.master, start, end)

    def test_accepted_inspection_is_on_the_calendar_and_books_its_hour(self):
        [event] = self.events()
        self.assertEqual(event.start, self.at)
        self.assertIn("Helyszíni megtekintés", event.detail)
        self.assertTrue(event.blocks_slot)

    def test_proposed_or_rejected_is_not_on_the_calendar(self):
        for status in ("proposed", "rejected"):
            Application.objects.filter(pk=self.application.pk).update(inspection_status=status)
            self.assertEqual(self.events(), [])

    def test_withdrawn_ad_or_other_chosen_master_drops_it(self):
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.WITHDRAWN)
        self.assertEqual(self.events(), [])
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.IN_PROGRESS,
                                                chosen_master=make_master("cili@example.com"))
        self.assertEqual(self.events(), [])

    def test_chosen_master_keeps_it_without_booking_the_hour(self):
        Ad.objects.filter(pk=self.ad.pk).update(status=Ad.Status.IN_PROGRESS, chosen_master=self.master)
        [event] = self.events()
        self.assertFalse(event.blocks_slot)

    def test_calendar_page_shows_it(self):
        self.client.force_login(self.master)
        day = timezone.localtime(self.at).date().isoformat()
        response = self.client.get(reverse("listings:calendar"), {"nezet": "nap", "datum": day})
        self.assertContains(response, self.ad.title)
        self.assertContains(response, "Helyszíni megtekintés")

    def test_apply_form_in_serbian(self):
        from django.conf import settings
        from django.utils import translation
        self.addCleanup(translation.activate, settings.LANGUAGE_CODE)
        other = make_ad(self.owner)
        self.client.force_login(make_master("cili@example.com"))
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sr-latn"
        response = self.client.get(reverse("listings:ad_detail", args=[other.pk]))
        self.assertContains(response, "Pregled na licu mesta (nije obavezno)")
        self.assertContains(response, "Dan pregleda")
        self.assertNotContains(response, "Helyszíni megtekintés")

    def test_other_master_does_not_see_it(self):
        start, end = schedule.bounds(timezone.localdate(), 30)
        self.assertEqual(schedule.events_between(make_master("cili@example.com"), start, end), [])
