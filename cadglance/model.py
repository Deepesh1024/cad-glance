"""Ask the drawing model one question, through any OpenAI-compatible server (vLLM, for example).

Demo setup: on the GPU machine, `vllm serve deep1024/dimbench-rfq-qwen3-vl-4b-grpo --host 127.0.0.1 --port 8001`,
and on the laptop an SSH tunnel to it, so the endpoint is http://127.0.0.1:8001/v1 on both sides.
"""
import base64
import io
import json
import urllib.request

from .prompts import DRAW, Q, TAIL

MODEL = "deep1024/dimbench-rfq-qwen3-vl-4b-grpo"
KINDS = list(Q)  # read_title, read_dims, read_callouts, extract_holes, extract_envelope, extract_profile


def question(kind):
    """Worded exactly as in training."""
    return f"{DRAW} {Q[kind]}{TAIL}"


def _data_url(img):
    b = io.BytesIO()
    img.save(b, format="PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


class VLLMClient:
    def __init__(self, endpoint="http://127.0.0.1:8001/v1", model=MODEL, max_tokens=1024, timeout=300):
        self.url = endpoint.rstrip("/") + "/chat/completions"
        self.model, self.max_tokens, self.timeout = model, max_tokens, timeout

    def ask(self, image, kind):
        body = {"model": self.model, "temperature": 0.0, "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": _data_url(image)}},
                    {"type": "text", "text": question(kind)}]}]}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)["choices"][0]["message"]["content"]


class FixedClient:
    """Stand-in for tests and offline re-scoring: returns saved model replies, by question kind."""

    def __init__(self, replies):
        self.replies = replies

    def ask(self, image, kind):
        return self.replies.get(kind, "")


# The six kinds as named in the hosted demo (huggingface.co/spaces/deep1024/dimbench-rl-demo), which asks the same
# questions, word for word.
SPACE = "deep1024/dimbench-rl-demo"
SPACE_NAMES = {"read_title": "Title block and notes", "extract_holes": "Hole table", "extract_envelope": "Stock size",
               "read_callouts": "Hole and thread callouts", "read_dims": "Dimensions",
               "extract_profile": "Shaft profile (turned parts)"}


class SpaceClient:
    """The free hosted demo as the reader: no GPU of your own needed, a few seconds per question once it is warm.
    The drawing image is sent to Hugging Face, so do not use it for confidential drawings."""

    def __init__(self, space=SPACE, token=None):
        from gradio_client import Client  # optional dependency
        self.client = Client(space, token=token, verbose=False)

    def ask(self, image, kind):
        import os
        import tempfile

        from gradio_client import handle_file
        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            image.save(path)
            answer, _ = self.client.predict(handle_file(path), None, SPACE_NAMES[kind], api_name="/run")
        finally:
            os.remove(path)
        if isinstance(answer, dict) and set(answer) == {"raw_reply"}:
            return str(answer["raw_reply"])
        return "<answer>" + json.dumps(answer, ensure_ascii=False) + "</answer>"
