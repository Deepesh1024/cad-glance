# CADGlance

**Try it: [cadglance.vercel.app](https://cadglance.vercel.app)** (no sign-up; open a sample or drop in your own files)

CADGlance is an open-source RFQ workspace for machine shops. You give it a customer's STEP model, their PDF drawing, or both. It reads the drawing with a 4B vision model trained on machining drawings, measures the model with OpenCascade, checks the two against each other and builds a quote. Each line of the quote is tied to the faces it machines, so you can hover "Drill 2× Ø10 THRU" and see those two holes light up on the part.

![Hovering a routing line in the quote lights up the faces it machines](docs/screenshots/quote-hover.png)

## What it does

- **Measures the 3D model.** STEP files are read as B-rep. Holes are grouped by axis and size, with depth, through or blind, counterbore, countersink and bolt circle. Turned parts get their diameter profile, grooves and cross holes, and milled pockets get depth and volume. On the 8 sample parts every one of these matches the generator's answer key exactly (`tests/`). STL files give the envelope, volume and area only.
- **Reads the drawing.** It reads the title block, dimensions, callouts, hole table, stock size and shaft profile, one question at a time. When the PDF has text, every value is checked against the sheet. You can edit any answer, and your edits are kept.
- **Builds 3D from a drawing alone.** Shafts are rebuilt exactly from the profile. Blocks and flanges get their size and every hole group, but hole positions are only laid out because positions aren't read.
- **Cross-checks drawing and model.** Size comes from the model; thread, fit and tolerance come from the drawing. Every disagreement is listed with the faces involved. On the samples this catches real misreads by the model: an M6x1.6 callout where the tap drill fits M6x1, an "M10" that is a plain Ø10 hole, a stock height of 77 where the part is 30 thick.
- **Quotes, mapped to the part.** It builds the routing with setup and cycle time, material, outside processing and quantity breaks. Each line's cost is spread over the faces it touches, and "Colour by cost" shows where the money goes. Quotes are saved as versions and print to PDF.
- **Reads the RFQ email.** It picks up quantities, material, treatments, delivery, documents and incoterm, and flags where the email and the drawing disagree (for example, stainless steel asked for while the drawing says C45E).
- **Remembers.** RFQs, parts, quote versions and every correction live in one SQLite file. Fields you correct often are flagged on new parts. Similar earlier parts are shown with their differences. Feedback can be turned into a pre-filled GitHub issue, which you review and submit yourself; nothing is posted for you.

Rates, setup times and material prices are **example values** (`cadglance/shop.py`), not market prices. Put in your own on the Shop rates page before you trust a number.

## Screenshots

| | |
| --- | --- |
| ![Cross-check of drawing against model](docs/screenshots/cross-check.png) | ![Part coloured by the cost of each feature](docs/screenshots/cost.png) |
| **Cross-check.** The reading said M6x1.6, M10 and a 77 mm stock height; the model says M6x1, a plain Ø10 and 30 mm. Each disagreement is listed and coloured on the part. | **Colour by cost.** Every feature is shaded by what it costs at the chosen quantity, next to the routing and the quantity breaks. |
| ![Shaft rebuilt in 3D from its drawing](docs/screenshots/rebuilt-from-drawing.png) | ![The model's reading of the drawing, checked against the PDF text](docs/screenshots/reading.png) |
| **2D to 3D.** Opened as a drawing only, the shaft is rebuilt from the profile the model read, then quoted from that model. | **Reading.** Each answer is checked against the PDF's own text; green dots are values found on the sheet. Any answer can be edited or re-read. |

![Start page with the sample parts](docs/screenshots/home.png)

## Run it locally

You need Python 3.10+ and Node 20+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd web && npm install && npm run build && cd ..
uvicorn api.app:app --port 8000
```

Open `http://127.0.0.1:8000`. The workspace is stored in `./workspace_data`.

For front-end work, run `npm run dev` in `web/`, which serves on port 5173 and proxies `/api` to port 8000.

### Who reads the drawings

| `CADGLANCE_READER` | Reader |
| --- | --- |
| `space` (default) | The free hosted demo of the model on Hugging Face. Drawings leave your machine, so use it only for drawings you may share. |
| `vllm:http://127.0.0.1:8001` | Your own GPU (see below). Nothing leaves your network. |
| `none` | No reader. The samples still open with their recorded readings, and 3D-only parts work. |

To run the model yourself:

```bash
vllm serve deep1024/dimbench-rfq-qwen3-vl-4b-grpo --host 127.0.0.1 --port 8001 --max-model-len 8192
```

Other settings: `CADGLANCE_DATA` (where the workspace is stored), `CADGLANCE_ISSUES` (the repo that feedback issues open on, by default `Deepesh1024/cad-glance`) and `CADGLANCE_HOSTED=1` (public demo mode: each browser gets its own temporary workspace, deleted after 6 hours).

### Hosted demo

[cadglance.vercel.app](https://cadglance.vercel.app) runs the web app on Vercel and this API inside the model's Hugging Face Space; see [deploy/README.md](deploy/README.md). The `Dockerfile` builds the same thing as one container (port 7860, `CADGLANCE_HOSTED=1`, `CADGLANCE_READER=space`) for any Docker host.

## Samples

`samples/` holds 8 parts: 3 milled blocks, 3 turned shafts and 2 flanges. Each has a STEP model, an STL, a vector PDF drawing and an answer key, all generated together by the DimBench-RFQ generator (`tools/make_samples.py`). Each also has `reading.json`, the real model's reading of the drawing, made through the hosted demo (`tools/read_samples.py`). Its mistakes are left in on purpose so the cross-check has something to find.

## Tests

```bash
pip install pytest && pytest -q
```

The tests check the 3D measurements against the answer keys, rebuild from drawings, the cross-check, the face mapping of quote lines, RFQ parsing, the API end to end and that hosted workspaces can't see each other.

## The original drawing reader

`server.py` and `index.html` are the first version: a single page that reads one drawing and shows a quick estimate. It still works.

```bash
python server.py   # http://127.0.0.1:7860, reads through vLLM on port 8001
```

When a PDF has text, each value the model returns gets a status:

| Status | Meaning |
| --- | --- |
| `confirmed` / `on sheet` | Printed on the sheet |
| `corrected` | Replaced by the sheet's string |
| `ambiguous` | Several close strings on the sheet |
| `unverified` | Not found on the sheet |
| `not printed` | May be derived or converted |
| `possibly missed` | On the sheet, not in the answer |

On clean CAD PDFs this check changed accuracy by under one point (the trained 4B went from 87.7% to 88.2% on real set 1 and stayed at 66.7% on set 2), because the model rarely misreads printed strings. It is a safety net that shows which values come straight off the sheet. Misread digits happen on screenshots and scans, where OCR is the next step.

## Links

- Model: https://huggingface.co/deep1024/dimbench-rfq-qwen3-vl-4b-grpo
- Research: https://github.com/Deepesh1024/DimBench-RL
