# FixMyHome

Progresszív webalkalmazás, amely összeköti a műszaki problémára megoldást keresőket a közelben elérhető mesterekkel. Iskolai csapatprojekt (VTŠ), Python 3.12 + Django 5.

## Indítás 5 lépésben

```bash
git clone https://github.com/Umbra-tech04/FixMyHome.git && cd FixMyHome   # 1. klónozás
python3.12 -m venv .venv && source .venv/bin/activate                     # 2. venv (Windows: .venv\Scripts\activate)
pip install -r requirements.txt                                           # 3. függőségek
cp .env.example .env && python manage.py migrate && python manage.py seed_demo   # 4. beállítás + adatbázis + bemutató adatok
python manage.py runserver                                                # 5. indítás: http://127.0.0.1:8000
```

A projekt Python 3.12-vel készül. Ubuntu/Debian alatt a venvhez kell a `python3.12-venv` csomag (`sudo apt install python3.12-venv`).

> ⚠️ A `seed_demo` minden fiókjának jelszava `test1234`. Csak helyi gépen futtasd; **éles vagy alagúton elérhető környezetben tilos**.

Admin felülethez: `python manage.py createsuperuser` (e-mail + név + jelszó), majd `/admin/`.
Tesztek: `python manage.py test`.

## Cégregisztrációk elbírálása

Az ügyfélszolgálati fiókkal belépve a **Cégregisztrációk** menüpontban jelennek meg a függőben lévő cégek. Az elutasításhoz indoklást kell megadni, amelyet a rendszer elment és az értesítő e-mailben is elküld. Ha az e-mail küldése sikertelen, a döntés érvényben marad, és az ügyfélszolgálat figyelmeztetést kap.

A cég jóváhagyási állapotát a `Company.status` tárolja. A jóváhagyott cégek lekérdezése a következő funkciókhoz:

```python
from accounts.models import Company, CompanyStatus

Company.objects.filter(user_id=user_id, status=CompanyStatus.APPROVED).exists()
```

A bejelentkezéshez ezen felül a meglévő feltételek is érvényesek, köztük az aktív felhasználói fiók és a megerősített e-mail-cím.

## Adatbázis

Helyben SQLite (nulla beállítás). Élesben PostgreSQL: állítsd be a `DATABASE_URL` környezeti változót (lásd `.env.example`; az adatbázis neve mindenhol `fixmyhome`).

Helyi PostgreSQL (opcionális): `docker compose up -d db`, majd a `.env`-be: `DATABASE_URL=postgres://fixmyhome:fixmyhome@localhost:5432/fixmyhome`.

### Adatbázis-szabályok

A fontos szabályokat az adatbázis is kikényszeríti (`accounts/0006_db_constraints`, `listings/0004_db_constraints`, a munkáké a `listings/0007_job`), nem csak a Python kód. Így a `queryset.update()`, a `bulk_create()`, a shell, a nyers SQL vagy egy import sem vihet be rossz adatot (`IntegrityError` jön). Az admin és a modellűrlapok ugyanezt magyar hibaüzenettel mutatják (`violation_error_message`).

- **E-mail:** kis- és nagybetűtől függetlenül egyedi (`UniqueConstraint(Lower("email"))`, a `unique=True` mellett), és nem lehet üres.
- **Értékkészlet:** `User.role`, `Ad.status`, `Job.status`, `ServiceListing.price_unit` (és a régi `price_category`, NULL is lehet) csak a kódban felsorolt értékek egyike lehet. Új érték felvételekor a `makemigrations` új migrációt készít a szabályhoz; a `makemigrations --check` jelzi, ha ez elmaradt.
- **Koordináták** (`Ad`, `MasterProfile`): szélesség -90..90, hosszúság -180..180, és vagy mindkettő meg van adva, vagy egyik sem.
- **Hirdetés:** a gazdája nem lehet a kiválasztott mester.
- **Munka:** a lezárási idő (`Job.closed_at`) csak lezárt munkánál lehet kitöltve. Fordítva nem kötelező: egy lezárt munkának lehet üres a lezárási ideje (a migrált munkáké üres). Egy hirdetéshez legfeljebb egy munka tartozik (`OneToOneField`).
- **Időpont** (`Job.scheduled_at`): nincs rá adatbázis-szabály. A „nem lehet múltbeli” az időtől függ (ami ma jó, holnap múltbeli), ezért CHECK-ként nem fogalmazható meg, az űrlap (`JobScheduleForm`) ellenőrzi. Lezárt munkánál az időpont megmarad (a naptár múltja), csak módosítani nem lehet. A mező nem változott, ezért nincs hozzá migráció.
- **Szolgáltatás ára** (`ServiceListing`): az összeg (`price_amount`) 1 és 10 000 000 din közötti egész szám, az egység (`price_unit`) óra / alkalom / m² / darab, és az összeget és az egységet együtt kell megadni (vagy egyiket sem). Mindegyik szabály átengedi a NULL-t, mert a régi szolgáltatásoknak nincs pontos áruk.
- **Üres szöveg:** az `Ad` és a `ServiceListing` címe, valamint a `Category` neve nem lehet üres (`""`). A csak szóközből álló szöveget az adatbázis nem tiltja; az űrlapok levágják a szóközöket.
- **Index:** `Ad(category, status)` a mester kezdőoldalának lekérdezéséhez (`listings.geo.nearby_open_ads`: nyitott hirdetések a szakmájában). Más index nem került be: a többi lekérdezést a meglévő indexek kiszolgálják (idegen kulcsok, egyedi megszorítások).
- **Szándékosan nincs szabály** az `Ad.status` és az `Ad.chosen_master` kapcsolatára (pl. „folyamatban lévőnek kell mester”), az `Ad.chosen_master` és a `Job.master` egyezésére sem, és az `Ad.on_delete` sem változott: a mester fiókjának törlése (`SET_NULL`) a folyamatban lévő munkáin nullázza a `chosen_master`-t. A szerepkör- és törlési szabályok csapatdöntések (5. PR).
- **Nyitott döntés: a `Job` törlési szabálya.** A `Job.ad` és a `Job.master` egyelőre `CASCADE` (mint az `Application.master`), tehát a mester fiókjának vagy a hirdetésnek a törlése a munkát is törli. Ez **ideiglenes**: a csapat dönti el (lehet `PROTECT` vagy `SET_NULL`), a változtatás egy külön migráció.

**Migráláskor:** a migráció előbb ellenőrzi a meglévő adatokat. Ha valamelyik sor sérti az új szabályokat (pl. két fiók e-mail-címe csak kis/nagybetűben különbözik), érthető hibaüzenettel megáll, felsorolja a sorokat, és **semmit nem változtat** (nem töröl, nem egyesít). Ilyenkor kézzel (pl. az adminban) kell javítani, majd újra futtatni a `python manage.py migrate`-et. A migráció visszafordítható (`migrate accounts 0005`, `migrate listings 0003`). A `seed_demo` adatai megfelelnek a szabályoknak.

**A munkák migrálása (`listings/0007_job`, `0008_backfill_jobs`):** a `0007` csak egy új, üres táblát hoz létre, ezért nincs mit előre ellenőrizni (nem is kerül bele adat-előellenőrzés). A `0008` adat-migráció a már kiválasztott mesterek munkáihoz Jobot készít: a Folyamatban lévő hirdetéshez **Elvállalva**, a Lezárthoz **Lezárva** állapotút, üres `closed_at`-tal (a lezárás idejét korábban senki nem tárolta). Nyitott és visszavont hirdetéshez, valamint olyan Folyamatban/Lezárt hirdetéshez, amelynek már nincs `chosen_master`-e (a mester fiókját törölték), **nem** készül Job. Csak olvas és sort ad hozzá, a hirdetésekhez nem nyúl, és újrafuttatható (amelyiknek van Jobja, azt kihagyja). Visszafordítható: `migrate listings 0006` eldobja a Job táblát (a munkák elvesznek, a hirdetések, a jelentések és a törlési napló megmaradnak, és újra előremigrálva a `0008` újra létrehozza a munkákat a hirdetésekből, de az azóta történt állapotváltások nélkül). A `0008` külön visszavonása (`migrate listings 0007`) szándékosan nem töröl semmit.

**A pontos ár migrálása (`listings/0010_service_exact_price`):** három új, NULL-ozható oszlop kerül a szolgáltatásokhoz (`price_amount`, `price_unit`, `price_from`), és a régi `price_category` NULL-ozhatóvá válik. Semmi nem vész el: a régi sorok megtartják a `price_category`-jukat, az új oszlopaik üresek, ezért a felület „Ár egyeztetés alapján” feliratot mutat, és az űrlap a következő szerkesztéskor kötelezően kéri a pontos árat. A régi `price_category` oszlop nem jelenik meg és nem szerkeszthető; **a törlése külön, későbbi csapatdöntés.** A migráció a szabályok felvétele előtt ellenőrzi a meglévő adatokat (érthető hibaüzenettel megáll, és semmit nem változtat).

**Visszafordítás (`migrate listings 0009`):** az új oszlopok eldobásakor **a pontos árak elvesznek**, és a `price_category` újra kötelező lesz. A `0009` után létrehozott szolgáltatásoknak nincs `price_category`-juk, ezért a visszafordítás az üreseket `medium` (Közepes) értékre állítja, **csak azért, hogy a régi séma érvényes legyen**; ez nem a szolgáltatás valódi árszintje. A régi sorok a saját kategóriájukat tartják meg. Újra előre migrálva a szolgáltatások „Ár egyeztetés alapján” állapotban lesznek.

**Ismert korlátok:**

- SQLite-on a `lower()` csak az ASCII betűket alakítja kisbetűssé, ezért ott az ékezetes nagybetűket (pl. egy `Á`-t a domainben) az adatbázis-szabály nem veszi észre. A `User.save()` és a PostgreSQL igen.
- A bejelentkezés és a regisztráció `email__iexact`-tel keres, ami PostgreSQL-en `UPPER(email)`. Ezt a kisbetűs index nem gyorsítja. A javítás (kisbetűs, pontos egyezéssel keresni) külön feladat.
- Az admin a kis/nagybetűs duplikált e-mailre két hibát mutat: egy általánosat (az új szabályé) és egy mezőhibát (a `unique=True`-é).
- Ha valaki a hirdetés vagy a mesterprofil rejtett koordinátamezőjét kézzel tartományon kívüli értékre írja, az űrlap két hibát mutat (a település mezőn és általános hibaként). A rendes böngészős használatban ez nem fordul elő.

### PostgreSQL-próba (ellenőrizve: PostgreSQL 16)

A szabályok és a migrációk csak hordozható eszközöket használnak (`Lower`, `Q`, `F`, sima `Index`). **PostgreSQL 16-on ellenőrizve (2026. 12. 22., #128 utáni `main`):** a `migrate` és a `seed_demo` hiba nélkül lefut, az 1010 tesztből 1009 sikeres, 1 kimarad (az SQLite-specifikus indexteszt). Megismétlése Dockerrel:

```bash
docker run --rm -d --name fixmyhome-pg -e POSTGRES_DB=fixmyhome -e POSTGRES_USER=fixmyhome \
  -e POSTGRES_PASSWORD=fixmyhome -p 5432:5432 postgres:16
export DATABASE_URL=postgres://fixmyhome:fixmyhome@localhost:5432/fixmyhome   # PowerShell: $env:DATABASE_URL="postgres://..."
python manage.py migrate && python manage.py seed_demo && python manage.py test --shuffle
docker stop fixmyhome-pg   # a --rm miatt a konténer és az adatai törlődnek
```

Ha már fut egy PostgreSQL, elég a `DATABASE_URL`-t beállítani. A tesztekhez a felhasználónak adatbázist kell tudnia létrehozni (`test_fixmyhome`). Az SQLite-specifikus indexteszt PostgreSQL-en kimarad (skip).

## Bemutató adatok

`python manage.py seed_demo` (többször is futtatható, nem duplikál). Minden fiók jelszava: `test1234`, ezért **éles vagy alagutas környezetben tilos futtatni**: csak helyi gépen, a saját adatbázisodon. A parancs ezt ki is kényszeríti: `DEBUG=0` mellett (alagút, éles) hibaüzenettel leáll, és semmit nem hoz létre vagy módosít.

**Fiókok**

| Fiók | Szerep | Mit tartalmaz |
|---|---|---|
| `felhasznalo@fixmyhome.test` | felhasználó (mentett helye: Szabadka) | 12 hirdetés minden állapotban (nyitott, folyamatban, lezárt, visszavont), fényképekkel; a „Csöpög a konyhai csap” hirdetésre függő jelentkezés vár, a „Fürdőszoba csempézése” jelentkezője több képet kér; 3 lezárt munka értékeléssel (a mesterek átlagához) |
| `felhasznalo2@fixmyhome.test` | felhasználó (Szabadka) | 3 folyamatban lévő hirdetés (a „Lámpák cseréje az irodában”, a „Kábelezés a garázsban” és a „Fürdőszobai villanyszerelés”, utóbbi vitatott munka panasszal), így a munkák két hirdetőhöz tartoznak |
| `villanyszerelo@fixmyhome.test` | mester (Szabadka) | 6 munka a Munkáim oldalon és a naptárban (2 lezárt, 1 vitatott), 2 szolgáltatás pontos árral, 2 értékelés (5 és 4 csillag, átlag 4,5) |
| `vizszerelo@fixmyhome.test` | mester (Palics; vízszerelő és burkoló) | 1 szolgáltatás kiinduló („-tól”) árral, 1 lezárt munka értékeléssel (5 csillag) |
| `festo@fixmyhome.test` | mester (Topolya), a `ceg@` cég mestere | 1 szolgáltatás m²-árral, 1 régi típusú szolgáltatás ár nélkül, 1 lezárt munka értékeléssel (3 csillag) |
| `asztalos@fixmyhome.test` | mester (Zenta, nem elérhető; asztalos és lakatos) | 1 szolgáltatás darabárral (a közeli mesterek között nem jelenik meg) |
| `ceg@fixmyhome.test` | cég (Bácskai Felújító Kft., jóváhagyva) | 1 mester (`festo@`), 1 függő meghívó (`meghivott.mester@example.com`) |
| `ceg2@fixmyhome.test` | cég (Tisza Szerviz Kft., jóváhagyásra vár) | nem tud belépni; az ügyfélszolgálat Cégregisztrációk listájában vár |
| `ugyfelszolgalat@fixmyhome.test` | ügyfélszolgálat | 2 jelentés (egy hirdetés és egy kép), 1 bejegyzés a törlési naplóban, a függő cég, 4 hibajegy (köztük a vitatott munka panasza) |

**Mit hol látni** (a `villanyszerelo@` mesterrel belépve, ha nincs másképp megadva)

- **Munkák** (Munkáim): *Elvállalva* a „Kiégett a konyhai biztosíték” és a „Kábelezés a garázsban”, *Folyamatban* a „Lámpák cseréje az irodában”, *Lezárva* a „Villanyóra-szekrény cseréje” és a „Konnektor cseréje a konyhában”, *Vitatott* a „Fürdőszobai villanyszerelés” (a „Mind” fülön; a panasz hibajegye az ügyfélszolgálatnál van).
- **Értékelések:** Kovács Péter adatlapján 2 értékelés (5 és 4 csillag), átlag „★ 4,5”; a többi lezárt munka értékelése a Vízszerelő, a Festő és a Villanyszerelő mester adatlapján látszik.
- **Időpontok:** mind a futtatás napjához képest számolódik, ezért a Naptár az aktuális héten **mindig** mutat munkát: a „Lámpák…” ma 09:00-kor, a „Villanyóra…” a hét hétfőjén 08:00-kor, a „Kiégett…” holnap 10:00-kor, a „Kábelezés…” holnap 14:00-kor van (vasárnap a két holnapi munka már a következő hétre esik, a másik kettő még az aktuális hétre). A 3. sprint lezárt és vitatott munkái is a hét hétfőjén vannak (09:00, 10:00, 13:00, 15:00); ezek nem foglalnak. **Újrafuttatáskor a bemutató-munkák időpontja újra a futtatás napjához igazodik, azaz átíródik** (akkor is, ha kézzel áthelyezted őket); az állapotukat a futtatás nem bántja.
- **Áthelyezési figyelmeztetés:** Munkáim → a „Kábelezés a garázsban” → Áthelyezés → válaszd a holnapi napot és a 10:00-t → a „Kiégett a konyhai biztosíték” ütközésére figyelmeztet, a „Mentés mégis” gombbal menthető. A hirdető (`felhasznalo2@`) ilyenkor e-mailt kap az új időpontról (fejlesztői környezetben a konzolon).
- **Szolgáltatások pontos árral** (Szolgáltatásaim a mesterekkel; a közeli mesterek kártyáján és a térkép felugró ablakán a felhasználóval, Szabadka körül, 50 km-en belül): `3 000 din/óra`, `2 500 din/alkalom` (villanyszerelő), `4 500 din/alkalom-tól` (vízszerelő, ez a „-tól” ár), `450 din/m²` (festő), `1 500 din/darab` (asztalos). A festő „Homlokzatfestés” szolgáltatása régi típusú sor (csak árkategóriával): „Ár egyeztetés alapján” feliratot kap, és szerkesztéskor kötelezően kéri a pontos árat. Ennek az árát a futtatás nem írja vissza, ha egyszer megadtad.
- **Képek:** a hirdetések fényképei a `listings/demo_images/` mappából jönnek (szabad licencű Wikimedia Commons-képek, a szerzők és a licencek: `KREDITEK.md`); a parancs a `media/` mappába másolja őket (ezt a git nem követi), a feltöltéssel azonos kicsinyítéssel. Három hirdetésen két kép van (lapozható galéria). Egy hirdetéshez csak akkor kerül kép, ha még nincs.
- **Moderálás** (`ugyfelszolgalat@`): a Jelentések listán a „Zárcsere a bejárati ajtón” hirdetés és a „Szobafestés, 2 szoba” 2. képe; a Törlési naplóban egy reklámhirdetés, amelyet a parancs első futtatáskor naplózva töröl (a napló csak bővíthető, ezért ez csak egyszer történik meg).

**Ami kimaradt** (az appban megvan, de a `seed_demo` nem tölti be, ezért a bemutató előtt kézzel kell felvinni): mester profilkép, referenciakép, helyszíni megtekintés és munkafotó.

## Alagút és éles futtatás

Ha más is eléri az oldalt (Cloudflare-alagút vagy hosting), a `.env`-ben:

```env
DEBUG=0
SECRET_KEY=<véletlen, legalább 50 karakter>   # python -c "import secrets; print(secrets.token_urlsafe(50))"
ALLOWED_HOSTS=<a-te-alagutad>.trycloudflare.com
CSRF_TRUSTED_ORIGINS=https://<a-te-alagutad>.trycloudflare.com
TRUST_PROXY_SSL_HEADER=1
```

- `DEBUG=0` mellett a gyenge kulcs (rövid, `django-insecure`-os vagy a `.env.example`-ben lévő) miatt az oldal **el sem indul**.
- **Proxy/alagút mögött `TRUST_PROXY_SSL_HEADER=1` nélkül végtelen átirányítás lesz:** a Django a proxytól sima HTTP-t lát, és a `SECURE_SSL_REDIRECT` (alapból be) újra és újra HTTPS-re küld. Proxy nélkül viszont **ne** kapcsold be, mert akkor a kliens hamisíthatja az `X-Forwarded-Proto` fejlécet.
- A Cloudflare dokumentációja szerint a proxyzott kéréseknél az `X-Forwarded-Proto` a látogató protokollját tartalmazza ([HTTP headers](https://developers.cloudflare.com/fundamentals/reference/http-headers/)). **Ellenőrizetlen:** a cloudflared/quick tunnel dokumentációja ezt külön nem írja le. Ha a `TRUST_PROXY_SSL_HEADER=1` mellett is végtelen átirányítást kapsz, a fejléc nem érkezik meg; ilyenkor állítsd `SECURE_SSL_REDIRECT=0`-ra (az alagút amúgy is HTTPS).
- `CSRF_TRUSTED_ORIGINS`-be a pontos `https://…` címet írd, ne `*.trycloudflare.com`-ot. A quick tunnel címe minden indításkor új, ezért ilyenkor ezt és az `ALLOWED_HOSTS`-t is frissíteni kell.
- A runserver alapból csak a `127.0.0.1`-en figyel; így kívülről csak az alagúton át érhető el, ezért bízhatunk a proxy fejlécében. Ne indítsd `0.0.0.0`-n.
- HSTS: `SECURE_HSTS_SECONDS` (alapból 3600). Növelni csak akkor, ha az oldal biztosan végig HTTPS marad.

Ellenőrzés indítás előtt: `python manage.py check --deploy`. Csak a `security.W005` és a `security.W021` maradhat (HSTS `includeSubDomains` és `preload`): ezeket szándékosan nem kapcsoljuk be, mert nem a mi kezünkben van a teljes domain.

## Regisztráció: adatellenőrzés

A szabályok az `accounts/validators.py`-ban vannak; a regisztrációs űrlap és az admin (a `User` modell mezői) is ezeket használja.

- **E-mail:** levágott szóközök, kisbetű, max. 254 karakter; a domainben kell pont (a `valaki@localhost` és az IP-címes domain nem megy át). Eldobható címek tiltva a [`disposable-email-domains`](https://github.com/disposable-email-domains/disposable-email-domains) csomag listája és az `EXTRA_DISPOSABLE_DOMAINS` saját lista alapján (aldomainekkel együtt). Új domaint az utóbbiba lehet felvenni.
- **Telefon:** a `phonenumbers` csomag ellenőrzi; alapértelmezett régió Szerbia (`RS`), nemzetközi előhívóval bármely ország. Csak érvényes szám megy át, és E.164 alakban (`+381641234567`) mentjük. A régi adatokat nem írjuk át: az adminban egy régi formátumú számot mentéskor javítani kell, ilyenkor E.164-re alakul.
- **Név:** 2–150 karakter, betűk (ékezetekkel is), szóköz, kötőjel, aposztróf és pont; a többszörös szóközöket összevonjuk.
- **Jelszó:** nem lehet túl hasonló az e-mail-címhez, a névhez vagy a telefonszámhoz.

## Jelszótippelés elleni védelem

A `/belepes/` és az `/admin/` belépést a [django-axes](https://django-axes.readthedocs.io/) védi:

- 5 hibás próba után az adott e-mail-cím 15 percre tiltva van, még helyes jelszóval is. Sikeres belépés nullázza a számlálót.
- A tiltás **e-mail-cím szerint** történik, kis- és nagybetűtől függetlenül (`Anna@x.hu` = `anna@x.hu`). Nem IP szerint, mert alagút mögött minden kérés a `127.0.0.1`-ről jön. Ezért kapcsoltuk ki az `axes.W006` figyelmeztetést.
- Az IP-t (csak naplózáshoz) a `REMOTE_ADDR`-ből veszi; a hamisítható `X-Forwarded-For` fejlécet nem használja.
- Ismeretlen e-mail-címre ugyanúgy számol és ugyanazt a tiltási oldalt mutatja (HTTP 429), így nem derül ki, létezik-e a fiók.
- Hátrány: ha valaki ismeri egy felhasználó e-mail-címét, 5 rossz jelszóval 15 percre kizárhatja.
- Sikeres belépést nem naplózunk; az adminban (Axes → Access attempts) csak a sikertelen próbák látszanak, és ott törölhetők is.

Beállítások (`.env`): `AXES_FAILURE_LIMIT` (alapból 5), `AXES_COOLOFF_MINUTES` (alapból 15). Mindkettő legalább 1 értékű egész szám; hibás értéknél az oldal nem indul el.

Kézi feloldás:

```bash
python manage.py axes_reset_username anna@example.com   # egy fiók feloldása (kisbetűvel)
python manage.py axes_reset                             # minden tiltás és próbálkozás törlése
```

## E-mail-megerősítés

Regisztráció után **nincs automatikus belépés**: a felhasználó az „Elküldtük a levelet” oldalra kerül, és levelet kap egy 24 óráig érvényes megerősítő linkkel. Amíg nem kattint rá, helyes jelszóval sem léphet be (sem a `/belepes/`, sem az `/admin/` oldalon); a hibaüzenetben van link az újraküldéshez (`/email-megerosites/ujrakuldes/`).

- **Fejlesztésben** (`EMAIL_BACKEND=console`, ez az alapérték) a levél nem megy ki, hanem a `runserver` terminálja írja ki; a linket onnan lehet kimásolni. **Élesben** `EMAIL_BACKEND=smtp` kell az SMTP-beállításokkal (lásd `.env.example`); a jelszó (`EMAIL_HOST_PASSWORD`) csak a `.env`-be kerülhet. A console backend élesben a szerver naplójába írná a megerősítő linkeket.
  - Windows: ha a kimenet nem UTF-8 (pl. átirányítod fájlba, vagy IDE-ből futtatod), az ékezetes levelet a terminál nem tudja kiírni; ilyenkor a levél elmarad, és a naplóban `UnicodeEncodeError` jelenik meg. Megoldás: `set PYTHONUTF8=1` (PowerShell: `$env:PYTHONUTF8=1`) a `runserver` előtt.
  - A teszteket (`python manage.py test`) viszont **`PYTHONUTF8` nélkül** futtasd: a `config/tests.py` beállítás-tesztjei tiszta környezetű gyerekfolyamatot indítanak, amely a rendszer kódolásával (cp1252) ír, a `PYTHONUTF8=1`-es szülő pedig UTF-8-ként olvasná, ezért `UnicodeDecodeError`-ral elbuknak.
- A levelek szövege: `templates/accounts/email/` és `templates/listings/email/` (sima szöveg, fordítható), **a címzett nyelvén**. A `User.language` mező tárolja, milyen nyelven használta utoljára az oldalt: regisztrációkor az akkori nyelv kerül bele, utána az `accounts.middleware.remember_language` minden bejelentkezett kérésnél frissíti, ha más (nyelvváltás a HU / SR gombbal, belépés más nyelvű böngészőből). A más által indított levelek ezen a nyelven mennek ki: az áthelyezett munkáról a hirdetőnek, a cég jóváhagyásáról/elutasításáról a cégnek, a mestermeghívó a meghívott mesternek (ha még nincs fiókja, a meghívó cég nyelvén). A megerősítő, a jelszó-visszaállító és a „már van fiókod” levelet a címzett maga indítja, ezért ezek az aktuális oldal nyelvén mennek. Az oldal nevét (tárgy, aláírás) a `SITE_NAME` beállítás adja (alapból `FixMyHome`, a `.env`-ben felülírható). A feladó a `DEFAULT_FROM_EMAIL`, alapból `<SITE_NAME> <noreply@localhost>` (pl. `FixMyHome <noreply@localhost>`); élesben a `.env`-ben a valódi címre kell állítani.
- **Meglévő fiókok:** az `email_verified` mező alapértéke `True`, ezért a régi fiókok, a `seed_demo`, a `createsuperuser` és az adminban létrehozott fiókok megerősítettek. Csak a regisztrációs űrlap ad `False`-t.
- **Mesterek:** a regisztrált mester profilja `is_available=False`-szal jön létre, így nem látszik a keresésben (`listings/geo.py`), amíg meg nem erősíti a címét; a megerősítés `True`-ra állítja.
- **Admin:** a felhasználók listájában szűrhető az „e-mail megerősítve” mező, és a „Kijelöltek e-mail-címének megerősítése” művelettel kézzel is megerősíthető (ez a mester profilját is láthatóvá teszi). A szerkesztőoldalon a pipa átállítása ezt **nem** teszi; ott a profil „most elérhető” mezőjét külön kell állítani.

### Biztonság

- **A token:** a `django.core.signing` írja alá a `SECRET_KEY`-jel, saját salttal (`accounts.email-verification`), adatbázis-tábla nélkül. A tartalma a felhasználó azonosítója és az e-mail-cím kulcsolt hash-e (HMAC-SHA256 a `SECRET_KEY`-jel és saját salttal, a kisbetűs, szóközök nélküli címből), ezért címváltozásnál érvénytelen lesz. A hamisított, lejárt vagy más felhasználóhoz tartozó tokenre hibaoldal jön. Az újrafelhasználás ártalmatlan: a már megerősített fiókon nem változtat semmit. A `SECRET_KEY` cseréje minden kiküldött linket érvénytelenít.
- **A link nem léptet be**, csak megerősít, majd a belépési oldalra irányít (így a token a címsorból is eltűnik). Ha egy levélszűrő előre megnyitja a linket, az is megerősíti a címet. Ez csak annyit bizonyít, hogy a levél megérkezett a postafiókba, ezért elfogadjuk.
- **Host-fejléc:** a link abszolút címét a `request.build_absolute_uri` adja a kérés `Host` fejlécéből. Az `ALLOWED_HOSTS` véd: idegen hostra 400 jön, és nem megy ki levél. Ezért kell az `ALLOWED_HOSTS`-ba a **pontos** cím: egy `*` vagy `.trycloudflare.com` mellett egy támadó a saját domainjére mutató linket küldethetne valaki más postafiókjába.
- **Naplók:** a token benne van az URL-ben, ezért a webszerver hozzáférési naplójában (a `runserver` terminálban is) látszik. Csak 24 óráig érvényes, és csak megerősíteni lehet vele, belépni nem. A `signing` aláír, de nem titkosít: a token első része base64-es JSON, ezért került bele a cím helyett csak a kulcsolt hash-e. A naplóból így a felhasználó azonosítója olvasható ki, a cím nem, és a `SECRET_KEY` ismerete nélkül egy gyanított címet sem lehet a tokennel összevetni. Saját kódunk sem a tokent, sem a címzettet nem naplózza (levélküldési hibánál csak a hiba típusát és a felhasználó azonosítóját).
- **Belépés és axes:** a megerősítetlen fiók elutasítása a jelszó ellenőrzése *után* történik (`confirm_login_allowed`), ezért az axes nem számolja sikertelen próbának. Rossz jelszónál a szokásos hibaüzenet jön, így az, hogy „van fiók, csak nincs megerősítve”, csak a jelszó ismerőjének derül ki.

### Nem derül ki, van-e fiók egy címhez (K3)

- **Regisztráció:** ha a címhez már van fiók, **ugyanaz** az átirányítás és oldal jön, mint új címnél, hibaüzenet nélkül (a válasz bájtra azonos, erre teszt van). A cím tulajdonosa „Valaki ezzel a címmel próbált regisztrálni” levelet kap (címenként legfeljebb óránként egyet). Ha a meglévő fiók még nincs megerősítve, helyette új megerősítő levelet kap, mert neki a „lépj be” nem segítene. Inaktív fióknak nem megy levél. A párhuzamos regisztráció (`IntegrityError`) is erre az ágra fut.
- **Újraküldés:** a válasz mindig „Ha van ilyen fiók, elküldtük a levelet.”, akkor is, ha nincs ilyen fiók, már meg van erősítve, vagy a korlát miatt nem ment levél.
- **Maradó különbség az időzítésben.** A meglévő-cím ágon is lefut a jelszó hashelése (ez a lassú lépés), így a két ág ideje közel van egymáshoz. Ami marad:
  - az új fióknál van adatbázis-írás (INSERT, mesternél kettő), a meglévőnél nincs;
  - ahol levél megy ki, ott az SMTP-kapcsolat ideje is hozzáadódik; ahol nem (a korlát miatt, inaktív fióknál, vagy újraküldésnél nem létező címre), ott a válasz észrevehetően gyorsabb;
  - teljesen csak az tüntetné el, ha a levelek háttérben (sorból, pl. Celery) mennének ki. Ez nincs megcsinálva.

### Levélkorlátok

| Levél | Korlát (címenként) |
|---|---|
| megerősítő levél (regisztráció és újraküldés együtt) | 1 / perc és 5 / óra |
| „már van fiókod” | 1 / óra |
| jelszó-visszaállító levél (külön számláló) | 1 / perc és 5 / óra |

A számlálók a Django cache-ében vannak (a kulcsban a cím SHA-256 hash-e szerepel, nem maga a cím), és az óra az első levéltől számított fix ablak. Az alapértelmezett `LocMemCache` **folyamatonként külön** számol, és újraindításkor nullázódik: N worker folyamatnál a valódi korlát akár N-szeres. Ezek a korlátok a postafiókok elárasztása ellen védenek, nem biztonsági határok. Pontos korláthoz közös cache kell (`CACHES`: Redis, Memcached vagy `DatabaseCache`). IP szerinti korlát nincs, ezért sok különböző címre egyenként a fenti korlátig lehet levelet küldetni.

### Ismert, elfogadott kockázat: előzetes regisztráció (pre-hijacking)

Ha valaki **más e-mail-címével** regisztrál, a cím tulajdonosa megerősítő levelet kap. Ha a tulajdonos rákattint a linkre, pedig nem ő kérte, a fiók megerősítetté válik, és **a támadó jelszavával** lehet belépni. Ez a kockázat ismert, és elfogadjuk:

- a levél kifejezetten kéri: „Ha nem te regisztráltál, ne kattints a linkre”;
- ezt az elfelejtett jelszó funkció kezeli (lásd lent): a cím tulajdonosa új jelszót állít be, és a támadó jelszava ezzel érvényét veszti. A bejelentkezett felhasználó saját jelszócsere-oldala még nincs kész; addig az admin is tud segíteni (jelszócsere vagy a fiók törlése az adminban);
- a fiókban a tulajdonosnak még nincs saját adata: a nevet és a telefonszámot a támadó adta meg.

## Elfelejtett jelszó

A belépés oldalon (és a tiltás oldalán) az „Elfelejtetted a jelszavad?” link a `/jelszo-visszaallitas/` oldalra visz. Ott az e-mail-cím megadása után **mindig** ugyanaz az „Ha van ilyen fiókod, elküldtük a levelet.” oldal jön (K3), akkor is, ha nincs ilyen fiók, vagy a korlát miatt nem ment levél.

- **Ki kap levelet:** aktív fiók, megerősítetlen is. Inaktív fiók és **superuser nem**: a superuser jelszavát a `python manage.py changepassword <e-mail>` parancs cseréli, így egy feltört postafiókkal nem lehet teljes admin jogot szerezni. A sima staff fiókok (pl. ügyfélszolgálat) a normál visszaállítást használják. Az `/admin/` belépés oldalán ezért nincs „elfelejtett jelszó” link.
- **A link:** a Django `PasswordResetTokenGenerator`-a készíti (`PASSWORD_RESET_TIMEOUT`: 1 óra). A token a felhasználó jelszó-hash-éhez, utolsó belépéséhez és e-mail-címéhez kötött, ezért egyszer használható: a jelszócsere (és egy közbeni belépés is) érvényteleníti. Megnyitáskor a token a munkamenetbe kerül, és az oldal a token nélküli `/jelszo-visszaallitas/<azonosító>/uj-jelszo/` címre irányít (a Django `PasswordResetConfirmView` mintája), így a token nem marad a címsorban és a `Referer` fejlécben.
- **Az új jelszó:** ugyanazok a szabályok, mint a regisztrációnál (nem hasonlíthat a fiók e-mail-címéhez, nevéhez, telefonszámához; legalább 8 karakter, nem gyakori, nem csak szám), és a két mezőnek egyeznie kell.
- **Sikeres csere után:** a fiók **minden meglévő munkamenete kilép** (a Django a munkamenetben a jelszó hash-éből képzett értéket tárol), és az aktuális böngésző is. Nincs automatikus belépés: a belépés oldal jön a „Jelszavad megváltozott” üzenettel. A címre vonatkozó belépési tiltás (axes) törlődik. A megerősítetlen fiók megerősítetté válik (a levél megérkezése bizonyítja, hogy övé a postafiók), és a rejtett mester profilja látható lesz.
- **Levél:** `templates/accounts/email/password_reset_*.txt`; az oldal nevét, mint a többi levélnél, a `SITE_NAME` beállítás adja.
- **Korlátok és időzítés:** címenként 1 / perc és 5 / óra (lásd a fenti táblázatot és a `LocMemCache` megjegyzést). A levél minden ágon elkészül (token, sablon), csak a kiküldés marad el, de ahol levél megy ki, ott az SMTP ideje hozzáadódik: a levél nélküli válasz így is észrevehetően gyorsabb lehet. Teljesen csak a háttérben (sorból) küldött levél tüntetné el.
- **Naplók:** a tokenes első kérés címe a hozzáférési naplóba bekerül (a `runserver` terminálban is látszik); a link 1 óráig érvényes, és csak a következő oldalon beírt új jelszóval használható. Egy levélszűrő, amely előre megnyitja a linket, nem cserél jelszót.

## Felépítés

- `config/` – Django-beállítások, URL-ek
- `accounts/` – felhasználók, regisztráció, e-mail-megerősítés, belépés, elfelejtett jelszó, jogosultságok
- `listings/` – kategóriák, hirdetések, jelentkezések, munkák (`Job`), szolgáltatás-hirdetések
- `tickets/` – hibajegyek (panaszok, problémák az ügyfélszolgálatnak) és a válaszok
- `templates/` – közös sablonok
- `docs/superpowers/` – terv és megvalósítási terv

## Ajánlatkérés egy mestertől

A közeli mesterek listáján és a mester adatlapján az „Ajánlatot kérek” gomb ugyanazt az űrlapot nyitja meg, mint a hirdetésfeladás, de „Ajánlatkérés” címmel és „Ajánlatkérés elküldése” gombbal; az űrlap fölött látszik, kitől kér ajánlatot a felhasználó, és hogy a kérés hirdetésként is megjelenik, a „Mégse” pedig a mester adatlapjára visz vissza (`/hirdetes/uj/?kat=<szakma>&mester=<mester azonosítója>`, a mester rejtett mezőben marad, ha az űrlap hibával tér vissza). A hirdetés feladása után a mester e-mailt kap a hirdetés címével, helyével és linkjével (`emails.send_offer_request_email`, sablon: `templates/listings/email/offer_request_*.txt`), és jelentkezhet rá a szokásos módon. Ismeretlen, inaktív vagy nem mester azonosító esetén az oldal a sima hirdetésfeladás.

## Szolgáltatás ára

A mester pontos árat ad meg dinárban egy szolgáltatásnál (Szolgáltatásaim → Új szolgáltatás / Szerkesztés): összeg, egység (óra, alkalom, m², darab), és a „Kiinduló ár” jelölő („-tól”). Minden ármező kötelező, szerkesztéskor is.

- **Összeg:** egész szám, legalább 1 és legfeljebb 10 000 000 din (`listings.pricing.MAX_PRICE`: az elgépelt nullák ellen). Ezres tagolással is beírható (`3000`, `3 000`, nem törhető szóközzel is); tizedes, előjel, betű és más írásrendszer számjegyei nem fogadhatók el.
- **Megjelenítés:** „3 000 din/óra”, kiinduló ár esetén „3 000 din/óra-tól”, ár nélküli (régi) sornál „Ár egyeztetés alapján”. Egyetlen függvény írja (`listings.pricing.format_price`), ezt hívja a `{{ szolgaltatas|service_price }}` sablonszűrő (`{% load fmh %}`; bármilyen objektummal működik, amelynek van `price_amount`, `price_unit` és `price_from` mezője). Ezt használja a Szolgáltatásaim lista és a közeli mesterek kártyája; a térkép felugró ablaka ennek a kártyának a másolata (a térképnek nincs saját adata), így ott is ugyanez a szöveg látszik, a sablon escape-elésével. Az ezres tagolás nem törhető szóköz, hogy az ár ne törjön két sorba.
- **Régi szolgáltatások:** nem vesznek el, lásd a migrálás leírását fent. A mester- és cégadatlap (másik kolléga kártyája) még nincs a mainben, ezért az ott megjelenő ár nem készült el; a szűrő ott is használható lesz.
- **Törlési napló:** a szolgáltatás törlésekor a pontos ár is bekerül a naplóba; az üres érték „–”.

## Munkák (`Job`)

Amikor a hirdető kiválaszt egy mestert (`Ad.choose`), ugyanabban a tranzakcióban létrejön a hirdetés `Job`-ja **Elvállalva** állapotban. Egy hirdetéshez egy munka tartozik; ha a Job létrehozása nem sikerül, a hirdetés állapota sem változik.

- **Állapotok:** Elvállalva (`assigned`) → Folyamatban (`in_progress`) → Lezárva (`done`). Csak előre, csak ebben a sorrendben (`Job.TRANSITIONS`, `can_transition_to`, `transition_to`); a Lezárva végállapot. A még le nem zárt munka panasz után **Vitatott** (`disputed`) lesz; onnan csak az ügyfélszolgálat döntésével lehet tovább: Lezárva vagy vissza Folyamatban (lásd: Hibajegyek).
- **Megkezdés:** a mester a Munkáim oldalon a „Munka megkezdése” gombbal (POST `/munkaim/<id>/megkezdes/`) léptet Elvállalva → Folyamatban. Csak a saját munkáját érheti el (más mester munkájára 404, nem mesterre 403).
- **Lezárás:** a munkát mindkét fél igazolja a „Kész” gombbal (lásd lent: „Mindkét fél igazolja, hogy kész a munka”); a második igazolással a Job Lezárva lesz, és a hirdetés is. A hirdető „Lezárás” gombja (`Ad.close`) csak Job nélküli hirdetésnél van meg (a mester fiókját törölték); ha a hirdetésnek van le nem zárt Jobja, az `Ad.close` hibát ad.
- **Munkáim:** a `Job` táblából olvas. Fülek: Elvállalva / Folyamatban / Lezárva / Mind (alapértelmezett: Mind, `?allapot=assigned|in_progress|closed|all`); a kártyán a Job állapota látszik. Ha a munkának van időpontja, az látszik a „Még nincs időpont” helyén; a le nem zárt munkán „Időpont megadása” (ha még nincs időpont) vagy „Áthelyezés” (ha van) gomb van. A Folyamatban lévő munkán „Kész” gomb van (a mester igazolása), és látszik, ha valamelyik fél már igazolta.
- **Időpont megadása:** a mester a saját, Elvállalva vagy Folyamatban lévő munkájához nap + órát ad meg (GET/POST `/munkaim/<id>/idopont/`; más mester munkájára 404, nem mesterre 403, lezárt munkánál hibaüzenet és átirányítás). Az óra 07:00–19:00 közötti egész óra (`listings.schedule.HOURS`, ugyanez a napi naptár sávja). Az időt az `Europe/Belgrade` időzónában értelmezzük (`settings.TIME_ZONE`), az adatbázisban UTC-ben van; a megjelenítés ismét helyi idő. Múltbeli időpont nem fogadható el, 5 perc türelmi idővel (10:03-kor még jó a 10:00). A legkésőbbi nap 2100-12-31 (a naptár sem mutat későbbit). Két munka ugyanarra az órára is menthető, de előbb figyelmeztetés jön (lásd „Áthelyezés” lent); a napi nézet mutatja, hogy az óra foglalt. Az időpontot a hirdető és a munka mestere látja a hirdetés oldalán (`ad_detail`), más mester nem. A mentés zárolt sorral megy, ezért a hirdető közbeni lezárását nem írja felül.
- **Áthelyezés:** a már beállított időpontot ugyanez az űrlap és nézet (`job_schedule`) átteszi, ugyanazokkal a szabályokkal és órakörrel (07:00–19:00); ilyenkor a felirat „Áthelyezés”. **Ütközés:** ha a mesternek már van másik, le nem zárt (Elvállalva / Folyamatban) munkája vagy elfogadott helyszíni megtekintése (nyitott hirdetésnél) ugyanabban az órában (`schedule.conflicting_jobs`, `schedule.conflicting_inspections`, az óra bármelyik perce számít; a saját, a lezárt és más mester munkája nem), az űrlap nem ment, hanem kiírja a másik munka vagy megtekintés nevét és időpontját, és megjelenik egy második gomb („Mentés mégis”). A gomb azt az időpontot erősíti meg, amelyről a figyelmeztetés szólt (`confirm_conflict`): ha a mester közben más időpontot ír be, újra figyelmeztet. A mentett időpont azonnal látszik a naptárban és a Munkáim oldalon. Az ütközés csak figyelmeztetés, nincs rá adatbázis-szabály (a párhuzamosan, két lapról egy órába tett munkát sem akadályozza meg); a múltbeli és a túl késői nap megerősítéssel sem menthető. Ha az időpont nem változik (újramentés), nincs ütközésvizsgálat és nincs e-mail.
- **E-mail az új időpontról:** ha a munkának volt régi időpontja, és az eltér az újtól, a hirdető levelet kap (`listings/emails.py`, sablonok: `templates/listings/email/job_rescheduled_*.txt`). Tartalma: a munka címe, a mester neve, a régi és az új időpont (Europe/Belgrade), teljes link a hirdetésre (a megerősítő levél linkjéhez hasonlóan a kérés hosztjából épül); telefonszám és más személyes adat nincs benne. Az első beállításnál, változatlan időpontnál és inaktív hirdetőnek nem megy levél. A küldés a tranzakció lezárása után történik (`transaction.on_commit`), így egy visszagörgetett mentés nem küld semmit; ha a küldés bármiért hibázik (SMTP-hiba, rossz levelezési beállítás), az időpont elmentve marad, és csak a kivétel típusa kerül a naplóba (nem a cím).
- **Naptár** (`/naptar/`, menü: „Naptár”, csak mesternek): a saját munkák időpontjai. `?nezet=het|nap&datum=ÉÉÉÉ-HH-NN`: heti nézet (alapértelmezett, hétfői kezdéssel, a hét bármelyik napja megadható) vagy napi nézet, Előző / Következő / Ma gombokkal. A hét és a nap határa helyi éjfél (Europe/Belgrade). Hibás `nezet` vagy `datum` esetén a mai hétre esik vissza; a `datum` 2000-01-01 és 2100-12-31 között fogadható el. A napi nézet 07:00–19:00 óránként mutatja, mi **Foglalt** és mi **Szabad**: az Elvállalva és Folyamatban lévő munka foglalja a kezdő óráját, a lezárt munka látszik, de nem foglal. (`TODO(shortcut)`: egy munka csak a kezdő óráját foglalja, a hossza nincs tárolva.) A sávon kívüli időpontok (pl. adminból megadott 21:00) a napi nézet alján, a „Sávon kívül” listában látszanak. Keskeny képernyőn (1200 px alatt) a heti rács napok szerinti listává esik össze. Egy lekérdezés tölti be az eseményeket, a munkák számától függetlenül.
- **Más események a naptárban:** a naptár nem munkákat, hanem `listings.schedule.CalendarEvent` elemeket mutat, amelyeket az `EVENT_SOURCES` forrásfüggvényei adnak (`(user, start, end) -> [CalendarEvent]`). Újfajta esemény (pl. helyszíni megtekintés) egy új forrásfüggvény és egy sor a listában, a nézethez és a sablonhoz nem kell nyúlni.
- **A hirdető telefonszáma:** a hirdetés oldalán a munka mestere látja (hívható linkként), a kiválasztástól a munka lezárásáig (Vitatott munkánál is). Más mester, a még ki nem választott jelentkező és az ügyfélszolgálat nem látja; a hirdető a mester kiválasztásakor figyelmeztetést kap erről.
- **Két forrás:** a `Job.master` és az `Ad.chosen_master` két külön oszlop, adatbázis-szabály nem köti őket össze. Az admin, a shell vagy egy törölt fiók eltérítheti őket egymástól; a Munkáim oldalon a `Job.master` számít.

## Értékelések (US-3)

A mester értékelései (`listings.Rating`: munkánként egy, 1–5 csillag és vélemény; migráció: `listings/0015_rating`) a mester adatlapján jelennek meg: a kártyán az átlag és a darabszám („★ 4,5 · 3 értékelés”), alatta a legutóbbi 5 értékelés, a Korábbi munkák listáján pedig minden munka saját értékelése (és a kész munka fotói, lásd lent). Ugyanez az átlag látszik a közeli mesterek kártyáján (és így a térkép felugró lapján, amely a kártya másolata) és a hirdető jelentkezői között. Értékelés nélkül marad a „Még nincs értékelés” felirat.

- **Az átlag nincs tárolva:** a `listings/ratings.py` minden oldalbetöltéskor a `Rating` táblából számolja (egy lekérdezés egy egész listára, `ratings.attach`), ezért egy új értékelés után rögtön mindenhol az új átlag látszik. A szöveget egy sablontag írja: `{% rating osszegzes %}` (`{% load fmh %}`), a csillagokat a `{{ n|stars }}` szűrő.
- **Értékelő (`author`):** az értékelést a hirdetés gazdája írja a munka mesteréről (`job.master`; külön mester mező nincs). Az `author` a `User`-re mutat (`null=True`, fiók törlésekor `SET_NULL`); a `0016_rating_author_comment_limit` migráció a meglévő sorokban a `job.ad.owner`-rel tölti ki (adatmigráció, visszafelé nem csinál semmit).
- **Szabályok (a modellben és a `listings/ratings.py`-ban, nem űrlapban; az űrlap ezeket hívja):** csillag 1–5 (validátor és adatbázis-szabály); a vélemény legfeljebb `ratings.RATING_COMMENT_MAX` = 500 karakter (`MaxLengthValidator` és `listings_rating_comment_max_length` DB-szabály); `Rating.clean()`: a munka csak `done` (lezárt) lehet („Csak lezárt munkát lehet értékelni.”), és az `author` a `job.ad.owner` kell legyen; munkánként egy értékelés (OneToOne).
- **Ki értékelhet:** `ratings.can_rate(user, job)` igaz, ha a munka lezárt, a felhasználó a hirdetés gazdája és a munkának még nincs értékelése; bejelentkezetlen felhasználóra (vagy `None`-ra) hamis. **Szerkeszthetőség:** `Rating.is_editable(now=None)` a létrehozástól számított `ratings.EDIT_WINDOW` = 48 óráig igaz.
- **Értékelés írása:** a lezárt munka hirdetésének oldalán az „Értékelés” gomb (`/munka/<id>/ertekeles/`, `views.rate_job`, `RatingForm`, sablon: `templates/listings/rate_job.html`), csak a hirdetés gazdájának (másnak 404, más szerepkörnek 403). 1–5 csillag kötelező, a vélemény nem; a sortörés egy karakternek számít. Elküldés után ugyanitt 48 óráig „Értékelés szerkesztése” gomb van, és az oldal mindig mutatja a saját értékelést; utána már csak olvasható. A csillagok natív rádiógombok (egér, érintés, billentyűzet: Tab és nyilak), JS nélkül is működnek; a számlálót a `fixmyhome.js` `initCounters`-e frissíti.

## A kész munka fotói (US-4)

Amikor a mester végzett, lefotózza a kész munkát, hogy legyen bizonyíték (`listings.JobPhoto`, migráció: `listings/0017_job_photo`).

- **Feltöltés:** a hirdetés oldalán, „A kész munka fotói” résznél (`#fotok`; a Munkáim kártyáján a „Fotó a kész munkáról” gomb visz ide), POST `/munkaim/<id>/fotok/`. Egyszerre több kép is mehet; telefonon a mező a hátsó kamerát nyitja (`accept="image/*" capture="environment"`). **Legalább egy kép kötelező:** üres beküldésre hibaüzenet jön, és a `Job.has_completion_photos` mondja meg, van-e már fotó (a mester igazolása ezt megköveteli).
- **Ellenőrzés és kicsinyítés:** ugyanaz, mint a referenciaképeknél: legfeljebb 5 MB, JPG, PNG, WebP vagy GIF (`validate_image_upload`), és a Pillow-nak valódi képnek kell lennie; ha egy kép rossz, a csomagból semmi nem kerül fel. Mentéskor a `shrink_image` legfeljebb 1600 px-es JPEG-re kicsinyít. Munkánként legfeljebb 10 fotó (`JobPhoto.MAX_COUNT`).
- **Ki tölthet fel:** csak a munka mestere (más mesternek 404, nem mesternek 403), és **csak Folyamatban lévő munkához** (`Job.can_upload_photos`): az Elvállalva munkát előbb meg kell kezdeni, a Lezárva és a Vitatott munkához nem kerülhet új fotó (a fotó a lezárás előtti bizonyíték, utólag ne lehessen hozzátenni). A mester maga nem törölheti; az ügyfélszolgálat igen (lásd: Moderálás), és az adminban is törölhető (naplózva).
- **Ki látja:** a hirdetés oldalán a hirdető és a munka mestere (más mester és az ügyfélszolgálat a hirdetés oldalán nem). Lezárás után a mester adatlapján a Korábbi munkák között is megjelennek (az első 4 bélyegkép, mint a hirdetés képeinél). A képfájlok a többi feltöltött képhez hasonlóan a `media/jobs/` alatt vannak.
- A `seed_demo` nem tölt be munkafotót.

## Mindkét fél igazolja, hogy kész a munka (US-4)

A munka csak akkor zárul le, ha a mester **és** a hirdető (felhasználó) is igazolja, hogy kész.

- **„Kész” gomb:** a hirdetés oldalán, „A munka igazolása” résznél (`#igazolas`) mindkét félnek, a mesternek a Munkáim kártyáján is. POST `/munka/<id>/kesz/` (CSRF), csak a munka mestere és a hirdetés gazdája nyomhatja meg (másnak 403, GET-re 405). A `next` mező (helyi URL) mondja meg, hová térjen vissza (a Munkáim gombja oda), különben a hirdetés oldalára.
- **Sorrend:** bármelyik fél kezdheti. A hirdető már Elvállalva munkánál is igazolhat; a mester csak Folyamatban lévő munkánál, és csak ha már feltöltött **legalább egy fotót** a kész munkáról (`Job.has_completion_photos`), különben hibaüzenetet kap, és a fotófeltöltéshez kerül.
- **Állapot:** „Mester igazolta” / „Felhasználó igazolta” (`Job.confirmation_label`, címke a hirdetés oldalán és a Munkáim kártyáján), a két igazolás ideje (`master_confirmed_at`, `customer_confirmed_at`), és ha mindkettő megvan: **Lezárva** (a Job `done`, `closed_at` kitöltve, a hirdetés is Lezárva).
- **E-mail:** az első igazolás után a másik fél levelet kap a saját nyelvén (`User.language`): ki igazolta, melyik munkát, és egy link a hirdetés igazolás részére (`listings/emails.py`, sablon: `templates/listings/email/job_confirmed_*.txt`). A tranzakció után megy ki, inaktív fióknak nem. A második igazolás (a lezárás) nem küld levelet.
- **Dupla kattintás:** az újabb „Kész” semmit nem változtat, nem hiba és nem küld újabb levelet (`Job.confirm` → `ALREADY`). A `Job.confirm` a hirdetés, majd a munka sorát zárolja (`select_for_update`, ugyanabban a sorrendben, mint az `Ad.close`), és feltételes `UPDATE`-tel írja az igazolást és a lezárást, így két párhuzamos kérésből (SQLite-on is) pontosan egy zár le.
- **Egyszer, a végső lezáráskor:** a `Job.confirm` az egyetlen hely, ahol a munka a felületen Lezárva lesz, és pontosan egyszer adja vissza a `Job.CLOSED`-ot. Ami a lezáráskor egyszer kell (pl. a fizetés, #94), erre épüljön.
- **Vitatott munka** nem igazolható. Visszavonni egy igazolást nem lehet. A `seed_demo` lezárt munkáján mindkét igazolás ki van töltve.

## Moderálás: jelentés és törlés (US-12)

Bármely belépett felhasználó jelentheti a sértő vagy oda nem illő tartalmat, az ügyfélszolgálat pedig indoklással törölheti. A törlés a **Törlési naplóba** kerül (`/torlesi-naplo/`), a tartalom szerzője pedig e-mailt kap.

- **Mit lehet jelenteni:** a hirdetést és a képeit (1. sprint, a hirdetés oldalán a „Jelentés” gomb, `/hirdetes/<id>/jelentes/`), valamint az értékelést, a szolgáltatást, a mester profilképét, a referenciaképet és a kész munka fotóit (#88). Ez utóbbiaknál a „Jelentés” gomb egy külön oldalra visz (`/jelentes/<fajta>/<id>/`, fajta: `ertekeles`, `szolgaltatas`, `profilkep`, `referenciakep`, `munkafoto`), ott kell okot választani (POST, CSRF-fel), utána visszavisz oda, ahonnan jött (`?next=`, csak ugyanerre az oldalra).
- **Hol a gomb:** a mester adatlapján (profilkép, értékelések, a Korábbi munkák fotói és értékelései, referenciaképek), a közeli mesterek listáján (szolgáltatások), és a hirdetés oldalán a kész munka fotóin (a hirdetőnek). Csak ott, ahol a néző a tartalmat egyébként is látja: a még le nem zárt munka fotóit csak a hirdető (és a mester) látja, a szolgáltatásokat a felhasználók, a profilképet csak mesternél (az adatlapján). A saját tartalmán senkinek nincs gomb (az értékelést a hirdető írta, a mester jelentheti), és az ügyfélszolgálat sem jelent, hanem nála ugyanott „Törlés” link van.
- **Egyszer:** ugyanazt a tartalmat egy felhasználó csak egyszer jelentheti (adatbázis-szabály is). A `Report` most pontosan egy tartalomra mutat: `ad` (+ ha kép, `image`), `rating`, `service`, `avatar_user` (akinek a profilképe), `reference` vagy `job_photo` (`listings_report_one_target`); migráció: `listings/0018_report_new_content` (csak új, üres oszlopok és szabályok, a meglévő jelentések változatlanok maradnak).
- **Jelentések listája** (`/jelentesek/`): minden jelentés egy helyen, a tartalom fajtájával, címével / képével, az okkal és a jelentővel. A „Kezelés” a hirdetésnél és a képénél a hirdetés oldalának moderálás részére visz, a többinél a moderálás oldalra (`/moderalas/<fajta>/<id>/`, csak az ügyfélszolgálat), ahol a tartalom, a jelentései és a törlés indoklással látszanak.
- **Törlés:** egy tranzakcióban a tartalom és a jelentései törlődnek, és minden a naplóba kerül (ki, mikor, miért, mi). A profilkép nem külön rekord: a fiók megmarad, csak a kép tűnik el (naplóban: „profilkép”, a fiók azonosítójával). A képfájlok a sikeres törlés után a lemezről is törlődnek. A szerző e-mailt kap (a hirdetés és a hirdetéskép törléséről is) a saját nyelvén, a tartalom fajtájával, címével és az indoklással (`emails.send_content_deleted_email`, sablon: `templates/listings/email/content_deleted_*.txt`); inaktív fióknak nem megy levél. A logika a `listings/moderation.py`-ban van (`KINDS`: fajtánként ki a szerző, ki látja, hogyan jelenik meg); új tartalomfajta egy új `Kind` és egy új `Report` mező.
- **A törölt értékelés nem számít az átlagba:** az átlag nincs tárolva, minden oldalbetöltéskor a `Rating` táblából számolódik (lásd: Értékelések), ezért a törlés után azonnal mindenhol nélküle látszik.
- `TODO(shortcut)`: a profilkép jelentése a fiókra mutat, nem az adott képre: ha a mester közben új képet tölt fel, az ügyfélszolgálat már az újat látja. Jelentést elutasítani (törlés nélkül lezárni) még nem lehet, és nincs külön korlát a jelentések számára (egy tartalmat mindenki csak egyszer jelenthet).

## Hibajegyek (`tickets`)

Panaszok és problémák az ügyfélszolgálatnak (US-13, US-4), külön appban (`tickets/`).

- **`Ticket`:** ki küldte (`author`), melyik munkához tartozik (`job`, nem kötelező: csak a munka miatti panasznál), tárgy, leírás, kép (nem kötelező, feltöltéskor kicsinyítve, mint a hirdetésképek), állapot, beküldés és utolsó módosítás ideje. Állapotok: **Új** (`new`) → **Folyamatban** (`in_progress`) → **Lezárva** (`closed`).
- **`TicketMessage`:** a hibajegy üzenetei (az ügyfélszolgálat válaszai és a küldő további üzenetei), időrendben. Ha a szerző fiókját törlik, az üzenet megmarad (szerző nélkül).
- **Adatbázis-szabályok:** az állapot csak a felsoroltak egyike, a tárgy, a leírás és az üzenet nem lehet üres. A munka törlése a hibajegyet nem törli (`SET_NULL`), a küldő fiókjának törlése igen (`CASCADE`, naplózva: a `tickets` app is a törlési naplóba kerül).
- **Bemutató adatok:** a `seed_demo` 4 hibajegyet tölt be (egy a felhasználótól munka nélkül, egy a villanyszerelőtől egy munkához válaszokkal, egy lezárt a felhasználótól, és egy panasz a második hirdetőtől a vitatott „Fürdőszobai villanyszerelés” munkára, az ügyfélszolgálat és a hirdető üzeneteivel). Egy már betöltött hibajegyet nem ír felül.
- Az adminban (`/admin/`) a hibajegyek az üzeneteikkel együtt szerkeszthetők.
- **Beküldés** (`/hibajegyek/uj/`, menü: „Segítség / hibajelentés”): a felhasználó, a mester és a (jóváhagyott) cég írhat az ügyfélszolgálatnak tárggyal, leírással és nem kötelező képpel (JPG, PNG, WebP, GIF, legfeljebb 5 MB). Az ügyfélszolgálat nem küld hibajegyet (403).
- **Saját hibajegyeim** (`/hibajegyek/`, az oldalsáv alján): a saját hibajegyek állapottal, a legújabb elöl. Megnyitva (`/hibajegyek/<id>/`) a leírás, a kép és az üzenetek látszanak; amíg a hibajegy nincs lezárva, a küldő válaszolhat is (`/hibajegyek/<id>/uzenet/`). Más hibajegye 404, mintha nem létezne.
- **Állapotváltás** (csak az ügyfélszolgálat, a hibajegy oldalán; POST `/hibajegyek/<id>/allapot/`): Új → Folyamatban → Lezárva, egyesével (`Ticket.TRANSITIONS`, `Ticket.change_status`). Lezárt hibajegy újranyitható (vissza Folyamatban), de csak indoklással. Minden váltás a `TicketStatusChange` táblába kerül (ki, mikor, miről mire, miért); az oldal „Előzmények” része ezt mutatja a küldőnek és az ügyfélszolgálatnak is (a küldő nem látja, ki váltott). A sor zárolva változik, így két ügyintéző nem lépteti ugyanabból az állapotból egyszerre. A `seed_demo` a bemutató hibajegyekhez is betölti az előzményeket.
- **Az ügyfélszolgálat listája** (`/ugyfelszolgalat/hibajegyek/`, menü: „Hibajegyek”, csak az ügyfélszolgálat): táblázat az állapottal, a tárggyal, a küldővel és a beküldés idejével. Szűrés állapotra (`?allapot=all|new|in_progress|closed`, a füleken a darabszámmal), rendezés dátumra (`?rendezes=uj|regi`, alapból a legújabb elöl); hibás érték esetén az alapértelmezés. Megnyitva a hibajegy oldalán a teljes leírás, a kép, a hozzá tartozó munka (linkkel a hirdetésre) és az üzenetek látszanak.
- **Válasz a hibajegyre** (POST `/hibajegyek/<id>/uzenet/`): a hibajegy oldalán az ügyfélszolgálat válaszolhat, a küldő pedig visszaírhat, amíg a hibajegy nincs lezárva. Az ügyfélszolgálat válaszáról a küldő e-mailt kap a válasz szövegével és a hibajegy linkjével (`tickets/emails.py`, sablon: `templates/listings/email/ticket_reply_*.txt`; a tranzakció után megy ki, inaktív fióknak nem). A Saját hibajegyeim listán minden hibajegynél látszik, hány válasz érkezett rá.
- **Panasz egy munkára** (US-4, a hirdetés oldalán a „Probléma van” gomb, `/hirdetes/<id>/panasz/`): a hirdető a lezárás (igazolás) helyett panaszt tehet szöveggel és nem kötelező képpel, amíg a munka Elvállalva vagy Folyamatban van. Egy tranzakcióban: a munkából hibajegy lesz (`Ticket.job` kitöltve, tárgy: „Panasz: <a hirdetés címe>”), a munka új állapota **Vitatott** (`Job.Status.DISPUTED`, migráció: `listings/0014_job_disputed`), a mester pedig e-mailt kap (`tickets/emails.py`, sablon: `templates/listings/email/complaint_*.txt`; a tranzakció után megy ki, inaktív mesternek nem). Vitatott munkára nem lehet újra panaszt tenni, és a hirdetés nem zárható le (`Ad.close` hibát ad, a gomb eltűnik), a mester sem kezdheti meg. A vitatott munka a Munkáim „Mind” fülén látszik. Hogy mi lesz a vitatott munkával, azt az ügyfélszolgálat dönti el (lásd lent). A gomb a „Kész” (igazolás) mellett van; a vitatott munkát egyik fél sem igazolhatja.
- **Az ügyfélszolgálat dönt a vitatott munkáról** (US-4, csak az ügyfélszolgálat, POST `/hibajegyek/<id>/dontes/`, `tickets.views.ticket_dispute_decision`, `Ticket.decide_dispute`): ha a hibajegy munkája Vitatott, a hibajegy oldalán két gomb jelenik meg közös indoklás-mezővel: **„A munka rendben, lezárható”** és **„Vissza a mesterhez javításra”**. Indoklás nélkül (üres vagy csak szóköz), ismeretlen döntéssel vagy nem vitatott munkánál hibaüzenet jön (400), és semmi sem változik. Más szerepkör 403, belépés nélkül a belépéshez irányít.
  - **Lezárás:** egy tranzakcióban, zárolt hirdetés- és munkasorral (előbb a hirdetés, mint az `Ad.close`-nál) a hirdetés Lezárva lesz, és a munka is (`Job.close_by_support`: `closed_at` és `customer_confirmed_at` kitöltve, az ügyfélszolgálat a hirdető igazolása helyett dönt, így a hirdető utána értékelhet). **Visszaküldés:** a munka újra Folyamatban (`Job.TRANSITIONS`: Vitatott → Lezárva / Folyamatban), a `closed_at` üres marad, a hirdetés Folyamatban marad; a hirdető újra panaszt tehet. A panasz előtti igazolások törlődnek (`Job.return_to_master`), így a javítás után mindkét félnek újra igazolnia kell.
  - **Tárolás:** a döntés a `DisputeDecision` táblába kerül (döntés, indoklás, ki döntött, mikor; migráció: `tickets/0003_dispute_decision`), egy üzenet is a hibajegyre (hogy a küldő lássa), és a hibajegy állapota is követi: lezáráskor Lezárva, visszaküldéskor Folyamatban (lezárt hibajegyet újranyit). A hibajegy „Előzmények” része a döntést és az indoklást is mutatja.
  - **E-mail:** a hirdető és a mester is levelet kap a döntésről és az indoklásról (`tickets/emails.py` `send_dispute_decision_emails`, sablon: `templates/listings/email/dispute_decision_*.txt`; mindenki a saját nyelvén, a tranzakció után megy ki, inaktív fióknak nem; hibánál csak a kivétel típusa kerül a naplóba).

## Közös elemek (kinézet)

> A `design-v2/` lezárt mintagyűjtemény (statikus HTML), csak hivatkozásnak marad; nem frissül, és nem kell hozzá igazítani. A kinézet forrása a `static/css/base.css` és a `templates/`.
> Kivétel a 3. sprint terve (#100): a `design-v2/harmadik-sprint.html` és az onnan linkelt oldalak már a valódi `static/css/base.css`-t használják; csak az új elemek vannak a `design-v2/s3.css`-ben és a `design-v2/s3.js`-ben (ezek megvalósításkor a `base.css`-be, illetve a `fixmyhome.js`-be kerülnek).

A Django egyetlen stíluslapja a `static/css/base.css`.

- **Tokenek:** minden szín és betűtípus csak a `base.css` `:root` részében van megadva, máshol csak `var(--…)` szerepelhet. Ellenőrzés: `grep -nE '#[0-9a-fA-F]{3,8}\b|rgba?\(' static/css -r` csak a `:root` sorait adhatja ki.
  - `--ink` (fekete): szöveg, keretek, oldalsáv. `--bg` (betonszürke): háttér. `--white`: kártyák és mezők.
  - `--lime`: az egyetlen kiemelőszín, csak fekete felületen vagy fekete kerettel (aktív menüpont, fő gomb hoverje, „Nyitott” pötty).
  - `--grey`, `--text-2`, `--line`, `--faint`, `--disabled`: halványabb szöveg és vonalak. `--error`: csak űrlaphiba.
  - `--cat-<szakma>`: a szakmák színei. A kártyán a `.cat-<szakma>` osztály állítja be a `--cat`-et (felső csík, a szakmacímke négyzete).
  - `--sans` (Space Grotesk): szöveg és óriási címek. `--mono` (JetBrains Mono): címkék, gombok, számok.
- **Oldalváz:** minden sablon a `templates/base.html`-ből öröklődik. Bal oldalt a fekete oldalsáv (`.sb`), benne a szerepkör szerinti menü, a „Hirdetés feladása” gomb (felhasználó), lent a profil, az Alapadatok (mester) és a Kilépés. 900 px alatt felső sáv lesz belőle, a menü a „Menü” gombbal nyílik. A tartalom a `{% block content %}`-be kerül: `.page-head` (benne `.eyebrow`, `.page-title`, `.page-lead`), alatta `.card` / `.card-list`.
- **Gombok:** `.btn` + `.btn-primary` (fekete, lime felirat, nyíl: a fő művelet), `.btn-secondary` (keretes), `.btn-danger` (törlés, visszavonás), `.btn-ghost` (aláhúzott link). Méret: `.btn-sm`, `.btn-block`.
- **Űrlap:** `.form-field` (aláhúzott mező, mono címke; hibánál `.has-error`), alatta `<p class="field-error">`; a `templates/listings/_form_fields.html` ezt egy sorból kirakja. Űrlapszintű hiba: `.form-alert`.
- **Címkék és jelölők:** `.badge` + `.badge-open/-progress/-closed/-withdrawn` (hirdetés), `.badge-pending/-accepted/-rejected` (jelentkezés; a munka „Elvállalva” állapota is `.badge-accepted`), `.chip`, `.pill-distance`, `.trade-label`, `.avatar`, `.toggle`, `.empty-state`. A naptár saját osztályai: `.cal-*`. Ikonok és avatar: `{% load fmh %}`, `{% icon "pin" %}`, `{% avatar user.name %}`.
- **Oldalszerkezetek (V2):** keresősor + lista/térkép (`.search`, `.split`, `.mlist`, `.mrow`), számozott űrlapszakaszok (`.sec`), hirdetés-idővonal és oldalpanel (`.timeline`, `.ad-grid`, `.side`, `.app`), mester-oldalak (`.m-filters`, `.board-row`, `.job`, `.svc-row`, `.switch`, `.tiles`).
- **Mobil (900 px alatt):** ugyanaz a kinézet, mint gépen: a `@media` blokkban csak elrendezés változhat (oszlopok, sorrend, méret, térköz), szín, keret, árnyék és animáció nem. Minden gomb, link, szakma-chip és választógomb legalább 44 px magas. A lista + térkép oldalakon (Mesterek a közelben, a mester Hirdetések oldala) a „Nézet: Lista / Térkép” váltó (`templates/listings/_view_switch.html`) mutatja az egyiket; gépen rejtve van, ott mindkettő látszik. A túl hosszú egyszavas címek (`.page-title`) betűmérete telefonon addig csökken, amíg elférnek. Ellenőrzés 360 és 390 px-en, Chromium és WebKit alatt, magyarul és szerbül.
- JS-hookok (`static/js/fixmyhome.js`): `.sb-toggle`, `.view-switch`, `[data-geolocate]`, `#map[data-api]`, `input[data-preview]`, `form[data-confirm]`.

## Telepíthető app (PWA)

- **Manifest:** `static/manifest.webmanifest` (név, ikonok, `theme_color` = `--ink`, `background_color` = `--bg`; egy teszt figyeli, hogy egyezzen a `base.css` tokenjeivel). Ikonok: `static/icons/` (192, 512, maskable 512, apple-touch 180), lime franciakulcs fekete alapon; a forrás a `static/icons/icon.svg` (ebből készültek a PNG-k, a maskable 80%-ra kicsinyítve).
- **Service worker:** `/sw.js` (Django-nézet: `config/pwa.py`, sablon: `templates/pwa/sw.js`), így az egész oldalra érvényes. Csak a „Nincs internet” oldalt (`/nincs-internet/`) és a hozzá kellő CSS-t, betűket tárolja, süti nélkül letöltve; minden más oldal mindig a hálózatról jön, bejelentkezett oldal nem kerül a gépre. Net nélkül a navigáció a „Nincs internet” oldalra esik vissza. Ha az offline oldal vagy a CSS-e változik, a `sw.js`-ben a `CACHE` nevét át kell írni (`v1` → `v2`), különben a telefonon a régi marad.
- **Az offline oldal** egyszer kerül a tárba, és bármelyik nyelven jöhet elő, ezért magyarul és szerbül is ott van rajta minden (nem a fordítási fájlból jön).
- **Kipróbálás:** asztali Chrome, `localhost` → DevTools → Application (Manifest, Service workers; a Network fülön „Offline”). Telefonra telepíteni csak HTTPS-en lehet.

## Fordítás (magyar + szerb latin)

Az app kétnyelvű: magyar (alapértelmezett) és szerb latin (`sr-latn`). A nyelvet az oldalsáv HU / SR gombja állítja (sütiben marad), ennek hiányában a böngésző `Accept-Language` fejléce. Az URL-ek mindkét nyelven magyarok.

- **Új szöveg:** a forrásban mindig magyarul írd, és jelöld meg. Pythonban `gettext_lazy` (modellek, űrlapok, modulszintű konstansok) vagy `gettext` (nézetek, a kérés közben), sablonban `{% load i18n %}` + `{% translate "…" %}` / `{% blocktranslate %}`, JS-ben `gettext("…")`. Változót ne f-stringgel tegyél bele, hanem `_("… %(nev)s …") % {"nev": …}` alakban, hogy a fordító lássa.
- **Melyik mappába kerül:** a `.py` fájlok szövegei az app saját mappájába (`accounts/locale/`, `listings/locale/`), a sablonoké és a JS-é a gyökér `locale/` mappába (`django.po`, illetve `djangojs.po`).
- **Kigyűjtés és fordítás** (szerb fájl: `…/locale/sr_Latn/LC_MESSAGES/*.po`, a `msgstr ""` sorokat kell kitölteni):

  ```bash
  cd listings && python ../manage.py makemessages -l sr_Latn && cd ..   # ugyanígy: cd accounts
  python manage.py makemessages -l sr_Latn -e html,txt -i '*.py' -i 'design*' -i docs   # sablonok → locale/
  python manage.py makemessages -d djangojs -l sr_Latn -i 'design*' -i docs -i static/vendor   # JS → locale/
  python manage.py compilemessages -l sr_Latn
  ```

- A lefordított `.mo` fájlok is a repóba kerülnek, így a többieknek nem kell fordítaniuk. A `compilemessages`-hez a `gettext` csomag kell (`sudo apt install gettext`).
- A `makemessages` a `#, fuzzy` jelű (tippelt) sorokat nem fordítja le: ellenőrizd őket, majd töröld a jelölést.
- **Ami nem fordul:** az adatbázisban tárolt szöveg (a hirdetések, a felhasználók adatai, a törlési napló bejegyzései) és a települések nevei. A szakmák nevei a fordítási fájlból jönnek (`Category.__str__`); új szakmánál a nevét a `listings/models.py` `CATEGORY_NAMES` listájába is fel kell venni.

## Csapatmunka (git)

- A `main` ág stabil, nem commitolunk rá közvetlenül.
- Minden feladat külön ágon: `feature/<név>-<feladat>` (pl. `feature/kriszti-adatbazis`).
- Kis pull request, a merge squash merge.
- A feladatok a [FixMyHome Agile](https://github.com/users/filipkovac24/projects/1) GitHub Projectben vannak (issue-k ebben a repóban). A PR leírásába írd be: `Closes #<issue száma>`, és merge-kor a kártya magától a Done-ba kerül.
- Az AI-ügynökök (és mindenki) szabályai: `AGENTS.md`.
- A kód és az azonosítók angolul, a felület magyarul (és szerbül) íródik.
- Titkot (`.env`, jelszó, kulcs) soha ne commitolj.

## Bemutató telefonról (HTTPS)

A telefonos helymeghatározás és a PWA csak HTTPS-en működik. A bemutatóhoz a saját gépeden futó szervert Cloudflare-alagúton (quick tunnel) tesszük elérhetővé HTTPS-en. Az adatbázis (`db.sqlite3`) és a feltöltött képek (`media/`) a saját gépeden maradnak, a bemutató ugyanazokkal az adatokkal fut. A részletes háttér (miért kell `TRUST_PROXY_SSL_HEADER`, miért nem `*.trycloudflare.com` a host) a fenti **„Alagút és éles futtatás”** szakaszban van.

> ⚠️ **Nyilvános lesz:** amíg az alagút fut, a link ismerője eléri az oldalt. A bemutató-fiókok jelszava `test1234` (lásd **„Bemutató adatok”**), a feltöltött fájlok (avatar, hibajegy, képek) pedig a `DEMO_SERVE_FILES=1` miatt nyilvánosan elérhetők. Használat után **mindig állítsd le** az alagutat és a szervert (9. lépés), és a `.env`-ben állítsd vissza a `DEBUG=1`-et.

### 1. lépés: cloudflared telepítése (egyszer)

- **Windows:** PowerShellben: `winget install --id Cloudflare.cloudflared`. Ellenőrzés: `cloudflared --version`. Ha a winget nem ismeri fel, töltsd le a `cloudflared-windows-amd64.exe` fájlt a [cloudflared kiadásai](https://github.com/cloudflare/cloudflared/releases) oldalról, és nevezd át `cloudflared.exe`-re.
- **Linux (Debian/Ubuntu, amd64):** töltsd le a `cloudflared-linux-amd64.deb` csomagot a [kiadások](https://github.com/cloudflare/cloudflared/releases) oldalról, majd `sudo dpkg -i cloudflared-linux-amd64.deb`. Ellenőrzés: `cloudflared --version`. Más architektúránál a megfelelő csomagot válaszd.

Fiók nem kell hozzá. A `cloudflared` a kapott címet minden indításkor újragenerálja.

### 2. lépés: a `.env` beállítása (bemutató előtt, DEBUG=1-gyel)

A projekt mappájában (ahol a `manage.py` van), ha még nincs `.env`:

```powershell
copy .env.example .env        # Windows (PowerShell)
cp .env.example .env          # Linux
```

A bemutató előtti (első) futtatáshoz hagyd a `.env`-ben `DEBUG=1`-et, a `SECRET_KEY` lehet a példa értéke.

### 3. lépés: adatbázis és bemutató adatok (DEBUG=1 mellett)

A `seed_demo` **DEBUG=0 mellett leáll** (tilos éles/alagútos környezetben), ezért ezt még a `DEBUG=1` állapotban futtasd. Ha már korábban lefutott, ez a lépés elhagyható (többször is futtatható, nem duplikál).

```bash
python manage.py migrate
python manage.py seed_demo
```

Ez a `media/` mappába is átmásolja a demo képeket.

### 4. lépés: a DEBUG=0 beállítások előkészítése

Generálj egy véletlen titkos kulcsot (legalább 50 karakter). A kimenetet **ne** másold a README-be, se GitHubra, csak a saját `.env`-edbe:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

### 5. lépés: alagút indítása (1. terminál)

```bash
cloudflared tunnel --url http://127.0.0.1:8000
```

A kimenetben keresd a `https://<valami>.trycloudflare.com` címet. Ezt másold ki. Amíg a szerver nem fut, a címen 502-t kapsz, ez normális. **A cloudflaredet hagyd futni.**

### 6. lépés: a `.env` frissítése az új címmel

Állítsd a `.env`-et a kimásolt címmel (a `<cím>` helyére a saját címed kerüljön, a `https://` maradjon benne):

```env
DEBUG=0
SECRET_KEY=<a 4. lépésben generált kulcs>
ALLOWED_HOSTS=<cím, https:// nélkül, pl. valami-valami.trycloudflare.com>
CSRF_TRUSTED_ORIGINS=https://<cím, pl. valami-valami.trycloudflare.com>
TRUST_PROXY_SSL_HEADER=1
DEMO_SERVE_FILES=1
```

- Ne írd be a `*.trycloudflare.com` mintát: a pontos címet kell megadni.
- Az alagút címe minden indításkor más. Ha újraindítod a cloudflaredet, az új címmel ezt a lépést újra el kell végezni.
- `TRUST_PROXY_SSL_HEADER=1` nélkül végtelen átirányítás lesz. A `DEMO_SERVE_FILES=1` nélkül a CSS, JS és a feltöltött képek nem töltődnek be DEBUG=0 mellett.

### 7. lépés: szerver indítása (2. terminál)

```bash
python manage.py check
python manage.py runserver 127.0.0.1:8000
```

A szerver **127.0.0.1-en** fusson, ne `0.0.0.0`-n: kívülről így csak az alagúton át érhető el. A `check` figyelmeztetéseket adhat (pl. HSTS); hiba nélkül le kell futnia.

### 8. lépés: megnyitás a telefonon

1. A telefonon nyisd meg a `https://<cím>` (pl. `https://valami-valami.trycloudflare.com`) oldalt Chrome-ban vagy Safariban. Mobilnetről és Wi-Fi-ről is működik, a telefonnak nem kell ugyanarra a hálózatra kerülnie.
2. Jelentkezz be a bemutató-fiókkal, pl. `villanyszerelo@fixmyhome.test` / `test1234` (több fiók: lásd **„Bemutató adatok”**).
3. Helymeghatározás: a böngésző engedélyt kér. Engedd meg. Ha nem kéri, a böngésző oldalbeállításaiban add meg az oldalnak a helyhozzáférést, iPhone-on a Beállítások → Adatvédelem → Helyszolgáltatások alatt a böngésző helyhozzáférését is kapcsold be.
4. Ellenőrzés: a közeli mesterek/hirdetések listája a telefon helyzete szerint (a demo adatok Szabadka körül vannak) töltődjön be, a képek és a CSS (kinézet) jelenjenek meg.

> Telepítés a telefonra (PWA): a HTTPS-címen a böngésző menüjében „Alkalmazás telepítése” / „Hozzáadás a kezdőképernyőhöz” (iPhone-on Safari → Megosztás). Az alagút címe minden indításkor más, ezért új cím után újra kell telepíteni. Részletek: „Telepíthető app (PWA)”.

### 9. lépés: leállítás (bemutató után)

1. A 2. terminálban: `Ctrl+C` (a szerver leáll).
2. Az 1. terminálban: `Ctrl+C` (az alagút megszűnik, a link érvénytelen).
3. A `.env`-ben állítsd vissza a helyi fejlesztést: `DEBUG=1`, és töröld vagy kommentezd ki a `DEMO_SERVE_FILES=1` sort.
