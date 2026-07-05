"""
models/llm.py — LLM client with REPLAY_LLM=true/false support.

REPLAY_LLM=true  (default, offline):
    Loads transcripts/<hash>.json from the transcripts directory.
    Looks up by record_id + prompt_version. Returns stored response.
    NO real API calls. Deterministic. Grader-safe.

REPLAY_LLM=false (real path):
    Calls the real LLM API (OpenAI-compatible endpoint).
    Reads LLM_API_KEY / LLM_MODEL / LLM_BASE_URL from env.
    Records the response as a transcript file.
"""
from __future__ import annotations
import hashlib, json, os, time, urllib.request, urllib.error
from pathlib import Path
from typing import Any, Dict, Optional


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha(obj: Any) -> str:
    return "sha256:" + hashlib.sha256(_canon(obj)).hexdigest()


SUPPORTED_MODELS = {
    "gpt-4o-mini":         {"base_url": "https://api.openai.com/v1", "cost_in": 0.15e-6, "cost_out": 0.60e-6},
    "gpt-4o":              {"base_url": "https://api.openai.com/v1", "cost_in": 2.50e-6, "cost_out": 10.0e-6},
    "claude-3-5-haiku":    {"base_url": "https://api.anthropic.com/v1", "cost_in": 0.80e-6, "cost_out": 4.00e-6},
    "gemini-1.5-flash":    {"base_url": "https://generativelanguage.googleapis.com/v1beta", "cost_in": 0.075e-6, "cost_out": 0.30e-6},
}

DEFAULT_CHEAP_MODEL = "gpt-4o-mini"
DEFAULT_STRONG_MODEL = "gpt-4o"


class LLMClient:
    """Central LLM client. Handles replay and real paths."""

    def __init__(self, transcripts_dir: str = "transcripts"):
        self.replay = os.environ.get("REPLAY_LLM", "true").lower() != "false"
        self.transcripts_dir = Path(transcripts_dir)
        self.transcripts_dir.mkdir(exist_ok=True)
        self._index: Dict[str, Dict] = {}  # record_id+prompt_version → transcript
        self._load_index()

    def _load_index(self):
        """Index all committed transcripts by record_id+prompt_version."""
        for f in self.transcripts_dir.glob("*.json"):
            try:
                t = json.loads(f.read_text("utf-8"))
                key = f"{t.get('record_id', '')}::{t.get('prompt_version', '')}"
                self._index[key] = {"path": f, "data": t}
            except Exception:
                pass

    def reload_index(self):
        self._index = {}
        self._load_index()

    def get_transcript_by_hash(self, transcript_hash: str) -> Optional[Dict]:
        stem = transcript_hash.split(":")[-1]
        f = self.transcripts_dir / f"{stem}.json"
        if f.exists():
            return json.loads(f.read_text("utf-8"))
        return None

    def complete(
        self,
        record_id: str,
        prompt: str,
        model: str,
        prompt_version: str,
        agent_name: str,
        system_prompt: str = "",
    ) -> Dict[str, Any]:
        """
        Complete a prompt. Returns:
            {
                "response": <parsed JSON response>,
                "response_hash": "sha256:<hex>",
                "transcript_hash": "sha256:<hex>",
                "tokens_in": int,
                "tokens_out": int,
                "cost_usd": float,
                "latency_ms": float,
                "model": str,
            }
        """
        if self.replay:
            return self._replay(record_id, prompt_version)
        else:
            return self._real_call(record_id, prompt, model, prompt_version, agent_name, system_prompt)

    def _replay(self, record_id: str, prompt_version: str) -> Dict[str, Any]:
        key = f"{record_id}::{prompt_version}"
        if key not in self._index:
            raise ValueError(
                f"[REPLAY] No committed transcript for record_id={record_id!r} "
                f"prompt_version={prompt_version!r}. "
                f"Run: REPLAY_LLM=false make demo  (once, to generate transcripts)"
            )
        t = self._index[key]["data"]
        response = t.get("response", {})
        response_hash = t.get("response_hash", _sha(response))
        transcript_hash = response_hash  # filename stem = hash hex
        return {
            "response": response,
            "response_hash": response_hash,
            "transcript_hash": transcript_hash,
            "tokens_in": t.get("tokens_in", 0),
            "tokens_out": t.get("tokens_out", 0),
            "cost_usd": t.get("cost_usd", 0.0),
            "latency_ms": t.get("latency_ms", 0.0),
            "model": t.get("model", "replayed"),
            "delivered_fields_hash": t.get("delivered_fields_hash"),
        }

    def _real_call(
        self,
        record_id: str,
        prompt: str,
        model: str,
        prompt_version: str,
        agent_name: str,
        system_prompt: str,
    ) -> Dict[str, Any]:
        api_key = os.environ.get("LLM_API_KEY", "")
        base_url = os.environ.get("LLM_BASE_URL", SUPPORTED_MODELS.get(model, {}).get("base_url", ""))
        if not api_key:
            raise RuntimeError("LLM_API_KEY not set (required for REPLAY_LLM=false)")

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        t0 = time.monotonic()
        req = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"LLM API error {e.code}: {e.read().decode()}")
        latency_ms = (time.monotonic() - t0) * 1000

        content = raw["choices"][0]["message"]["content"]
        response = json.loads(content)

        model_info = SUPPORTED_MODELS.get(model, {"cost_in": 0, "cost_out": 0})
        usage = raw.get("usage", {})
        tokens_in = usage.get("prompt_tokens", 0)
        tokens_out = usage.get("completion_tokens", 0)
        cost_usd = tokens_in * model_info["cost_in"] + tokens_out * model_info["cost_out"]

        response_hash = _sha(response)
        stem = response_hash.split(":")[-1]

        # Compute delivered_fields_hash from the response's delivered_fields
        delivered_fields = {k: v for k, v in response.items()
                            if k not in ("abstain", "abstain_reason", "confidence",
                                         "model_used", "prompt_version")}
        delivered_fields_hash = _sha(delivered_fields)

        transcript = {
            "agent": agent_name,
            "model": model,
            "prompt_version": prompt_version,
            "record_id": record_id,
            "request": {"messages": messages},
            "response": response,
            "response_hash": response_hash,
            "delivered_fields_hash": delivered_fields_hash,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": cost_usd,
            "latency_ms": latency_ms,
            "ts": _now_iso(),
        }
        tf = self.transcripts_dir / f"{stem}.json"
        tf.write_text(json.dumps(transcript, indent=2, ensure_ascii=False), "utf-8")

        # Update index
        key = f"{record_id}::{prompt_version}"
        self._index[key] = {"path": tf, "data": transcript}

        return {
            "response": response,
            "response_hash": response_hash,
            "transcript_hash": response_hash,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": cost_usd,
            "latency_ms": latency_ms,
            "model": model,
            "delivered_fields_hash": delivered_fields_hash,
        }


def _now_iso() -> str:
    import datetime
    return datetime.datetime.utcnow().isoformat() + "Z"
