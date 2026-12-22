# Szabályok AI-ügynököknek (és embereknek)

Ezek a szabályok minden kódoló ügynökre vonatkoznak (Claude Code, Codex stb.) és a csapattagokra is. A projekt leírása, az indítás és a tesztek a `README.md`-ben vannak.

## Feladatok: a GitHub Project a tábla

- A 3. sprinttől a feladatok a **[FixMyHome Agile](https://github.com/users/filipkovac24/projects/1)** GitHub Projectben vannak. Minden kártya egy issue ebben a repóban. Trellót már nem használunk; az 1–2. sprint kártyái is be vannak importálva (címke: `trello-import`).
- Munka előtt keresd meg a feladat issue-ját. Ha nincs, hozz létre egyet, és tedd be a projektbe (az issue oldalsávja → **Projects → FixMyHome Agile**), Sprint és Estimate mezővel.
- **Új issue formája** (az agilis néző ebből dolgozik, lásd `agile-viewer/README.md`):
  - Cím: rövid, magyar, felszólító vagy főnévi (pl. `Hibajegy állapotának váltása`). Ha becsülsz, a végére írhatod: `(3h)`.
  - Címkék: a sprint (`sprint-3`), és ha van, a user story (`US-13`); hibánál `bug`.
  - Assignee: aki csinálja (egy ember). Projektben: Sprint, Estimate (óra, szám), Status.
  - A `trello:<kód>` sort az importált issue-k törzsében ne töröld és ne írd át: ezzel kapcsolja a néző a Trello-előzményhez.
- Ha elkezded, a kártyát tedd **In progress**-be. A **Done**-ba nem kézzel kerül, hanem a PR merge-elésével (lásd lent).
- Egy kártya = egy ember (az Assignee). Más kártyáját ne vedd át egyeztetés nélkül.

## Ágak, commitok, pull requestek

- A `main` stabil: közvetlenül nem commitolunk és nem pusholunk rá.
- Minden feladat külön ágon: `feature/<név>-<feladat>` (pl. `feature/filip-ceg-regisztracio`).
- Kis PR, egy feladat = egy PR. A merge **squash merge**.
- **A PR leírása soha nem lehet üres, és mindig lezárja az issue-ját.** Üres leírású PR után az issue nyitva marad, a kártya nem kerül Done-ba, és a néző szerint a munka el sem készült (így járt a #115 és a #116).
- A `Closes #<szám>` a **leírásba** kerül (nem a címbe, nem commitüzenetbe), **külön sorba, issue-nként egy sor**: `Closes #89`, `Closes #90`. A `Closes #89, #90` forma csak az elsőt zárja le. Csak a `Closes`/`Fixes`/`Resolves` kulcsszó működik; a „lásd #89” vagy „#89” nem zár le semmit.
- Ha a PR egy issue-nak csak egy részét csinálja meg, írd: `Refs #<szám>` (nem zár le), és a leírásban mondd meg, mi maradt hátra.
- Ha a munkához tényleg nincs issue, írd: `Nincs issue: <indok>`. A **PR description** ellenőrzés (`.github/workflows/pr-body.yml`) pirosat ad, ha a leírásban nincs kitöltött `Closes`/`Refs` vagy `Nincs issue:` sor. Piros ellenőrzéssel ne merge-elj.
- A PR címe: `<típus>: <mit csinál> (US-<n>) – <név>`. Típus: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`. A user story és a név elhagyható, ha nincs. Példa: `feat: hibajegy állapotának váltása (US-13) – Sasa`. Ne az ág nevét használd címnek (`Feature/adrian hibajegyek` rossz).
- A PR leírását a `.github/pull_request_template.md` sablon adja: töltsd ki, ne töröld ki. Ügynök az API-n át nyitott PR-nél is ezt a formát használja.
- Ha valaki más gépéről vagy fiókjáról pusholsz, a PR címébe írd bele a saját neved, hogy a munka jó emberhez kerüljön (a statisztika ezt figyeli).
- Ha egy issue mégis nyitva maradt egy beolvasztott PR után, zárd le kézzel, és a lezáráskor írd megjegyzésbe a PR számát. A kártya és a PR párját írd be az `agile-viewer/data/links.json`-ba is, hogy a néző a beolvasztás napját mutassa késznek, ne a kézi lezárásét.

## Push és PR előtt (ügynököknek kötelező)

1. Futtasd a teszteket: `python manage.py test` (PYTHONUTF8 nélkül, lásd README: E-mail-megerősítés). Csak dokumentációs változtatásnál elhagyható. Ha modellt módosítottál: `python manage.py makemigrations --check`.
2. Nézd át a teljes diffet a cél ághoz képest: nincs-e benne titok (`.env`, jelszó, kulcs, token), oda nem illő fájl vagy véletlen változtatás.
3. Ellenőrizd a PR címét és leírását a fenti forma szerint: van `Closes #<szám>` minden lezárt issue-ra, soronként egy.
4. Mondd el a felhasználónak, mi kerül fel (ág, commitok, tesztek eredménye), és **csak a jóváhagyása után** pusholj vagy nyiss PR-t. Merge-elni csak kifejezett kérésre szabad.
5. Ne használj `--force` pusht közös ágon, és ne kapcsold ki a hookokat.

## Kód

- A kód és az azonosítók angolul, a felület magyarul (és szerbül, lásd README: Fordítás) íródik.
- Titkot soha ne commitolj.
- Ha egy változtatás a működést, a beállítást vagy egy felületet érinti, frissítsd a `README.md`-t is.
