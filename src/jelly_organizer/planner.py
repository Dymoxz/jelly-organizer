from __future__ import annotations

import json
import re
from typing import Any

import httpx

from jelly_organizer.compiler import indexed_anomalies
from jelly_organizer.models import LibrarySnapshot, SemanticPlan

SYSTEM_PROMPT = """You are a Jellyfin media library classifier. Output ONLY a compact JSON object — no markdown, no extra text.

Given a JSON snapshot of numbered `anomalies` in `movies/` and `shows/`, plus `shows_existing`, classify each requested anomaly into:
{
  "summary": "<one short sentence>",
  "items": [
    {
      "id": 1,
      "media_type": "movie" | "show",
      "title": "<clean title without year or release tags>",
      "year": 2025 | null,
      "season": null | 1,
      "pad_season": false,
      "reason": "<short reason>"
    }
  ],
  "warnings": ["<only if an item is ambiguous>"]
}

Rules:
- ALWAYS reference each anomaly by its integer `id` from `anomalies` (do not repeat long paths). Only include `"src"` when targeting a folder not in `anomalies` (such as normalizing an existing `Season.1` folder).
- Skip `.srt`/subtitle-only anomalies when their matching video file is already included — subtitles are paired automatically.
- YEAR RULE (CRITICAL): Set `year` to a 4-digit integer ONLY if that year explicitly appears in the item's path, in `shows_existing`, or in the user's message. If NO year appears, set `"year": null` — NEVER guess from memory! The system will automatically look up the release year.
- For `media_type: "movie"`, set `season` to `null`.
- For `media_type: "show"`, extract the clean show title, `year` (if present in path/`shows_existing`, else `null`), and integer `season` number (e.g. S23E06 -> 23, S01E01 -> 1).
- Only set `pad_season: true` if the user explicitly asks to pad existing `Season.1` folders to `Season.01`.
- Only include items relevant to the user's request. If nothing needs organizing, return `"items": []`.
- If the title or season number (for a show episode) cannot be determined, omit it from `items` and explain in `warnings`.
"""


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def build_snapshot_context(snapshot: LibrarySnapshot) -> str:
    """Build a compact JSON representation of numbered anomalies and existing shows."""
    anomalies = []
    for idx, item in indexed_anomalies(snapshot).items():
        entry: dict[str, Any] = {"id": idx, "kind": item.kind, "path": item.path}
        if item.contents:
            entry["files"] = [c.rsplit("/", 1)[-1] for c in item.contents[:4]]
        anomalies.append(entry)

    payload = {
        "anomalies": anomalies,
        "shows_existing": snapshot.shows_existing,
    }
    return json.dumps(payload, separators=(",", ":"))


class OllamaPlanner:
    """Plans library organization intents via a local Ollama model."""

    def __init__(
        self,
        host: str,
        model: str,
        timeout: float = 300.0,
        season_pad_width: int = 2,
    ) -> None:
        self.host = host.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.season_pad_width = season_pad_width

    def system_prompt(self) -> str:
        return SYSTEM_PROMPT

    def plan(
        self,
        user_prompt: str,
        snapshot: LibrarySnapshot,
        history: list[dict[str, str]] | None = None,
    ) -> tuple[SemanticPlan, list[dict[str, str]]]:
        """Generate a SemanticPlan and return updated conversation history."""
        messages: list[dict[str, str]] = [{"role": "system", "content": self.system_prompt()}]
        snapshot_block = (
            f"Library snapshot: {build_snapshot_context(snapshot)}\n"
            f"User request: {user_prompt}"
        )

        if history:
            messages.extend(history)
            messages.append({"role": "user", "content": user_prompt})
        else:
            messages.append({"role": "user", "content": snapshot_block})

        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0.1,
            },
        }

        with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=10.0)) as client:
            resp = client.post(f"{self.host}/api/chat", json=body)
            resp.raise_for_status()
            data = resp.json()

        content = data.get("message", {}).get("content", "")
        cleaned = _strip_json_fences(content)
        semantic_plan = SemanticPlan.model_validate_json(cleaned)

        updated_history = list(history) if history else []
        updated_history.append(
            {"role": "user", "content": user_prompt if history else snapshot_block}
        )
        updated_history.append({"role": "assistant", "content": semantic_plan.model_dump_json()})
        return semantic_plan, updated_history

    def health_check(self) -> tuple[bool, str, list[str]]:
        """Check Ollama server reachability and whether the configured model is available."""
        try:
            with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
                resp = client.get(f"{self.host}/api/tags")
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            return False, f"Unreachable ({exc})", []

        models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        target_base = self.model.split(":")[0]
        found = any(
            m == self.model or m == f"{self.model}:latest" or m.split(":")[0] == target_base
            for m in models
        )
        if found:
            return True, f"Connected ({self.model} available)", models
        return (
            False,
            f"Connected, but model '{self.model}' not pulled yet (run: ollama pull {self.model})",
            models,
        )
