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
