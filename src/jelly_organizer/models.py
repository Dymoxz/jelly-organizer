from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

OperationType = Literal["move_file", "rename_dir"]

AnomalyKind = Literal[
    "loose_movie_file",
    "nonstandard_movie_dir",
    "nested_movie_subdir",
    "loose_show_file",
    "nonstandard_show_dir",
    "loose_episode_file",
    "nonstandard_show_subdir",
]


class AnomalyItem(BaseModel):
    kind: AnomalyKind
    path: str = Field(description="Path relative to media_root using forward slashes.")
    contents: list[str] = Field(
        default_factory=list,
        description="Relative paths of files/items contained inside this directory, if applicable.",
    )


class LibrarySnapshot(BaseModel):
    movies_compliant: list[str] = Field(default_factory=list)
    movies_anomalies: list[AnomalyItem] = Field(default_factory=list)
    shows_existing: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Map of existing show directory names to their existing Season.* subdirectories.",
    )
    shows_anomalies: list[AnomalyItem] = Field(default_factory=list)
    scanner_warnings: list[str] = Field(default_factory=list)

    @property
    def total_anomalies(self) -> int:
        return len(self.movies_anomalies) + len(self.shows_anomalies)


class PlannedOperation(BaseModel):
    op: OperationType = Field(
        description="'move_file' to move a single file into a destination path preserving filename; "
        "'rename_dir' to rename an existing directory in place."
    )
    src: str = Field(description="Existing source path relative to media_root (e.g. 'movies/file.mkv').")
    dst: str = Field(description="Target destination path relative to media_root.")
    reason: str = Field(default="", description="Short explanation of why this move/rename is proposed.")


class OrganizeIntent(BaseModel):
    """High-level semantic intent produced by the local LLM and compiled deterministically."""

    id: int | None = Field(
        default=None,
        description="Numeric anomaly id from the snapshot (preferred over repeating long paths).",
    )
    src: str = Field(
        default="",
        description="Exact relative path from the snapshot (only needed when not referencing an anomaly id, e.g. normalizing Season.1).",
    )
    media_type: str = Field(
        default="",
        description="Whether this item is a 'movie' or 'show' (normalized/inferred automatically from path).",
    )
    title: str = Field(description="Clean movie or show title without year or release tags.")
    year: int | None = Field(
        default=None,
        description="4-digit release year ONLY if explicitly present in the filename/path/shows_existing; otherwise null.",
    )
    season: int | None = Field(
        default=None,
        description="Season number (0 for specials, 1+) when media_type is 'show' and organizing episodes/season folders.",
    )
    pad_season: bool = Field(
        default=False,
        description="Set true only if explicitly asked to zero-pad an existing unpadded Season.N folder.",
    )
    reason: str = Field(default="", description="Short reason for organizing this item.")

    @field_validator("media_type", mode="before")
    @classmethod
    def _normalize_media_type(cls, v: Any) -> str:
        if not v:
            return ""
        low = str(v).strip().lower()
        if low in {"movie", "film"}:
            return "movie"
        if low in {"show", "tv", "tv_show", "tv show", "series", "episode", "season"}:
            return "show"
        return ""

    @field_validator("year", mode="before")
    @classmethod
    def _coerce_year(cls, v: Any) -> int | None:
        if v is None or v == "":
            return None
        if isinstance(v, int):
            return v if 1900 <= v <= 2099 else None
        match = re.search(r"\b((?:19|20)\d{2})\b", str(v))
        return int(match.group(1)) if match else None

    @field_validator("season", mode="before")
    @classmethod
    def _coerce_season(cls, v: Any) -> int | None:
        if v is None or v == "":
            return None
        if isinstance(v, int):
            return v if v >= 0 else None
        match = re.search(r"(\d{1,2})", str(v))
        return int(match.group(1)) if match else None


class SemanticPlan(BaseModel):
    """Compact structured output returned by the local LLM."""

    summary: str = Field(default="", description="Brief human-readable summary of the plan.")
    items: list[OrganizeIntent] = Field(
        default_factory=list,
        description="Items to organize. Do not repeat sidecar subtitles separately; they are paired automatically.",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Any ambiguous or skipped items that need human input.",
    )


class MovePlan(BaseModel):
    summary: str = Field(description="Brief human-readable summary of the proposed organization plan.")
    operations: list[PlannedOperation] = Field(
        default_factory=list,
        description="Ordered list of file moves and directory renames.",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Any ambiguous, skipped, or uncertain items that require human attention.",
    )


class ValidationIssue(BaseModel):
    operation: PlannedOperation | None = None
    message: str
    severity: Literal["error", "warning"] = "error"


class ValidatedPlan(BaseModel):
    summary: str
    operations: list[PlannedOperation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    rejected: list[ValidationIssue] = Field(default_factory=list)
    auto_added_sidecars: list[PlannedOperation] = Field(default_factory=list)


class MetadataCandidate(BaseModel):
    title: str
    year: int
    source: str
    network: str | None = None


class YearLookupResult(BaseModel):
    year: int
    canonical_title: str
    source: str
    ambiguous_alternatives: list[int] = Field(default_factory=list)


class TransactionRecord(BaseModel):
    run_id: str
    timestamp: str
    prompt: str
    summary: str
    executed_ops: list[PlannedOperation] = Field(default_factory=list)
    created_dirs: list[str] = Field(default_factory=list)
    removed_empty_dirs: list[str] = Field(default_factory=list)
    undone: bool = False
    undone_at: str | None = None
