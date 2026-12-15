# CADGlance workspace: build plan

A workspace for quoting machined parts. Add a customer's STEP, STL or PDF drawing (or pick a sample), see the part
in 2D and 3D from any angle, and get a quote whose every line is pinned to the faces it machines. Projects, parts,
corrections and feedback are remembered between visits.

Decisions (15 Dec 2026): React + three.js front end with a Python (FastAPI) API; STEP and STL input, read with
OpenCascade on the server; local first, then a free hosted demo; memory holds projects, parts and user feedback,
and feedback can be filed as a GitHub issue.

## What it does that drawing-only quoting tools do not

| Step | Drawing-only tools | CADGlance workspace |
|---|---|---|
| Read the drawing | Closed model, sign-up, 5 free tries | Open model; every printed value checked against the PDF's own text |
| Use the 3D model | No | STEP is read exactly: volume, stock, every hole with its position, depth and axis |
| Drawing + model together | No | Each hole on the drawing is matched to a hole in the model; mismatches are flagged |
| 2D to 3D | No | Turned parts rebuilt exactly from the drawing; blocks rebuilt with their size and hole groups |
| Quote | A number | A routing whose every line lights up the faces it machines, with the arithmetic shown |
| Reuse | Search past designs | Match on 3D shape and features, and see what differs |
| Memory | Account history | Projects, parts, quote versions, your corrections and feedback, kept on your machine |
| Open | No | MIT code, open weights, runs on your own hardware for confidential drawings |

Out of scope: production monitoring, SPC and root-cause analysis (a different product).

## Layout

```
CADGlance/
  cadglance/        existing Python: reading, PDF check, checks, estimate, RFQ, library (kept, extended)
  cadglance/cad/    new: STEP/STL reading, feature recognition, 2D->3D rebuild, drawing<->model matching
  api/              new: FastAPI app (projects, files, reads, analysis, samples, feedback)
  web/              new: Vite + React + TypeScript + three.js workspace
  samples/          generated: matching STEP + STL + PDF + PNG + answer key for blocks, shafts and flanges
  server.py, index.html   the current single-page demo, kept until the workspace replaces it
```

## Phases

Each phase ends with something that runs and is checked in the browser.

1. **Skeleton and samples.** FastAPI app wrapping the existing modules; React app with a workspace layout (projects
   sidebar, part view, inspector). Samples generated with the DimBench-RFQ generator: 3 blocks, 3 shafts,
   2 flanges, each with STEP, GLB, PDF, PNG and its answer key.
2. **Viewers.** 2D: PDF/PNG with zoom and pan, page picker, and the boxes of every value checked on the sheet. 3D:
   orbit, standard views (front, top, side, iso), section plane, wireframe, edge lines, measure. Linked: pick a
   hole in 3D and its callout lights up on the drawing.
3. **Reading 3D.** STEP with OpenCascade: bounding box and stock, volume and removed volume, turned or milled,
   every cylindrical hole (diameter, depth, through or blind, axis, position), counterbores and countersinks,
   holes grouped into patterns, turned profile for turned parts. STL: size, volume and surface area only.
4. **2D to 3D.** Turned parts and flanges rebuilt exactly from the read profile; blocks from their size and hole
   groups, with hole positions shown as illustrative until the model learns to read positions.
5. **Drawing and model together.** Match drawing hole groups to model holes by diameter, count and kind; the
   drawing supplies threads, fits, tolerances, material and finish, the model supplies positions and volumes;
   every disagreement is listed.
6. **Quote mapped to 3D.** The estimate uses the model's exact removed volume and hole depths. Every routing line
   carries the faces it machines: hover a line to light them up, click a face to see its operations and cost, or
   colour the part by cost. Price breaks, outside processing and assumptions as now.
7. **Memory and feedback.** SQLite on the user's machine: projects (one per RFQ), parts, files, readings, the user's
   corrections, quote versions and notes. Feedback on any reading or quote line is stored with the project, and a
   "Report on GitHub" button opens a pre-filled issue on the CADGlance repo for the user to review and submit (no
   token stored in the app).
8. **Hosted demo.** A free Hugging Face Docker Space running the workspace on CPU, calling the existing GPU model
   Space for drawing reads. Samples and uploads work; memory is per browser session and nothing is kept.

## Checks

- Python: unit tests for feature recognition against the generator's answer keys (every hole, every profile step),
  the estimate and the drawing-model matching.
- Web: type checks and a production build on every phase; each phase is clicked through in the browser.
