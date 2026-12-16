from datetime import datetime, time, timedelta
from pathlib import Path
from secrets import token_urlsafe

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.invitations import INVITATION_LIFETIME
from accounts.models import Company, CompanyStatus, MasterProfile, Role, User
from accounts.tokens import company_invitation_token_digest
from listings.audit import delete_with_log
from listings.geo import CITIES
from listings.models import (
    CATEGORY_NAMES, Ad, AdImage, Application, Category, DeletionLog, Job, Rating, Report, ServiceListing,
)
from tickets.models import Ticket, TicketMessage, TicketStatusChange

PASSWORD = "test1234"

# (e-mail, név, szakmák (az első a kulcsa a lenti táblákban), település, elérhető)
MASTERS = [
    ("villanyszerelo@fixmyhome.test", "Kovács Péter", ["Villanyszerelő"], "Szabadka", True),
    ("vizszerelo@fixmyhome.test", "Nagy István", ["Vízszerelő", "Burkoló"], "Palics", True),
    ("festo@fixmyhome.test", "Szabó Anna", ["Festő"], "Topolya", True),
    ("asztalos@fixmyhome.test", "Tóth Gábor", ["Asztalos", "Lakatos"], "Zenta", False),
]

OPEN, IN_PROGRESS, DONE, WITHDRAWN = Ad.Status.OPEN, Ad.Status.IN_PROGRESS, Ad.Status.DONE, Ad.Status.WITHDRAWN
CUSTOMER = "felhasznalo@fixmyhome.test"
SECOND_CUSTOMER = "felhasznalo2@fixmyhome.test"
SUPPORT = "ugyfelszolgalat@fixmyhome.test"

# (e-mail, cégnév, adószám, székhely, kapcsolattartó, állapot, a cég mesterei)
COMPANIES = [
    ("ceg@fixmyhome.test", "Bácskai Felújító Kft.", "101234567", "Szabadka, Korzó 1.", "Horváth Márta",
     CompanyStatus.APPROVED, ["festo@fixmyhome.test"]),
    ("ceg2@fixmyhome.test", "Tisza Szerviz Kft.", "107654321", "Zenta, Fő utca 5.", "Kiss László",
     CompanyStatus.PENDING, []),
]
# A jóváhagyott cég függő meghívója (a Meghívók oldal ne legyen üres); a link tokenjét senki nem kapja meg.
INVITED_EMAIL = "meghivott.mester@example.com"

# (cím, leírás, kategória, település, állapot, kiválasztott mester szakmája)
ADS = [
    ("Csöpög a konyhai csap", "Napok óta csöpög a csap, a tömítést kellene cserélni.", "Vízszerelő", "Szabadka", OPEN, None),
    ("Nem működik a konnektor", "A nappaliban két konnektor nem ad áramot, a biztosíték rendben van.", "Villanyszerelő", "Szabadka", OPEN, None),
    ("Szobafestés, 2 szoba", "Két kb. 15 m²-es szoba festése, a bútorokat kipakoljuk.", "Festő", "Szabadka", OPEN, None),
    ("Csillár felszerelése a nappaliba", "Megvan a lámpa, csak fel kellene szerelni. 2,8 m a belmagasság.", "Villanyszerelő", "Palics", OPEN, None),
    ("Fürdőszoba csempézése", "Kb. 12 m² falburkolat, a csempét már megvettük.", "Burkoló", "Szabadka", OPEN, None),
    ("Zárcsere a bejárati ajtón", "Akad a zár, új hengerbetét kellene, lehetőleg még a héten.", "Lakatos", "Palics", OPEN, None),
    ("Kiégett a konyhai biztosíték", "Tegnap óta a konyhában egyik konnektor sem működik, a biztosíték mindig lecsap.", "Villanyszerelő", "Szabadka", IN_PROGRESS, "Villanyszerelő"),
    ("Villanyóra-szekrény cseréje", "Régi, rozsdás mérőszekrény cseréje az előírások szerint.", "Villanyszerelő", "Szabadka", DONE, "Villanyszerelő"),
    ("Radiátor cseréje a hálószobában", "A régi radiátor szivárog, újra cserélném. Közben megoldódott, nem aktuális.", "Vízszerelő", "Szabadka", WITHDRAWN, None),
]

# (hirdetés címe, mester szakmája, üzenet): a Hirdetéseim és a Munkáim ne legyen üres
APPLICATIONS = [
    ("Csöpög a konyhai csap", "Vízszerelő", "Holnap délelőtt ki tudok menni, a tömítés nálam van."),
    ("Fürdőszoba csempézése", "Vízszerelő", "Burkolást is vállalok; küldene képet a falról, ahol a csempe lesz?"),
    ("Kiégett a konyhai biztosíték", "Villanyszerelő", "Ma délután ráérek, hozom a műszert is."),
    ("Villanyóra-szekrény cseréje", "Villanyszerelő", "Vállalom, az anyagot is beszerzem."),
    ("Lámpák cseréje az irodában", "Villanyszerelő", "Ma reggel kezdek, LED panelekre cserélem."),
    ("Kábelezés a garázsban", "Villanyszerelő", "Holnap délután ráérek."),
]

# Ezekben a jelentkezésekben a mester több képet kér a hirdetőtől.
WANTS_MORE_IMAGES = {"Fürdőszoba csempézése"}

# A második hirdető hirdetései (ugyanolyan szerkezet, mint az ADS): a munkák két hirdetőhöz tartozzanak.
SECOND_CUSTOMER_ADS = [
    ("Lámpák cseréje az irodában", "Hat régi fénycsőlámpa cseréje LED panelekre egy kis irodában.", "Villanyszerelő", "Szabadka", IN_PROGRESS, "Villanyszerelő"),
    ("Kábelezés a garázsban", "Új áramkör a garázsba: két konnektor és egy lámpa.", "Villanyszerelő", "Szabadka", IN_PROGRESS, "Villanyszerelő"),
]

# Lezárt munkák különböző mestereknél (a hirdetés is Lezárva, ahogy az Ad.close csinálja): a mesterek átlagához.
# A hirdető a felhasználó; a mester a szakmája első mestere (lásd MASTERS).
CLOSED_ADS = [
    ("Fürdőkád csaptelepének cseréje", "Régi, kopott csaptelep cseréje a fürdőkádnál.", "Vízszerelő", "Palics", DONE, "Vízszerelő"),
    ("Hálószoba kifestése", "Egy 16 m²-es hálószoba festése, a bútorokat már kipakoltuk.", "Festő", "Szabadka", DONE, "Festő"),
    ("Konnektor cseréje a konyhában", "Törött konnektor cseréje, a vezetékezés rendben van.", "Villanyszerelő", "Szabadka", DONE, "Villanyszerelő"),
]

# Vitatott munka: a második hirdető panaszt tett (a munka Vitatott, a hirdetés Folyamatban marad; a panaszhoz tartozó
# hibajegy a TICKETS-ben van).
DISPUTED_ADS = [
    ("Fürdőszobai villanyszerelés", "Két lámpa és a tükörvilágítás bekötése; a munka után a világítás nem működik.", "Villanyszerelő", "Szabadka", IN_PROGRESS, "Villanyszerelő"),
]

ALL_ADS = ADS + CLOSED_ADS + SECOND_CUSTOMER_ADS + DISPUTED_ADS

# Alapból a hirdetés állapotából jön a munka állapota (Folyamatban hirdetés -> Elvállalva, Lezárt -> Lezárva);
# ami ettől eltér, itt van.
JOB_STATUS = {
    "Lámpák cseréje az irodában": Job.Status.IN_PROGRESS,
    "Fürdőszobai villanyszerelés": Job.Status.DISPUTED,
}


def job_times(today):
    """A bemutató-munkák időpontja a futtatás napjához képest: (nap, óra). A mai munka és a hét hétfői munkája mindig az
    aktuális hétre esik, így a naptár a hét bármelyik napján mutat munkát. A két holnapi munka az áthelyezési
    figyelmeztetés bemutatására való: Kiégett… 10:00, Kábelezés… 14:00 (a kettő órája különbözik, mentve nincs dupla
    foglalás; a 14:00-s munkát a 10:00-ra áttéve megjelenik a figyelmeztetés)."""
    monday = today - timedelta(days=today.weekday())
    tomorrow = today + timedelta(days=1)
    return {
        "Lámpák cseréje az irodában": (today, 9),
        "Villanyóra-szekrény cseréje": (monday, 8),
        "Kiégett a konyhai biztosíték": (tomorrow, 10),
        "Kábelezés a garázsban": (tomorrow, 14),
        # A 3. sprint munkái (lezárt és vitatott): a hét hétfőjén, más órában, mint a fentiek; ezek nem foglalnak.
        "Hálószoba kifestése": (monday, 9),
        "Fürdőkád csaptelepének cseréje": (monday, 10),
        "Konnektor cseréje a konyhában": (monday, 13),
        "Fürdőszobai villanyszerelés": (monday, 15),
    }


# (mester szakmája, megnevezés, leírás, kategória, működési terület, összeg din, egység, kiinduló ár)
# Összeg nélkül (None) egy régi típusú sor készül: csak a régi árkategóriával, "Ár egyeztetés alapján" felirattal.
SERVICES = [
    ("Villanyszerelő", "Villanyszerelés, hibaelhárítás", "Konnektorok, kapcsolók, lámpák szerelése; hibakeresés 24 órán belül.",
     "Villanyszerelő", "Szabadka és környéke", 3000, ServiceListing.PriceUnit.HOUR, False),
    ("Villanyszerelő", "Lámpa és csillár felszerelése", "Megvett lámpa felszerelése, bekötése.",
     "Villanyszerelő", "Szabadka", 2500, ServiceListing.PriceUnit.JOB, False),
    ("Vízszerelő", "Csaptelep cseréje", "Konyhai és fürdőszobai csaptelep cseréje; a bonyolultabb munka többe kerülhet.",
     "Vízszerelő", "Palics és környéke", 4500, ServiceListing.PriceUnit.JOB, True),
    ("Festő", "Szobafestés", "Falfestés, glettelés; a bútorokat elmozgatom.",
     "Festő", "Topolya és környéke", 450, ServiceListing.PriceUnit.SQM, False),
    ("Asztalos", "Ajtó- és ablakjavítás", "Ajtók, ablakok igazítása, zárak beállítása.",
     "Asztalos", "Zenta", 1500, ServiceListing.PriceUnit.PIECE, False),
    ("Festő", "Homlokzatfestés", "Családi házak homlokzatának festése, árajánlat megtekintés után.",
     "Festő", "Topolya", None, None, False),
]

# (hirdetés címe, képfájlok a listings/demo_images/ mappából; forrás és licenc: KREDITEK.md). A MEDIA_ROOT-ba másolódnak.
DEMO_IMAGE_DIR = Path(__file__).resolve().parents[2] / "demo_images"
DEMO_IMAGES = [
    ("Csöpög a konyhai csap", ["csap.jpg", "konyha.jpg"]),
    ("Nem működik a konnektor", ["konnektor.jpg"]),
    ("Szobafestés, 2 szoba", ["festes.jpg", "repedes.jpg"]),
    ("Csillár felszerelése a nappaliba", ["csillar.jpg"]),
    ("Fürdőszoba csempézése", ["csempe.jpg"]),
    ("Zárcsere a bejárati ajtón", ["zar.jpg", "zsaner.jpg"]),
    ("Kiégett a konyhai biztosíték", ["biztositek.jpg"]),
    ("Villanyóra-szekrény cseréje", ["villanyora.jpg"]),
    ("Radiátor cseréje a hálószobában", ["radiator.jpg"]),
]

# (jelentő, hirdetés címe, a kép sorszáma a hirdetésen (None: maga a hirdetés), ok): az ügyfélszolgálat listájához
REPORTS = [
    (SECOND_CUSTOMER, "Zárcsere a bejárati ajtón", None, Report.Reason.SPAM),
    ("vizszerelo@fixmyhome.test", "Szobafestés, 2 szoba", 1, Report.Reason.INAPPROPRIATE),
]

# Egy hirdetés, amelyet az ügyfélszolgálat a futtatáskor naplózva töröl (a törlési napló ne legyen üres)
DELETED_AD = ("Olcsó tetőjavítás, hívjon most!", "Akciós tetőjavítás, csak most! Hívjon a +381 60 999 9999-es számon.",
              "Burkoló", "Szabadka")
DELETION_REASON = "Reklám, nem valódi munka (bemutató adat)."

# (hirdetés címe, csillag, vélemény): a lezárt munkák értékelései (a mester átlaga és darabszáma látszik)
RATINGS = [
    ("Villanyóra-szekrény cseréje", 5, "Gyors, precíz munka, a régi szekrényt is elvitte. Csak ajánlani tudom!"),
    ("Konnektor cseréje a konyhában", 4, "Pontos volt és tiszta munkát végzett, csak a kiszállás kicsit később lett."),
    ("Fürdőkád csaptelepének cseréje", 5, "Egy óra alatt kész volt, a csap azóta sem csöpög. Köszönöm!"),
    ("Hálószoba kifestése", 3, "Szép lett a falfesték, de a bútorok körüli takarás hiányos volt, azt utólag kellett rendbe tenni."),
]

TICKETS = [
    (CUSTOMER, "Nem kapok értesítést a jelentkezésekről",
     "Két napja adtam fel hirdetést, a mesterek jelentkeztek, de e-mailt egyiről sem kaptam.",
     Ticket.Status.NEW, None, []),
    ("villanyszerelo@fixmyhome.test", "Rossz időpont látszik a naptárban",
     "A „Kiégett a konyhai biztosíték” munkát áthelyeztem, de a hirdető szerint a régi időpontot látja.",
     Ticket.Status.IN_PROGRESS, "Kiégett a konyhai biztosíték",
     [(SUPPORT, "Köszönjük a jelzést, utánanézünk. Melyik napra helyezted át a munkát?"),
      ("villanyszerelo@fixmyhome.test", "Holnapra, 10 órára.")]),
    (CUSTOMER, "Számlát kérnék a lezárt munkáról",
     "A villanyóra-szekrény cseréjéről kérnék számlát, hogyan tudom elérni a mestert?",
     Ticket.Status.CLOSED, "Villanyóra-szekrény cseréje",
     [(SUPPORT, "A mester elérhetősége az adatlapján látszik, a számlát tőle tudod kérni. A hibajegyet lezárjuk.")]),
    # A panasz a hirdetés oldaláról érkezik (tickets/views.py complain): tárgy „Panasz: <cím>”, a munka Vitatott.
    (SECOND_CUSTOMER, "Panasz: Fürdőszobai villanyszerelés",
     "A két lámpa bekötése után a tükörvilágítás nem működik, a mester szerint nem az ő munkája a hiba. Kérem, nézzék meg.",
     Ticket.Status.IN_PROGRESS, "Fürdőszobai villanyszerelés",
     [(SUPPORT, "Köszönjük a panaszt, a munkát vitatottnak jelöltük. Kérjük, írd le, mikor kezdett el hibásodni a világítás."),
      (SECOND_CUSTOMER, "Az első bekapcsoláskor még működött, másnapra viszont egyik lámpa sem égett.")]),
]


class Command(BaseCommand):
    help = ("Bemutató adatok (csak helyi gépen!): tesztfiókok (jelszó: test1234), mesterek több szakmával, cégek, "
            "hirdetések minden állapotban képekkel, jelentkezések, munkák időponttal, szolgáltatások pontos árral, "
            "jelentések, törlési napló. Többször futtatható.")

    def account(self, email, name, role, phone="", **fields):
        user, _ = User.objects.update_or_create(email=email, defaults={"name": name, "role": role, "phone": phone, **fields})
        user.set_password(PASSWORD)
        user.save()
        return user

    def add_images(self, ad, names):
        """The demo photos, only for an ad that has none yet (a second run adds nothing). AdImage.save shrinks them."""
        if ad.images.exists():
            return
        for name in names:
            with (DEMO_IMAGE_DIR / name).open("rb") as source:
                AdImage.objects.create(ad=ad, image=File(source, name=name))

    @transaction.atomic
    def handle(self, *args, **options):
        # Every demo account gets the same, public password: never on a tunnel or a live site, which run with
        # DEBUG=0 (README "Alagút és éles futtatás"). Nothing is created or changed when this stops the command.
        if not settings.DEBUG:
            raise CommandError(
                "A seed_demo csak helyi gépen, DEBUG=1 mellett futhat: minden bemutató fiók jelszava ismert (test1234). "
                "Éles vagy alagutas (DEBUG=0) környezetben tilos futtatni."
            )
        self.categories = {name: Category.objects.get_or_create(name=name)[0] for name in CATEGORY_NAMES}
        self.seed_accounts()
        self.seed_companies()
        self.seed_ads()
        self.seed_applications_and_jobs()
        self.seed_services()
        self.seed_moderation()
        self.seed_tickets()
        self.seed_ratings()
        self.stdout.write(self.style.SUCCESS(f"Kész. Tesztfiókok jelszava: {PASSWORD}"))

    def seed_accounts(self):
        """Customers (the first one with a saved place: Mesterek a közelben loads it after login), support, masters."""
        lat, lng = CITIES["Szabadka"]
        self.customer = self.account(CUSTOMER, "Teszt Felhasználó", Role.USER, "+381 60 100 0001",
                                     location_text="Szabadka", latitude=lat, longitude=lng)
        self.second_customer = self.account(SECOND_CUSTOMER, "Második Felhasználó", Role.USER, "+381 60 100 0002")
        self.support = self.account(SUPPORT, "Ügyfélszolgálat", Role.SUPPORT)
        self.masters, self.profiles = {}, {}
        for i, (email, name, professions, city, available) in enumerate(MASTERS, start=1):
            phone = f"+381 60 200 000{i}"
            user = self.account(email, name, Role.MASTER, phone)
            lat, lng = CITIES[city]
            self.profiles[email], _ = MasterProfile.objects.update_or_create(user=user, defaults={
                "service_area": city, "contact": phone, "latitude": lat, "longitude": lng, "is_available": available,
            })
            self.profiles[email].professions.add(*(self.categories[profession] for profession in professions))
            self.masters[professions[0]] = user

    def seed_companies(self):
        for email, name, tax_number, office, contact, status, company_masters in COMPANIES:
            user = self.account(email, contact, Role.COMPANY)
            company, _ = Company.objects.update_or_create(user=user, defaults={
                "name": name, "tax_number": tax_number, "registered_office": office, "contact_person": contact,
                "status": status,
            })
            for master_email in company_masters:
                self.profiles[master_email].company = company
                self.profiles[master_email].save(update_fields=["company"])
            if status == CompanyStatus.APPROVED:
                # Valid again for a week from every run (an expired one would drop off the list).
                company.invitations.pending().update_or_create(
                    email=INVITED_EMAIL, defaults={"expires_at": timezone.now() + INVITATION_LIFETIME},
                    create_defaults={"company": company, "token_digest": company_invitation_token_digest(token_urlsafe(32)),
                                     "expires_at": timezone.now() + INVITATION_LIFETIME},
                )

    def seed_ads(self):
        self.ads = {}
        for owner, rows in ((self.customer, ADS + CLOSED_ADS), (self.second_customer, SECOND_CUSTOMER_ADS + DISPUTED_ADS)):
            for title, description, category, city, status, chosen in rows:
                lat, lng = CITIES[city]
                self.ads[title], _ = Ad.objects.get_or_create(owner=owner, title=title, defaults={
                    "description": description, "category": self.categories[category],
                    "location_text": city, "latitude": lat, "longitude": lng,
                    "status": status, "chosen_master": self.masters[chosen] if chosen else None,
                })
        for title, names in DEMO_IMAGES:
            self.add_images(self.ads[title], names)

    def seed_applications_and_jobs(self):
        for title, profession, message in APPLICATIONS:
            Application.objects.get_or_create(ad=self.ads[title], master=self.masters[profession], defaults={
                "message": message, "wants_more_images": title in WANTS_MORE_IMAGES,
            })
        # The Munkáim page reads Jobs: one per ad that has a chosen master (an ad in progress is "assigned", the
        # done one is closed; JOB_STATUS lists the exceptions). get_or_create keeps a second run from duplicating
        # or resetting a job's state.
        times = job_times(timezone.localdate())
        for title, _, _, _, status, chosen in ALL_ADS:
            if not chosen:
                continue
            now = timezone.now()
            job_status = JOB_STATUS.get(title, Job.Status.DONE if status == DONE else Job.Status.ASSIGNED)
            # A done job was confirmed by both sides (US-4, Job.confirm).
            closed = (
                {"closed_at": now, "customer_confirmed_at": now, "master_confirmed_at": now}
                if job_status == Job.Status.DONE else {}
            )
            job, _ = Job.objects.get_or_create(ad=self.ads[title], defaults={
                "master": self.masters[chosen], "status": job_status, **closed,
            })
            if title in times:
                # Only the time follows the day the seed runs (so the calendar of this week is never empty); the
                # state of the job is left as it is. A time the master moved by hand is reset: it is demo data.
                day, hour = times[title]
                scheduled_at = timezone.make_aware(datetime.combine(day, time(hour)))
                if job.scheduled_at != scheduled_at:
                    job.scheduled_at = scheduled_at
                    job.save(update_fields=["scheduled_at"])

    def seed_services(self):
        for profession, title, description, category, area, amount, unit, price_from in SERVICES:
            fields = {"description": description, "category": self.categories[category], "service_area": area}
            if amount is None:
                # The old style row (no exact price): created once, never reset, so pricing it by hand sticks.
                ServiceListing.objects.get_or_create(master=self.masters[profession], title=title, defaults={
                    **fields, "price_category": ServiceListing.PriceCategory.LOW,
                })
            else:
                # update_or_create: a service seeded earlier (with the old price category only) gets its exact price;
                # its old price_category is left as it is.
                ServiceListing.objects.update_or_create(master=self.masters[profession], title=title, defaults={
                    **fields, "price_amount": amount, "price_unit": unit, "price_from": price_from,
                })

    def seed_moderation(self):
        for reporter, title, image_index, reason in REPORTS:
            image = self.ads[title].images.all()[image_index] if image_index is not None else None
            Report.objects.get_or_create(reporter=User.objects.get(email=reporter), ad=self.ads[title], image=image,
                                         defaults={"reason": reason})
        # The log is append-only, so this runs once: only while the support account has no entry yet.
        if not DeletionLog.objects.filter(deleted_by=self.support).exists():
            title, description, category, city = DELETED_AD
            lat, lng = CITIES[city]
            spam = Ad.objects.create(owner=self.second_customer, title=title, description=description,
                                     category=self.categories[category], location_text=city, latitude=lat,
                                     longitude=lng)
            delete_with_log(self.support, spam, DELETION_REASON)

    def seed_tickets(self):
        for email, subject, description, status, ad_title, replies in TICKETS:
            ticket, created = Ticket.objects.get_or_create(
                author=User.objects.get(email=email), subject=subject, defaults={
                    "description": description, "status": status,
                    "job": Job.objects.filter(ad=self.ads[ad_title]).first() if ad_title else None,
                },
            )
            if created:
                for author, body in replies:
                    TicketMessage.objects.create(ticket=ticket, author=User.objects.get(email=author), body=body)
                steps = list(Ticket.Status)[:list(Ticket.Status).index(status) + 1]
                for old, new in zip(steps, steps[1:]):
                    TicketStatusChange.objects.create(ticket=ticket, old_status=old, new_status=new,
                                                      changed_by=self.support)

    def seed_ratings(self):
        # update_or_create: a rating seeded before (without its author) gets the author now; a second run changes nothing.
        for title, stars, comment in RATINGS:
            job = Job.objects.filter(ad=self.ads[title], status=Job.Status.DONE).first()
            if job:
                Rating.objects.update_or_create(job=job, defaults={
                    "stars": stars, "comment": comment, "author": job.ad.owner,
                })
