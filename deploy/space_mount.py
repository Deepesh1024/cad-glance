"""The end of the model Space's app.py (huggingface.co/spaces/deep1024/dimbench-rl-demo): it serves this API under
/cadglance next to the drawing demo, and reads drawings with the model already loaded there (`generate`, `rfq`).
The Space also needs this repo's cadglance/, api/ and samples/ folders, the extra requirements below and packages.txt.

requirements: cadquery>=2.4 numpy fastapi uvicorn python-multipart pymupdf>=1.24 gradio_client
packages.txt: libgl1 libglib2.0-0 libxrender1
"""
# ---------------------------------------------------------------------------------------------------------------------
# CADGlance workspace API (https://github.com/Deepesh1024/cad-glance), served from this Space under /cadglance.
# The web app on Vercel proxies its /api calls here; drawing questions go straight to the model above.

def mount_cadglance(server):
    os.environ.setdefault("CADGLANCE_HOSTED", "1")
    os.environ.setdefault("CADGLANCE_READER", "space")
    from starlette.routing import Mount

    import api.app as cg
    from cadglance.model import SPACE_NAMES, SpaceClient

    class Reader:
        """Ask the model in this process; if ZeroGPU will not run it outside a Gradio request, go through the queue."""

        def __init__(self):
            self.remote = None

        def ask(self, image, kind):
            if self.remote is None:
                try:
                    return generate(rfq.prepare(image), SPACE_NAMES[kind])
                except Exception as e:
                    print("CADGlance: in-process read failed, using the Space API instead:", repr(e))
                    self.remote = SpaceClient(token=os.environ.get("HF_TOKEN") or None)
            return self.remote.ask(image, kind)

    cg.set_reader(Reader())
    server.router.routes.insert(0, Mount("/cadglance", app=cg.app))
    print("CADGlance API mounted at /cadglance")


demo.launch(prevent_thread_lock=True, ssr_mode=False)  # without SSR, Python serves the public port, so /cadglance is reachable
try:
    mount_cadglance(getattr(demo, "server_app", None) or demo.app)
except Exception as e:  # the drawing demo keeps working even if the workspace API cannot load
    import traceback
    traceback.print_exc()
demo.block_thread()
