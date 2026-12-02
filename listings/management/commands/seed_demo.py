from datetime import datetime, time, timedelta
from io import BytesIO

from django.core.files.base import ContentFile
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw

from accounts.models import MasterProfile, Role, User
from listings.geo import CITIES
from listings.models import Ad, AdImage, Application, Category, Job, ServiceListing

PASSWORD = "test1234"
CATEGORIES = ["Villanyszerelő", "Vízszerelő", "Festő", "Asztalos", "Burkoló", "Lakatos"]

# (e-mail, név, szakma, település, elérhető)
MASTERS = [
    ("villanyszerelo@fixmyhome.test", "Kovács Péter", "Villanyszerelő", "Szabadka", True),
    ("vizszerelo@fixmyhome.test", "Nagy István", "Vízszerelő", "Palics", True),
    ("festo@fixmyhome.test", "Szabó Anna", "Festő", "Topolya", True),
    ("asztalos@fixmyhome.test", "Tóth Gábor", "Asztalos", "Zenta", False),
]

OPEN, IN_PROGRESS, DONE = Ad.Status.OPEN, Ad.Status.IN_PROGRESS, Ad.Status.DONE
CUSTOMER = "felhasznalo@fixmyhome.test"
SECOND_CUSTOMER = "felhasznalo2@fixmyhome.test"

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
]

# (hirdetés címe, mester szakmája, üzenet): a Hirdetéseim és a Munkáim ne legyen üres
APPLICATIONS = [
    ("Csöpög a konyhai csap", "Vízszerelő", "Holnap délelőtt ki tudok menni, a tömítés nálam van."),
    ("Kiégett a konyhai biztosíték", "Villanyszerelő", "Ma délután ráérek, hozom a műszert is."),
    ("Villanyóra-szekrény cseréje", "Villanyszerelő", "Vállalom, az anyagot is beszerzem."),
    ("Lámpák cseréje az irodában", "Villanyszerelő", "Ma reggel kezdek, LED panelekre cserélem."),
    ("Kábelezés a garázsban", "Villanyszerelő", "Holnap délután ráérek."),
]

# A második hirdető hirdetései (ugyanolyan szerkezet, mint az ADS): a munkák két hirdetőhöz tartozzanak.
SECOND_CUSTOMER_ADS = [
    ("Lámpák cseréje az irodában", "Hat régi fénycsőlámpa cseréje LED panelekre egy kis irodában.", "Villanyszerelő", "Szabadka", IN_PROGRESS, "Villanyszerelő"),
    ("Kábelezés a garázsban", "Új áramkör a garázsba: két konnektor és egy lámpa.", "Villanyszerelő", "Szabadka", IN_PROGRESS, "Villanyszerelő"),
]

# Alapból a hirdetés állapotából jön a munka állapota (Folyamatban hirdetés -> Elvállalva, Lezárt -> Lezárva);
# ami ettől eltér, itt van.
JOB_STATUS = {"Lámpák cseréje az irodában": Job.Status.IN_PROGRESS}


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

# (hirdetés címe, szín): kódból generált apró képek a hirdetésekhez (nem kerülnek a repóba, a MEDIA_ROOT-ba mennek)
DEMO_IMAGES = [
    ("Csöpög a konyhai csap", (31, 111, 92)),
    ("Szobafestés, 2 szoba", (217, 98, 43)),
]


class Command(BaseCommand):
    help = "Bemutató adatok (csak helyi gépen!): tesztfiókok (jelszó: test1234), mesterek, hirdetések, jelentkezések, munkák időponttal, szolgáltatások pontos árral, apró képek. Többször futtatható."

    def account(self, email, name, role, phone=""):
        user, _ = User.objects.update_or_create(email=email, defaults={"name": name, "role": role, "phone": phone})
        user.set_password(PASSWORD)
        user.save()
        return user

    def add_image(self, ad, color):
        """A tiny generated picture, only for an ad that has none yet (a second run adds nothing)."""
        if ad.images.exists():
            return
        picture = Image.new("RGB", (160, 110), color)
        ImageDraw.Draw(picture).text((10, 10), "FixMyHome demo", fill="white")
        buffer = BytesIO()
        picture.save(buffer, format="PNG", optimize=True)
        image = AdImage(ad=ad)
        image.image.save(f"demo-{ad.pk}.png", ContentFile(buffer.getvalue()), save=True)

    @transaction.atomic
    def handle(self, *args, **options):
        # Every demo account gets the same, public password: never on a tunnel or a live site, which run with
        # DEBUG=0 (README "Alagút és éles futtatás"). Nothing is created or changed when this stops the command.
        if not settings.DEBUG:
            raise CommandError(
                "A seed_demo csak helyi gépen, DEBUG=1 mellett futhat: minden bemutató fiók jelszava ismert (test1234). "
                "Éles vagy alagutas (DEBUG=0) környezetben tilos futtatni."
            )
        categories = {name: Category.objects.get_or_create(name=name)[0] for name in CATEGORIES}

        customer = self.account(CUSTOMER, "Teszt Felhasználó", Role.USER, "+381 60 100 0001")
        self.account("ugyfelszolgalat@fixmyhome.test", "Ügyfélszolgálat", Role.SUPPORT)

        masters = {}
        for i, (email, name, profession, city, available) in enumerate(MASTERS, start=1):
            phone = f"+381 60 200 000{i}"
            user = self.account(email, name, Role.MASTER, phone)
            lat, lng = CITIES[city]
            MasterProfile.objects.update_or_create(user=user, defaults={
                "profession": categories[profession], "service_area": city, "contact": phone,
                "latitude": lat, "longitude": lng, "is_available": available,
            })
            masters[profession] = user

        second_customer = self.account(SECOND_CUSTOMER, "Második Felhasználó", Role.USER, "+381 60 100 0002")

        ads = {}
        for owner, rows in ((customer, ADS), (second_customer, SECOND_CUSTOMER_ADS)):
            for title, description, category, city, status, chosen in rows:
                lat, lng = CITIES[city]
                ads[title], _ = Ad.objects.get_or_create(owner=owner, title=title, defaults={
                    "description": description, "category": categories[category],
                    "location_text": city, "latitude": lat, "longitude": lng,
                    "status": status, "chosen_master": masters[chosen] if chosen else None,
                })

        # The Munkáim page reads Jobs: one per ad that has a chosen master (an ad in progress is "assigned", the
        # done one is closed; JOB_STATUS lists the exceptions). get_or_create keeps a second run from duplicating
        # or resetting a job's state.
        times = job_times(timezone.localdate())
        for title, _, _, _, status, chosen in ADS + SECOND_CUSTOMER_ADS:
            if not chosen:
                continue
            now = timezone.now()
            job_status = JOB_STATUS.get(title, Job.Status.DONE if status == DONE else Job.Status.ASSIGNED)
            closed = {"closed_at": now, "customer_confirmed_at": now} if job_status == Job.Status.DONE else {}
            job, _ = Job.objects.get_or_create(ad=ads[title], defaults={
                "master": masters[chosen], "status": job_status, **closed,
            })
            if title in times:
                # Only the time follows the day the seed runs (so the calendar of this week is never empty); the
                # state of the job is left as it is. A time the master moved by hand is reset: it is demo data.
                day, hour = times[title]
                scheduled_at = timezone.make_aware(datetime.combine(day, time(hour)))
                if job.scheduled_at != scheduled_at:
                    job.scheduled_at = scheduled_at
                    job.save(update_fields=["scheduled_at"])

        for title, profession, message in APPLICATIONS:
            Application.objects.get_or_create(ad=ads[title], master=masters[profession], defaults={"message": message})

        for profession, title, description, category, area, amount, unit, price_from in SERVICES:
            fields = {"description": description, "category": categories[category], "service_area": area}
            if amount is None:
                # The old style row (no exact price): created once, never reset, so pricing it by hand sticks.
                ServiceListing.objects.get_or_create(master=masters[profession], title=title, defaults={
                    **fields, "price_category": ServiceListing.PriceCategory.LOW,
                })
            else:
                # update_or_create: a service seeded earlier (with the old price category only) gets its exact price;
                # its old price_category is left as it is.
                ServiceListing.objects.update_or_create(master=masters[profession], title=title, defaults={
                    **fields, "price_amount": amount, "price_unit": unit, "price_from": price_from,
                })

        for title, color in DEMO_IMAGES:
            self.add_image(ads[title], color)

        self.stdout.write(self.style.SUCCESS(f"Kész. Tesztfiókok jelszava: {PASSWORD}"))
