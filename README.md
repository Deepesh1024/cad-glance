# CADGlance

CADGlance is a single-page web app for demoing a drawing-reading model. Drop a manufacturing drawing (PDF, PNG, or JPG), pick the quote inputs you want, and read the title block, dimensions, hole/thread callouts, hole groups, stock size, and shaft profile. When a PDF carries embedded text, every printed value returned by the model is checked against the sheet's own text.

![CADGlance screenshot](docs/screenshot.png)

## Run

On the GPU machine:

```bash
vllm serve deep1024/dimbench-rfq-qwen3-vl-4b-grpo --host 127.0.0.1 --port 8001 --max-model-len 8192
```

On your laptop:

```bash
ssh -N -L 8001:127.0.0.1:8001 <gpu-host>
```

Then install dependencies and start the local server:

```bash
pip install -r requirements.txt
python server.py
```

Open `http://127.0.0.1:7860`.

## Status check

| Status | Meaning |
| --- | --- |
| `confirmed` / `on sheet` | Printed on the sheet |
| `corrected` | Replaced by the sheet's string |
| `ambiguous` | Several close strings on the sheet |
| `unverified` | Not found on the sheet |
| `not printed` | May be derived or converted |
| `possibly missed` | On the sheet, not in the answer |

On clean CAD PDFs the check changed accuracy by under one point (trained 4B: 87.7% to 88.2% on real set 1, 66.7% to 66.7% on set 2) because the model rarely misreads printed strings; it is a safety net that shows which values come straight off the sheet; misread digits happen on screenshots and scans, where OCR is the next step.

## Links

- Model: https://huggingface.co/deep1024/dimbench-rfq-qwen3-vl-4b-grpo
- Research: https://github.com/Deepesh1024/DimBench-RL
