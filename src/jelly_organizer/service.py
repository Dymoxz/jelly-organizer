from __future__ import annotations

from dataclasses import dataclass

from jelly_organizer.compiler import compile_semantic_plan
from jelly_organizer.config import Settings
from jelly_organizer.executor import PlanExecutor
from jelly_organizer.jellyfin import JellyfinClient
from jelly_organizer.metadata import MetadataResolver
from jelly_organizer.models import LibrarySnapshot, TransactionRecord, ValidatedPlan
from jelly_organizer.planner import OllamaPlanner
from jelly_organizer.scanner import scan_library
from jelly_organizer.validator import validate_plan


@dataclass
class ApplyResult:
    record: TransactionRecord
    jellyfin_ok: bool
    jellyfin_message: str


@dataclass
class HealthReport:
    media_ok: bool
    media_message: str
    ollama_ok: bool
    ollama_message: str
    jellyfin_ok: bool
    jellyfin_message: str
    metadata_providers: list[str]


class OrganizerService:
    """High-level orchestration service reusable by CLI, Telegram, Discord, or Web adapters."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.planner = OllamaPlanner(
            host=self.settings.ollama_host,
            model=self.settings.ollama_model,
            timeout=self.settings.ollama_timeout,
            season_pad_width=self.settings.season_pad_width,
        )
        self.executor = PlanExecutor(
            media_root=self.settings.media_root,
            data_dir=self.settings.data_dir,
        )
        self.jellyfin = JellyfinClient(
            url=self.settings.jellyfin_url,
            api_key=self.settings.jellyfin_api_key,
        )
        self.metadata = MetadataResolver(
            jellyfin=self.jellyfin,
            tmdb_api_key=self.settings.tmdb_api_key,
            enabled=self.settings.metadata_lookup_enabled,
            timeout=self.settings.metadata_timeout,
        )

    def scan(self) -> LibrarySnapshot:
        return scan_library(self.settings.media_root)

    def propose(
        self,
        prompt: str,
        history: list[dict[str, str]] | None = None,
        snapshot: LibrarySnapshot | None = None,
    ) -> tuple[ValidatedPlan, LibrarySnapshot, list[dict[str, str]]]:
        snap = snapshot or self.scan()
        semantic_plan, new_history = self.planner.plan(prompt, snap, history=history)
        raw_plan = compile_semantic_plan(
            semantic_plan,
            snap,
            media_root=self.settings.media_root,
            season_pad_width=self.settings.season_pad_width,
            resolver=self.metadata,
            user_prompt=prompt,
        )
        validated = validate_plan(raw_plan, self.settings.media_root)
        return validated, snap, new_history

    def apply(
        self,
        plan: ValidatedPlan,
        prompt: str,
        refresh_jellyfin: bool = True,
    ) -> ApplyResult:
        record = self.executor.apply(plan, prompt=prompt)
        if refresh_jellyfin:
            jf_ok, jf_msg = self.jellyfin.trigger_refresh()
        else:
            jf_ok, jf_msg = False, "Skipped by --no-refresh"
        return ApplyResult(record=record, jellyfin_ok=jf_ok, jellyfin_message=jf_msg)

    def preview_undo(self, run_id: str | None = None) -> TransactionRecord:
        return self.executor.get_transaction(run_id)

    def undo(self, run_id: str | None = None, refresh_jellyfin: bool = True) -> ApplyResult:
        record = self.executor.undo(run_id)
        if refresh_jellyfin:
            jf_ok, jf_msg = self.jellyfin.trigger_refresh()
        else:
            jf_ok, jf_msg = False, "Skipped by --no-refresh"
        return ApplyResult(record=record, jellyfin_ok=jf_ok, jellyfin_message=jf_msg)

    def health_check(self) -> HealthReport:
        root = self.settings.media_root
        movies_ok = (root / "movies").is_dir()
        shows_ok = (root / "shows").is_dir()
        if movies_ok and shows_ok:
            media_ok, media_msg = True, f"{root} (movies/ and shows/ accessible)"
        else:
            missing = [d for d, ok in [("movies", movies_ok), ("shows", shows_ok)] if not ok]
            media_ok, media_msg = False, f"{root} missing: {', '.join(missing)}"

        ollama_ok, ollama_msg, _ = self.planner.health_check()
        jf_ok, jf_msg = self.jellyfin.health_check()
        return HealthReport(
            media_ok=media_ok,
            media_message=media_msg,
            ollama_ok=ollama_ok,
            ollama_message=ollama_msg,
            jellyfin_ok=jf_ok,
            jellyfin_message=jf_msg,
            metadata_providers=self.metadata.active_providers(),
        )
