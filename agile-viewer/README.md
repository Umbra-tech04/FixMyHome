# FixMyHome agile viewer

A FixMyHome csapat (5 fő, Django) agilis előzményeinek nézegetője: Trello-táblák (Sprint 1–3), git-napló, pull requestek, és a migráció után az élő GitHub Project.
Az eredmény egyetlen önálló HTML-oldal: `dist/index.html`.

*EN: A viewer for the team's agile history. Trello boards for sprints 1–3, then the live GitHub Project. Output: one self-contained page, `dist/index.html`.*

## Szkriptek / Scripts

| Fájl | Mit csinál | Hálózat |
|---|---|---|
| `build.js` | Beolvassa a `data/` mappát, normalizál (`lib/normalize.js`), és megírja a `dist/index.html`-t és a `data/links.suggested.json`-t. Ha van `data/github-project.json`, összefésüli vele (`lib/github-merge.js`). Önellenőrzésekkel fut; hiba esetén nem 0 kóddal lép ki. | nincs |
| `build.js --fixture` | Offline próba: a `data/fixtures/github-project.sample.json` mintával fésül, és a `dist/index.fixture.html`-t írja. Ezt **ne** commitold. | nincs |
| `migrate-to-github.js` | Alapból szárazfuttatás (dry run): kiírja a GitHub issue-k és a Project (v2) tervét. `--apply` esetén végrehajtja `gh` hívásokkal. Kapcsolók: `--only-sprint 3`, `--limit N` (legfeljebb N új issue, óvatos első éles futáshoz), `--pace-ms` (szünet a módosító hívások között, alap 1000), `--owner`, `--repo`, `--title`. Idempotens és folytatható: a `trello:<shortLink>` jelölőket egyszer olvassa be (`gh issue list --label trello-import`), a meglévő issue-t nem hozza létre újra, hanem lezárja (ha a kártya kész), hozzáadja a projekthez és beállítja a mezőit. A `--resync-existing` már nem csinál semmit (ez lett az alapviselkedés). A `gh project link` csak megpróbálja (másik tulajdonos repójához a GitHub elutasíthatja), hiba esetén figyelmeztet és folytatja. | csak `--apply`-jal |
| `sync-github.js` | Letölti a GitHub Project összes elemét (Status, Sprint, Estimate, Owner, User story), az issue-k idővonalát (státuszváltás, lezárás, újranyitás, PR-kapcsolat) és a beolvasztott PR-eket. Kimenet: `data/github-project.json`, `data/github-prs.json`. `--dry-run`: csak kiírja a GraphQL lekérdezéseket. `--repo-only`: a projekt helyett a repó issue-it olvassa (a workflow beépített tokenjével is megy): állapot = nyitott/lezárt, sprint a `sprint-N` címkéből, Folyamatban oszlop nincs. Ha a projekt nem olvasható, magától erre vált. | igen (`gh auth login`) |
| `update.ps1` | Egy parancsos frissítés: `sync-github.js`, majd `build.js`. `-SkipSync`: csak újraépít. | igen |

*EN: `build.js` needs no network. `migrate-to-github.js` only touches GitHub with `--apply`. `sync-github.js` needs `gh auth login`. `update.ps1` runs sync, then build.*

## Hogyan mozgatja a csapat a kártyákat / How the team moves cards

A migráció után a kártyák helye a **GitHub Project „FixMyHome Agile”** (tulajdonos: `filipkovac24`, repó: `Umbra-tech04/FixMyHome`).
A Trello csak az 1–3. sprint előzménye; ott már ne mozgassatok kártyát.

- Board nézet, oszlopok a **Status** szerint: Backlog → Todo → In progress → Done. A kártyát húzd a következő oszlopba.
- Ha elkezded: **In progress**. Ha kész: **Done**, vagy zárd le a PR-rel (lásd lent).
- Felelős: az issue **Assignee**-je. Ha nincs, az **Owner** mező; ha az sincs, „Csapat”.
- Becslés: az **Estimate** mező, órában. Sprint: a **Sprint** mező (iteráció).
- Új feladat: új issue a repóban. Az „Auto-add” automatizmus felteszi a boardra; állítsd be a Sprint és az Estimate mezőt.

*EN: Move cards on the GitHub Project board (columns by Status). Owner = assignee, else the Owner field. Hours = Estimate. New issues are added automatically.*

### PR-ből lezárás / Closing a card from a PR

A PR leírásába írd: `Closes #58` (vagy `Fixes #58`), ahol `#58` a kártya issue-száma. A számot a nézőben, a kártya részleteinél találod. Beolvasztáskor a GitHub lezárja az issue-t, a kártya Done-ba kerül, a néző pedig automatikusan összekapcsolja a PR-t a kártyával.

## Automatizmusok / Automations (egyszer kell beállítani, a böngészőben)

A Project → ⋯ → **Workflows**:

- **Auto-add to project**: repó `Umbra-tech04/FixMyHome`, szűrő `is:issue,pr`
- **Item added to project** → Status: Todo
- **Item closed** → Status: Done
- **Pull request merged** → Status: Done
- **Item reopened** → Status: In progress
- **Auto-archive items**: nem kötelező

A board nézetet (Board, csoportosítás Status szerint) is a felületen kell létrehozni, mert sem a `gh`, sem az API nem tud nézetet készíteni. A `migrate-to-github.js` a végén kiírja ezeket a lépéseket.

*EN: Views and workflows can't be created through gh or the API. Turn them on in the project's Workflows page; the migration script prints the steps.*

## A néző frissítése / Refreshing the viewer

```powershell
cd agile-viewer
powershell -ExecutionPolicy Bypass -File .\update.ps1
```

Ez csak a helyi `dist/index.html`-t frissíti. Hálózat nélkül: `node build.js` (vagy `update.ps1 -SkipSync`) a meglévő `data/` fájlokból épít.

*EN: update.ps1 refreshes the local dist/index.html only.*

### GitHub Pages (automatikus)

A `.github/workflows/agile-viewer.yml` háromóránként, minden `agile-viewer/`-t érintő `main`-push után és kézzel (Actions → Agile viewer → Run workflow) lefut: `sync-github.js`, `build.js`, majd kiteszi az oldalt a GitHub Pagesre: **https://umbra-tech04.github.io/FixMyHome/**.

Egyszeri beállítás, ezt csak a repó tulajdonosa (Umbra-tech04) tudja megcsinálni:

1. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
2. Saját token: **GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token (classic)**, csak a **`read:project`** jogosultsággal (a projekt nyilvános, ez elég). Lejárat: pl. a félév végéig.
3. **Repó → Settings → Secrets and variables → Actions → New repository secret**, a neve `PROJECT_TOKEN`, az értéke a token.
4. **Actions → Agile viewer → Run workflow.** Pár perc múlva él az oldal.

**Amíg a Pages nincs bekapcsolva**, a kiadás (deploy) kimarad, de a futás zöld marad (egy megjegyzés jelzi). Az elkészült oldal ilyenkor is letölthető: Actions → a futás → **Artifacts → agile-viewer**, és böngészőben megnyitható.

`PROJECT_TOKEN` nélkül a workflow a beépített tokennel a repó issue-it és PR-jeit olvassa (`sync-github.js --repo-only`): a lezárt issue Kész, a sprint a `sprint-N` címkéből jön, de a Folyamatban oszlopot és a státuszmozgatásokat csak a token mutatja. Ha a szinkron mégis hibázik, a commitolt pillanatképből épít. Az oldal nyilvános: a Trello-kártyák szövege és a csapattagok nevei bárki számára láthatók. (A Trello-exportokból a kártyák e-mail-címei és a fiókadatok ki vannak szedve; új exportnál ezt ismételd meg.)

Pull requestnél a workflow csak épít (token és kiadás nélkül), így a hibás build még merge előtt kiderül. Nyilvános repóban a GitHub 60 nap tevékenység nélkül kikapcsolja az ütemezett futást; ilyenkor az Actions fülön újra lehet engedélyezni.

*EN: The workflow syncs, builds and deploys to GitHub Pages every 3 hours. One-time owner setup: Pages source "GitHub Actions" plus a `PROJECT_TOKEN` secret (classic PAT, `read:project` only). The page is public. Until Pages is on, the deploy is skipped (the run stays green) and the page is downloadable as the run's `agile-viewer` artifact. Without the token the repo's issues and PRs are read with the built-in token (open/closed only).*

### A tábla / The board

Trello-szerű tábla: oszlopok (Teendő, Folyamatban, Kész, Kihagyva), a kártyán színes user story címke, becslés, kapcsolt PR-ek, issue-szám és a felelős monogramja. A kész kártyán zöld jelvény mutatja, mikor lett kész, és ha mérhető, az átfutási időt; a Kész oszlop a legutóbb elkészülttel kezdődik, alján a medián átfutás. Egy sprint kiválasztásakor a tábla fölött összesítő: lezárt sprintnél a lezárás napja, kész kártyák és órák, beolvasztott PR-ek, medián átfutás, az utolsó kész kártya napja, emberenkénti kész órák és ami nem készült el; folyamatban lévőnél a hátralévő napok.

*EN: Trello-style board. Done cards show when they were finished and their cycle time. Picking a sprint shows a summary on top: when it closed, cards/hours done, PRs merged, median cycle time, hours per person, and what was left over.*

## Javítások kézzel / Manual corrections

| Mit | Hol |
|---|---|
| Kártya ↔ PR kapcsolatok | `data/links.json`: `{ "<cardShortLink>": [prSzámok] }`. Felülírja a heurisztikát az adott kártyára. A heurisztika javaslata: `data/links.suggested.json`. GitHub-on a `Closes #N` magától kapcsol. Kézzel lezárt issue-nál a kész időpont az itt megadott (utolsó) PR beolvasztása, nem a kézi lezárás. |
| PR jóváírása | `data/credits.json`: `{ "15": "Adrian" }` (PR-szám → név vagy nevek tömbje). |
| Sprintek dátumai | `data/sprints.json`: `start`, `end` (zárt intervallum, Europe/Belgrade). A `"provisional": true` jelzi, hogy a dátum még nem végleges (az oldal kiírja). Új sprint: új sor és egy `data/trello-sprint<id>.json`, ha van Trello-export. |
| Önellenőrzések | `build.js`, `BOARD_CHECKS` (táblánként a kártyaszámok). |

*EN: Links → data/links.json. PR credit → data/credits.json. Sprint dates → data/sprints.json (`provisional` shows a note on the page). Self-check numbers → BOARD_CHECKS in build.js.*

## Szabályok röviden / Rules in brief

- A felelős mindig a Trello-lista gazdája (GitHubon: az assignee), nem az, aki a kártyát mozgatta.
- A tulajdonos nélküli listák (pl. „TO FIX FROM S2”) kártyái a „Csapat” (EN: Team) hibajegyei, állapotuk Todo.
- A 📊 Terhelés kártya a tervezett kapacitás, nem feladat. Az archivált feladatok kihagyottak (descoped).
- Az importált, Trellóban már kész kártyák megtartják a Trello szerinti kész időpontot (az import maga is lezárja őket, de az nem számít). Kivétel, ha GitHubon újranyitották.
- A folyamatban lévő sprint burndownja a mai napig (vagy a sprint végéig, ha az korábbi) tart; az ideális vonal a teljes sprintet lefedi.
