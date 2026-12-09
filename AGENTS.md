# Szabályok AI-ügynököknek (és embereknek)

Ezek a szabályok minden kódoló ügynökre vonatkoznak (Claude Code, Codex stb.) és a csapattagokra is. A projekt leírása, az indítás és a tesztek a `README.md`-ben vannak.

## Feladatok: a GitHub Project a tábla

- A 3. sprinttől a feladatok a **[FixMyHome Agile](https://github.com/users/filipkovac24/projects/1)** GitHub Projectben vannak. Minden kártya egy issue ebben a repóban. Trellót már nem használunk; az 1–2. sprint kártyái is be vannak importálva (címke: `trello-import`).
- Munka előtt keresd meg a feladat issue-ját. Ha nincs, hozz létre egyet, és tedd be a projektbe (az issue oldalsávja → **Projects → FixMyHome Agile**), Sprint és Estimate mezővel.
- Ha elkezded, a kártyát tedd **In progress**-be. A **Done**-ba nem kézzel kerül, hanem a PR merge-elésével (lásd lent).
- Egy kártya = egy ember (az Assignee). Más kártyáját ne vedd át egyeztetés nélkül.

## Ágak, commitok, pull requestek

- A `main` stabil: közvetlenül nem commitolunk és nem pusholunk rá.
- Minden feladat külön ágon: `feature/<név>-<feladat>` (pl. `feature/filip-ceg-regisztracio`).
- Kis PR, egy feladat = egy PR. A merge **squash merge**.
- **A PR leírásában mindig hivatkozz az issue-ra:** `Closes #<szám>` (több issue esetén soronként egy). Merge-kor a GitHub lezárja az issue-t, és a kártya magától a Done-ba kerül.
- A PR címe röviden mondja meg, mit csinál; ha van, írd bele a user storyt (pl. `feat: értékelés írása csillagokkal (US-3)`).
- Ha valaki más gépéről vagy fiókjáról pusholsz, a PR címébe vagy leírásába írd bele a saját neved, hogy a munka jó emberhez kerüljön (a statisztika ezt figyeli).

## Push és PR előtt (ügynököknek kötelező)

1. Futtasd a teszteket: `python manage.py test` (PYTHONUTF8 nélkül, lásd README: E-mail-megerősítés). Csak dokumentációs változtatásnál elhagyható. Ha modellt módosítottál: `python manage.py makemigrations --check`.
2. Nézd át a teljes diffet a cél ághoz képest: nincs-e benne titok (`.env`, jelszó, kulcs, token), oda nem illő fájl vagy véletlen változtatás.
3. Mondd el a felhasználónak, mi kerül fel (ág, commitok, tesztek eredménye), és **csak a jóváhagyása után** pusholj vagy nyiss PR-t. Merge-elni csak kifejezett kérésre szabad.
4. Ne használj `--force` pusht közös ágon, és ne kapcsold ki a hookokat.

## Kód

- A kód és az azonosítók angolul, a felület magyarul (és szerbül, lásd README: Fordítás) íródik.
- Titkot soha ne commitolj.
- Ha egy változtatás a működést, a beállítást vagy egy felületet érinti, frissítsd a `README.md`-t is.
