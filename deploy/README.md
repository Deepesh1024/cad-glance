# Deployment

The public demo at https://cadglance.vercel.app is two pieces:

- **Web app on Vercel.** `web/` is deployed as a static Vite build. `web/vercel.json` proxies every `/api/*` request to
  the API, so the browser only ever talks to the Vercel domain and the session cookie stays first-party.
- **API inside the model's Hugging Face Space.** The API runs in
  [deep1024/dimbench-rl-demo](https://huggingface.co/spaces/deep1024/dimbench-rl-demo), the same Space that serves the
  drawing model on ZeroGPU. `space_mount.py` is the code added to that Space's `app.py`: it mounts this API under
  `/cadglance` after Gradio starts (with SSR off, so Python serves the public port) and sends drawing questions to the
  model in the same process.

In this mode (`CADGLANCE_HOSTED=1`) every browser gets its own temporary workspace, deleted after 6 hours. Drawings
are read live, one question at a time, as background jobs the page polls; samples fall back to their recorded
reading only if a question fails (for example when the GPU quota runs out).

To update the web app, push to `main`: the Vercel project is connected to this repo with its Root Directory set to
`web`, so every push builds and deploys it. For the API, upload `cadglance/`, `api/` and `samples/` to the Space.
