# DrawingIQ

Reads a project's legend and P&ID drawing sets, recognises symbols, tags and
values, estimates quantities at each level, and writes a drawing-by-drawing
project document. See the blueprint for the full design.

## Status

**Steps 1–11 of the implementation plan are done:** foundations, ingest and register, the
text layer and vector primitives, the legend reader and rulebook editor, sheet extraction,
the viewer, review queue and a sheet's document section, the cross-sheet graph, the
project document, the Excel registers, a second round on connector pairing, then line numbers
carried through each sheet's pipe network.

| Works now | Next |
|---|---|
| Projects; upload of legend and drawing PDFs | Level dashboard: floor levels (1FL/2FL/3FL) and drill-down |
| Page probe, drawing number from each page's stamp, register coverage | Supply and return labels on the right parallel pipe |
| **Text read from vector strokes** via a project glyph dictionary (no OCR at decode time) | |
| Glyph shapes named by local OCR voting; engineer names the rest in the Glyphs tab | |
| Line numbers decoded and checked against the pack, per sheet | |
| Geometry: pipe lines, dashed lines, instrument bubbles, dots, polygons, junctions | |
| **Legend reader:** each symbol cropped with its name and a shape signature; code tables and brace groups | |
| **Rulebook tab:** pack vs legend row by row with crops, symbol gallery, open questions with drawing evidence, confirm | |
| **Sheet extraction:** instruments with tags and location, valves and fittings matched to legend symbols, valve tags linked, equipment tags, off-sheet references, valves joined to their pipes | |
| Evaluation of line numbers, instruments and valves against a hand-checked sheet | |
| **Sheet viewer:** deep zoom (tiles rendered from the PDF up to 600 dpi) with every item boxed | |
| **Review queue:** accept / correct / reject with keys, audit trail in `review_events`; counts and a DOCX section from accepted items | |

### Hosting: Vercel + this Mac

The web app runs on Vercel (https://drawingiq-blue.vercel.app); the backend, database and drawings
stay on this Mac, reached through a Cloudflare tunnel. The browser only talks to the Vercel site:
`next.config.ts` forwards `/api/*` to the backend (`API_ORIGIN`), so the sign-in cookie is the site's
own. The backend cannot run on Vercel itself (about 330 MB of libraries, jobs of minutes, and it needs
a lasting database and file storage).

```bash
cloudflared tunnel --url http://localhost:8000      # prints https://<name>.trycloudflare.com
scripts/deploy-vercel.sh https://<name>.trycloudflare.com
```

The site works only while this Mac is on and running the backend and the tunnel. A quick tunnel's
address changes when it restarts; deploy again with the new one (or use a named Cloudflare tunnel for a
fixed address). Large PDF uploads may exceed Vercel's request size: upload at http://localhost:3000.

### Sign-in

The app opens on a sign-in page (`/login`); every API route except `/health` and `/auth/*` needs a
session. Passwords are stored only as salted scrypt hashes. A session is a signed, HTTP-only,
SameSite=Lax cookie that lasts 12 hours (`DIQ_SESSION_HOURS`); changing a password ends that user's
sessions. Five wrong passwords in a minute from one address lock sign-in for that minute. Set
`DIQ_COOKIE_SECURE=true` when serving over HTTPS.

Create or reset a user (the password is read from `DIQ_NEW_PASSWORD`, or asked for; it is never
written to a file):

```bash
uv run python -m drawingiq.auth set-password someone@example.com
```

On a fresh install, `DIQ_ADMIN_EMAIL` and `DIQ_ADMIN_PASSWORD` create the first user at start-up when
there is none. `DIQ_AUTH_REQUIRED=false` turns sign-in off (the tests do this).

### AI model settings

**Settings → AI models** (`/settings`) stores an API key per provider, tests it, and sets the default
model the application calls: OpenAI, Google Gemini, Microsoft Copilot (through Azure OpenAI: Copilot
has no public model API, so give an Azure OpenAI endpoint and deployment), xAI Grok, Meta Muse Spark
(Meta Model API) and Anthropic Claude.

- Keys are encrypted at rest (Fernet). The encryption secret is `DIQ_SECRET_KEY` if set, otherwise
  `data/secret.key`, made on first use and readable by the owner only (in the git-ignored data
  folder; losing it means entering the keys again). The API never returns a key, only its last four
  characters.
- **Test connection** lists the models the key can use: no tokens spent, no drawing data sent.
- `drawingiq.ai.store.ask()` is the one call a pipeline step uses; it goes to the default model.
  **Sending drawing data is off by default** and refused until it is switched on in Settings, once the
  client has agreed. No pipeline step calls a model yet; **Try a prompt** sends text only.
- API: `GET /settings/ai`, `PUT /settings/ai/providers/{provider}`, `POST …/{provider}/test`,
  `PUT /settings/ai/default`, `PUT /settings/ai/policy`, `POST /settings/ai/try`.
- A provider's "contributor" models (the provider trains on what is sent, e.g. `muse-spark-1.3-contributor`)
  never receive drawing images, whatever the switch says.

**Pilot (`services/core/scripts/ai_pilot.py`).** 242 crops of the hand-checked sheet 700-02, scored
against the reference and the pipeline; dry run by default, `--run` sends, `--rescore` re-scores saved
answers. Muse Spark 1.3 (2026-11-15, about 9 min, 10 s per crop): connectors 32/32 (pipeline 32/32),
instrument tags 62/65 (63/65), line-number labels 59/72 (72/72: it reads the Roman class IV as "N"),
valve tags 48/73 (15 of the misses read a neighbouring valve's tag). Not a replacement for the pipeline;
a possible second opinion on connector direction and look-alike characters. The pilot also exposed a
pipeline bug, now fixed: valve tag text kept the stroke reader's zero for the spec letter D (`VB-0`,
`CS0`) although the parsed spec was repaired; tag text is now built from the repaired parts (375 tags
across the project; 700-02 valve tags 73/73).

### Line numbers through the pipe network (Step 11)

`pipeline/network.py`. Step 5 gave a line number only to the straight run a label lies along, so
most valves had none (13 of 102 on 700-02). Runs are now joined where they meet:

- **bends** (two runs end at one point at right angles), **straight breaks** (the line continues
  after a gap of up to 10 pt) and **symbols** (runs ending at the same valve or fitting: angle
  valves, reducers, strainers) carry a number on freely;
- **tees** carry a header's number down into an unlabelled branch; a branch with its own label
  keeps it. A number never climbs from a branch into the header: on 700-02 that carried one tank
  nozzle's number along the tank's top outline into every other nozzle;
- closed shapes made of pipe-like lines (outlines, boxes, tables) are not crossed, and a run two
  labels reach equally gets no number rather than a guess.

It runs at the end of extraction and on the saved extraction each time the graph is built (no
re-extraction needed), and writes the valves' line numbers to the database, except for valves an
engineer corrected. Each valve says how its number was found (`line_source`: label, bend, tee).

**Kaneka set:** valves with a line number **515 → 1,749** of 4,261; on 700-02 **13 → 53** of 102.
Checked by eye on 18 sampled valves on 700-02, drawing each spread line over the sheet: 16 clearly
right, 2 plausible, none wrong after the no-climbing rule (before it, 2 of 6 were wrong). In pairing,
a number that reached a connector through the network supports a pair but never rules one out;
connector matching is 80.9%. Valves still without a number mostly sit on networks no label reaches
(unlabelled small-bore and instrument connections) or are not joined to any pipe (12 on 700-02).

### Connector pairing, second round (Step 10)

The blueprint's Phase 2 gate asks for 95% of off-sheet connectors matched. The graph report now
measures it (`matching`: each connector to an uploaded drawing counted once) and the Network tab
shows it against the target. **On the Kaneka set it went from 70.0% to 80.5%** (843 of 1,047):

| Change | Why |
|---|---|
| Accept `PI0`, `MD`, `M0` for `PID` | the stroke reader reads D as 0 on some sheets (30 numbers on 200-02 alone) |
| The number need cover only 75% of the box | numbers written above or below a shorter box, or over the tip, were skipped |
| Pair by line number across a wrong label | both ends carry the line, one names a third drawing; reported as a warning |
| One connector standing for several | a box listing 600-08-1/-2/-3 beside its steam-trap tags on 200-02, one box per trap on 600-08 |
| Line number from the label beside the pipe | used only to support a pair: it is the neighbouring line's label about half the time |

**Four drawing errors found** (`connector_label_mismatch`, checked against the drawings): 100-02
sends RWR line 102012 to "700-02" but it arrives on 600-07-002; 700-04 (MSM1) names the MSM2
utility sheet 610-06 for line 606125, which continues on 600-06; 410-09 and 110-07 (MSM2) name
400-11 (MSM1) where the line continues on 410-11. The line-number pass stays inside one plant, as
MSM1 and MSM2 reuse line numbers. Pairs made across a wrong label, and shared ones, go to review.

**What is left (204 connectors):** 87 whose target sheet never names this drawing (mostly drawn on
one side only, as in 600-11 showing 9 boxes for 200-02 where 200-02 has 6); 70 whose target has
boxes for this drawing but fewer of them; 46 left over on both sides, mostly a direction not read
(51 connectors) or supply and return lines whose labels sit on each other's pipe on the process
sheet (100-05: one number on both RW and RWR). The last needs line labels joined to the right pipe
in extraction, so 95% is not reached yet.

### Excel registers (Step 9)

`pipeline/registers.py`, written with the project document; downloaded from
`GET /projects/{id}/registers.xlsx` (**Registers .xlsx** on the project page). One workbook:

| Sheet | One row per |
|---|---|
| Line list | line number and plant: fluid and meaning, size, material, class, insulation, originating drawing, drawings it is on, label differences |
| Equipment | tag and drawing, with how many labels it has there |
| Instruments | instrument: letters, ISA function, loop, location, confidence |
| Valves | valve: tag, size, spec code and meaning, symbol, CSO/CSC, line number |
| IO estimate | instrument with a DCS signal estimated from its function (transmitter AI, control valve AO, on/off valve DO, switch DI, TE RTD) |
| Take-off | level (project, plant, series, sheet): accepted, pending and total for each kind |
| Interfaces | off-sheet connector: direction, other drawing, fluid, line, paired or not |
| QA log | finding, warnings first |

Unlike the document, the registers list every item not rejected in review, with a **Review**
column (accepted / pending) to filter on, so they can be worked through. Headers are frozen and
filtered. Equipment is counted by tag per drawing everywhere (a tank labelled twice is one tank),
so the register and the take-off agree.

**Kaneka set:** 1,281 lines, 463 equipment tags (138 accepted), 2,036 instruments (1,544
accepted), 4,261 valves (3,679 accepted), 697 estimated I/O points (DO 340, AI 137, AO 97, DI 92,
RTD 31), 1,382 interfaces, 888 findings; 0.4 MB. No I/O hexagons were found on these drawings, so the
I/O list is an estimate and says so.

### The project document (Step 8)

`pipeline/project_doc.py`, run by **Write the document** (`POST /projects/{id}/document`), downloaded
as Word (`GET /projects/{id}/document.docx`). It follows the blueprint's structure:

1. **Project overview:** sheets and series, register coverage (uploaded / missing / not in the
   register), unit series with their counts, utility systems.
2. **Legend and conventions:** line-number and drawing-number formats, every code table with the
   codes still undefined, the gaps the legend leaves open.
3. **One chapter per series** (100 MSM1, 110 MSM2, 200 ...), named from the sheet titles, or the
   pack's series name when titles disagree (600: Utility), with how it connects to other drawings.
4. **One section per drawing**, always in the same shape: what it shows and what it receives and
   sends (from paired connectors), a picture of the sheet, equipment, lines, each control loop in
   one sentence (`PIC-1711 (DCS) controls pressure through PV-1711, measured by PT-1711`), safety
   devices (relief and safety valves, rupture disks, trip switches, car-sealed valves), interfaces
   with other drawings, quantities, and open items.
5. **Cross-sheet views:** utility consumers per header, lines that run across sheets, loop index.
6. **Appendices:** take-off by level (project, plant, series, sheet), valve list, equipment list,
   instrument index, line list, QA log.

Text comes from templates filled with facts, not from a language model (drawings are not sent to one
until the client agrees), so every tag and number traces to a sheet. Tables use accepted items only;
every total also shows what still waits for review (`3679 (+582)`). Fluids are named only when
they are codes in the rulebook (a stray letter read next to a connector is left out). Equipment
types and valve specs read "not defined" until an engineer defines the prefixes and codes in
the Rulebook tab. A safety statement opens the document.

**Kaneka set:** 75 drawings in 13 chapters, about 15 s, 3.1 MB with a picture of every sheet; 333
tables. Not done yet: notes written on the drawings, relief-valve set points, floor levels (1FL/2FL),
and PDF output.

### The cross-sheet graph (Step 7)

`pipeline/graph.py`, run by **Build the graph** (`POST /projects/{id}/graph`), shown in the **Network** tab.

- **Connectors.** An off-sheet connector is a box around the other drawing's number with a square
  end and a pointed tip. A box counts only when a stroke closes its square end, so a number written
  between two stacked boxes goes to its own box. The tip is the other end, starting where the box
  lines end (a flow arrow on the pipe is not a tip). The pipe is the line meeting the box on its
  centre line, preferring one with a line number, then the longer (a short leader to a steam-trap
  tag is not the pipe). Pipe at the tip: flow comes **in** from the other drawing; at the square
  end: it goes **out**. The rotated `K` read as `<` is accepted.
- **Pairing.** Connectors between two uploaded sheets are paired best-first on the same line number,
  the same fluid and opposite directions; a last one each side pairs by elimination. Pairs become
  `continues_to` edges from the upstream connector; connectors are `Connector` nodes.
- **Plants.** MSM2 drawings (the register's alternate numbering: 110, 210, ... 710) reuse MSM1's line
  numbers, so lines are kept per plant. A reference to an MSM2 utility sheet (610) that is not
  uploaded stays a broken link and names the uploaded 600 sheet with the same title.
- **Loops** group instruments by variable and loop number. Only flow, temperature, pressure and level
  loops are checked for a controller and a final element; on/off valves (UV, XV, HV, BV) and DCS
  blocks (UYC) are not.
- **QA findings:** a different fluid under one line number (warning), size or material changing
  along a line (info: usually a reducer or spec break), incomplete loops, connectors without a
  partner, links to drawings not uploaded, codes the legend does not define.
- **Tracing** a line lists its sheets in flow order from the connector pairs carrying it.

**Result on the 75 Kaneka drawing sheets** (about 15 s, before Step 10): 1,382 connectors, direction read on 1,348.
On 700-02 all 32 connectors are found with a direction, checked against the drawing; in a random
sample of 24 across the project, every direction read was right. 330 connectors are paired;
283 have no partner (mostly where the partner box on the other sheet was not found, or parallel
supply and return lines whose line numbers sit on the neighbouring pipe), and 439 point to drawings
not uploaded (295 of them MSM2 utility sheets). 1,281 lines (690 MSM1, 591 MSM2), 284 on more than
one sheet. 50 loops to check, 32 complete.

Not done yet: tracing line numbers through tees inside a sheet (so more valves get their line);
pairing still misses connectors whose partner box was not read.

### Review and the sheet's section (Step 6)

Items are written as graph nodes with a review state. Confident ones are accepted automatically:
a close legend match with its tag, a stroke-read instrument tag with a loop number, a line number
that passes every legend check with nothing repaired. The rest wait in the sheet's review queue.
Correcting an instrument tag also updates its letters and loop. Re-running extraction keeps every
reviewed item and does not add it again. Counts and the document section use accepted items only,
and the section states how many items are still waiting.

**700-02 end to end:** 326 items; 62 waited for review. Reviewed from crops: 59 accepted, one tag
corrected (`T-1711` → `TI-1711`), and later all 15 "Connection box" fittings rejected (they are
off-sheet connector arrowheads; extraction now drops fittings on a connector). Also corrected
`T-XXXX` → `XT-XXXX`. The section lists 52 process lines, 65 instruments, 102 valves by size and spec,
28 fittings and 3 equipment items, and the 8 drawings it continues on.
Instrument functions follow ISA-5.1 letters; RO, RD, RV, SV and PCV are named as devices.

### How symbols and tags are found (Step 5)

- **Valves and fittings.** CAD symbols are blocks: their strokes are plotted as consecutive, touching
  paths. A drawing is cut into such blocks (text strokes left out) and each block is compared with
  every legend symbol's core (the symbol without its pipe stubs), in all four rotations, mirrored
  or not, by Hausdorff distance on sampled points. Blocks that join two symbols are split into runs
  of consecutive paths; a junction dot or a stem is trimmed off before comparing. Composite symbols
  (a gauge with its root valve) also report the valves inside them.
- **Valve tags** (`1"-VB-D`, `3"-VB-D-CSO`, `VC-D-T-1711`) go to the nearest valve. A tag with no
  matched valve beside it, next to an unexplained valve-sized drawing, marks a valve drawn unlike
  the legend: Kaneka draws check valves as a Z, the legend as a hatched arrow. These are flagged
  "symbol not in legend" for review.
- **Instruments** are bubbles: round frames found as circles or around tag text, tested by casting
  rays for the frame, then classed as local (circle), panel (circle with a bar), DCS (circle in a
  square) or I/O (hexagon). The tag is the letters in the top half and the loop number in the
  bottom half. When the glyph dictionary cannot read the letters (`UYC` on DCS bubbles), the bubble
  alone is read by OCR and marked as such. Pump casings and motors have no tag inside and are skipped.
- **Links.** Valves are joined to the pipe pieces they sit between; straight runs and in-line valves
  carry a line-number label along. Tees and bends stop the run (the network is step 7).
- Every item is written as a graph node with its box, source, confidence and a review state
  (`auto` at 0.9 and above, otherwise `needs_review`) for the review queue.

**Result on 700-02**, against a reference built by checking every detection by eye and scanning the
sheet for misses (`data/gold/700-02.json`):

| Measure | Result |
|---|---|
| Line numbers | 52 / 52, labels 59 / 59 exact |
| Instruments found | 65 / 65, no false ones; tags exact 64 / 65 (`XT-XXXX` read as `T-XXXX`) |
| Valves found | 102 / 102, no false ones (5 drawn-unlike-legend check valves found from their tags) |
| First pass before tuning, for comparison | 53 instruments, 45 valves |

Because the reference was built from this output plus a scan, a symbol missed by both would not show.

**Across all 75 drawing sheets** (about 10 s a sheet, 12 min in all): 2,036 instruments, 4,261 valves,
2,351 fittings, 876 equipment tags, 992 off-sheet references. Only 700-02 has a full reference; the
checks available elsewhere:

| Check | Result |
|---|---|
| Valve tags that found their valve | 2,590 / 2,635 (98.3%) |
| 10 pt bubble circles read as an instrument (the rest are mostly pump casings) | 220 / 238 (92%) |
| 710-05 by eye: untagged valves that are real valves | 53 / 53 |
| 710-05: instruments found; of those with no loop number (a few are correct, e.g. VSM) | 78; 6 |

Known weak spots: "Connection Box" matches off-sheet connector arrowheads (fittings are not yet
scored); a valve whose last side is drawn much later than the rest is missed; only 13 of 102
valves on 700-02 got a line number here, because line numbers are carried along straight runs
only (Step 11 carries them through the network: 53 of 102). Valve types come from the tag (`VB`, `VC`, ...); name them in
the Rulebook's `valve_spec` table and re-run.

### How drawing text is read (Step 3)

The Kaneka sheets have no text layer: AutoCAD plotted every character as strokes.
Each character is one path (sometimes two), in reading order, so the app:

1. groups paths into text runs (horizontal or rotated) and characters,
2. normalises each character to its run's cap height,
3. clusters identical shapes across the project into a **glyph dictionary**,
4. names each shape once by OCR voting on clean re-renders (RapidOCR, local),
5. decodes every sheet by dictionary lookup. Near-identical variants (the PDF snaps
   small text to a 0.12 pt grid) take the nearest label only when unambiguous;
   `0`/`D`-type ties are settled by neighbouring characters and marked low confidence.

**Result on 700-02**, scored against a reference checked by eye (`data/gold/700-02.json`):

| Measure | Result |
|---|---|
| Line numbers recovered | 52 / 52 (100%) |
| Line-number labels exactly right | 59 / 59 (100%), 0 wrong |
| Roman temperature class (III vs IV) | 100% |
| Full-page OCR on the same sheet, for comparison | 44 found, Roman class wrong on 15 |

**Across all 76 Kaneka sheets:** 1,793 line-number labels decoded, 1,735 (96.8%) pass the
legend checks; 97.8% of glyphs in text are named automatically; ~270 rarer shapes are
left for the engineer in the Glyphs tab. Building the dictionary takes ~4 min; re-reading
after label edits ~4 min. Coded fields that miss the legend are repaired only when one
look-alike swap gives a legend code (`09` → `D9`), and the repair is shown as flagged.

### How the legend is read (Step 4)

Legend text mixes upper and lower case in the plotter font, so it is read by local OCR on a
250 dpi render, cut into overlapping tiles (a line touching an inner tile edge is dropped;
the neighbouring tile holds it whole). Code rows are then read again one crop per row.
Look-alike slips of the font (`Mcin` → `Main`, `Retum` → `Return`, `1o0` → `100`) are
repaired only when exactly one swap gives a known word, preferring the pack's own terms.
Serif Roman numerals (Ⅰ–Ⅳ), which OCR misses, are read from the strokes: count the stems,
find the V.

Layout: text lines become code entries (`CODE : meaning`), codes or descriptions. Drawing
paths that touch form one symbol; each symbol goes to the nearest description on its
right. Drawings joined to a frame, crossing several rows or ending at their label are leader
lines or title-block cells, not symbols. A curved brace before a word names a group of codes.

**Result on the Kaneka legend sheet** (about 40 s):

| | |
|---|---|
| Symbols found with their names | 77 (piping 44, sensor & valve 18, instrument 12, supply boundary 3) |
| Pack symbol names found on the sheet | 65 / 65 |
| Code tables / codes read | 7 / 90, including the 27-code "Process" fluid group |
| Codes that match the hand-made pack | 72 of 102 pack rows; none disagree |
| Left for the engineer | 27 process fluids with no meaning anywhere; 3 annotation codes the pack missed |

The rulebook also lists codes the drawings use that the legend never defines, with counts
and sheets: 20 valve specs (`VB-D` ×1,496), equipment tag prefixes (`P`, `T`, `R` …) and
line-number codes (`CL`, `WR`, `S` …). Defining one there updates the pack, and the
line-number checks use it on the next re-read. Any change to a rule reopens a confirmed pack.

Results from Steps 1–2 on the Kaneka set (8 PDFs, 77 pages): every drawing page is
identified; 74 of 103 registered drawings are present; 29 are missing, including CPG
700-01/05/07/09 and the whole MSM2 utility series 610; 100-08 is uploaded but is not
in the register.

## Layout

```
services/core/        Python: FastAPI API, Arq worker, pipeline (one package: drawingiq)
  src/drawingiq/
    api/              HTTP routes and schemas
    pipeline/         pure functions: probe, register, drawing_no, line_number,
                      glyphs (stroke text), glyph_label (OCR voting), text_layer, geometry,
                      legend_text + legend (legend sheets), rulebook (pack vs legend, gaps),
                      graph (connectors across sheets, lines per plant, loops, QA),
                      project_doc (the project document), registers (Excel registers)
    evaluate.py       score line-number recovery against a reference sheet
    packs/kaneka/     legend.json: the Kaneka legend as data
    worker/           jobs (inline or Arq), one job per sheet
    models.py         projects, files, sheets, register, nodes/edges with provenance
  migrations/         Alembic
apps/web/             Next.js app (projects, upload, sheets, coverage, glyphs, rulebook)
docker-compose.yml    Postgres+pgvector, Redis, MinIO, api, worker, web
```

## Run locally (no Docker)

This uses SQLite, local file storage, and runs jobs inside the API process.

```bash
cd services/core && uv sync && uv run alembic upgrade head
uv run uvicorn drawingiq.api.main:app --port 8000 --reload
```

```bash
cd apps/web && pnpm install && pnpm dev
```

Open http://localhost:3000, create a project, upload the legend PDF with the
role "Legend / register", then upload the drawing sets.

## Run with Docker

```bash
docker compose up --build
```

This runs Postgres, Redis, MinIO, the API on :8000, the worker and the web app on :3000.

## Tests

```bash
cd services/core && uv run pytest
```

The end-to-end test on the real drawings reads them from outside the repo:

```bash
cd services/core && DIQ_SAMPLE_DIR=~/Documents/legends uv run pytest tests/test_kaneka_sample.py -s
```

Score line numbers, instruments and valves on the reference sheet (builds `data/glyphs.json` and
`data/legend_symbols.json` on first run, ~4 min):

```bash
cd services/core && uv run python -m drawingiq.evaluate --pdf-dir ~/Documents/legends --gold data/gold/700-02.json
```

Client drawings and reference data are never committed: `.gitignore` excludes `*.pdf` and `data/`.
