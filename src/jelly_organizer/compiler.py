from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from jelly_organizer.metadata import MetadataResolver
from jelly_organizer.models import (
    AnomalyItem,
    LibrarySnapshot,
    MovePlan,
    OrganizeIntent,
    PlannedOperation,
    SemanticPlan,
)
from jelly_organizer.scanner import SUBTITLE_EXTENSIONS

_APOSTROPHE_RE = re.compile(r"['’`]")
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]+")


def format_dot_title_year(title: str, year: int) -> str:
    """Format a title and year into dot-separated Title.Year matching the user's convention.

    Apostrophes are stripped without splitting words (e.g. "World's" -> "Worlds",
    "Grey's" -> "Greys", "He's" -> "Hes"), while hyphens/spaces/punctuation become dots
    (e.g. "Spider-Man: Brand New Day" -> "Spider.Man.Brand.New.Day").
    """
    no_apos = _APOSTROPHE_RE.sub("", title.strip())
    # Drop trailing year if the LLM accidentally included it in title
    no_apos = re.sub(rf"[\s.(-]*{year}[\s.)]*$", "", no_apos)
    tokens = [tok for tok in _NON_ALNUM_RE.split(no_apos) if tok]
    if not tokens:
        raise ValueError(f"Could not derive a valid folder name from title '{title}'")
    return f"{'.'.join(tokens)}.{year}"


def _resolve_season_folder(
    show_folder: str,
    season_num: int,
    snapshot: LibrarySnapshot,
    season_pad_width: int,
    force_pad: bool,
) -> str:
    padded = f"Season.{season_num:0{season_pad_width}d}"
    if force_pad:
        return padded
    existing = snapshot.shows_existing.get(show_folder, [])
    if padded in existing:
        return padded
    unpadded = f"Season.{season_num}"
    if unpadded in existing:
        return unpadded
    return padded


def _match_existing_show_folder(
    clean_folder: str,
    snapshot: LibrarySnapshot,
) -> str:
    """Reuse an existing show folder if it matches case-insensitively."""
    lower_map = {name.lower(): name for name in snapshot.shows_existing}
    return lower_map.get(clean_folder.lower(), clean_folder)


def indexed_anomalies(snapshot: LibrarySnapshot) -> dict[int, AnomalyItem]:
    """Assign stable 1-based IDs to all anomalies in a snapshot."""
    all_items = list(snapshot.movies_anomalies) + list(snapshot.shows_anomalies)
    return {idx: item for idx, item in enumerate(all_items, start=1)}


def _year_is_grounded(
    year: int,
    src_rel: str,
    snapshot: LibrarySnapshot,
    user_prompt: str,
) -> bool:
    """Return True if the year explicitly appeared in the path, existing library, or user prompt."""
    yr_str = str(year)
    if yr_str in src_rel or yr_str in user_prompt:
        return True
    if any(yr_str in folder for folder in snapshot.shows_existing):
        return True
    if any(yr_str in folder for folder in snapshot.movies_compliant):
        return True
    return False


def compile_semantic_plan(
    semantic: SemanticPlan,
    snapshot: LibrarySnapshot,
    media_root: Path,
    season_pad_width: int = 2,
    resolver: MetadataResolver | None = None,
    user_prompt: str = "",
) -> MovePlan:
    """Deterministically compile high-level LLM OrganizeIntents into exact filesystem operations."""
    operations: list[PlannedOperation] = []
    warnings = list(semantic.warnings)
    seen_srcs: set[str] = set()
    by_id = indexed_anomalies(snapshot)

    for intent in semantic.items:
        if intent.id is not None and intent.id in by_id:
            src_rel = by_id[intent.id].path
        else:
            src_rel = intent.src.strip().lstrip("./")
        if not src_rel or src_rel in seen_srcs:
            continue

        src_abs = media_root / src_rel
        if not src_abs.exists():
            warnings.append(f"Skipped non-existent path from AI plan: '{src_rel}'")
            continue

        src_section = PurePosixPath(src_rel).parts[0] if PurePosixPath(src_rel).parts else ""
        # Always trust the library folder the user placed the download in (movies/ vs shows/)
        effective_type = (
            "movie"
            if src_section == "movies"
            else "show"
            if src_section == "shows"
            else intent.media_type
        )

        resolved_year = intent.year
        lookup_note = ""

        # If a resolver is available and the year is missing OR looks ungrounded (guessed by LLM),
        # resolve it authoritatively via Local -> Jellyfin -> TMDB -> TVMaze/Wikidata.
        needs_lookup = resolved_year is None or (
            resolver is not None
            and not _year_is_grounded(resolved_year, src_rel, snapshot, user_prompt)
        )
        if needs_lookup and resolver is not None:
            existing_folders = (
                list(snapshot.shows_existing.keys())
                if effective_type == "show"
                else list(snapshot.movies_compliant)
            )
            lookup = resolver.resolve_year(
                title=intent.title,
                media_type=effective_type,
                existing_folders=existing_folders,
                filename_hint=src_rel,
            )
            if lookup is not None:
                resolved_year = lookup.year
                lookup_note = f" (year {lookup.year} via {lookup.source})"
                if lookup.ambiguous_alternatives:
                    alts = ", ".join(str(y) for y in lookup.ambiguous_alternatives)
                    warn_msg = (
                        f"Ambiguous year for '{intent.title}': chose {lookup.year} "
                        f"(via {lookup.source}); other matches: {alts}. "
                        f"Specify the year in chat if you want a different one."
                    )
                    if warn_msg not in warnings:
                        warnings.append(warn_msg)

        if resolved_year is None:
            warnings.append(
                f"Skipped '{src_rel}': could not determine release year for '{intent.title}'. "
                "Specify the year in your prompt (e.g., 'Harry Potter is 2026')."
            )
            continue

        try:
            clean_folder = format_dot_title_year(intent.title, resolved_year)
        except ValueError as exc:
            warnings.append(f"Skipped '{src_rel}': {exc}")
            continue

        base_reason = intent.reason or f"Organize into {clean_folder}"
        reason = f"{base_reason}{lookup_note}"

        if effective_type == "movie":
            if src_abs.is_file():
                dst_rel = f"movies/{clean_folder}/{src_abs.name}"
                operations.append(
                    PlannedOperation(op="move_file", src=src_rel, dst=dst_rel, reason=reason)
                )
                seen_srcs.add(src_rel)
            elif src_abs.is_dir():
                parts = PurePosixPath(src_rel).parts
                target_dir_rel = f"movies/{clean_folder}"
                if len(parts) == 2 and not (media_root / target_dir_rel).exists():
                    operations.append(
                        PlannedOperation(
                            op="rename_dir", src=src_rel, dst=target_dir_rel, reason=reason
                        )
                    )
                    seen_srcs.add(src_rel)
                else:
                    # Nested subdir or target movie dir already exists: move files inside it
                    for child in sorted(src_abs.rglob("*"), key=lambda p: p.as_posix().lower()):
                        if child.is_file() and not child.name.startswith("."):
                            child_rel = child.relative_to(media_root).as_posix()
                            if child_rel in seen_srcs:
                                continue
                            operations.append(
                                PlannedOperation(
                                    op="move_file",
                                    src=child_rel,
                                    dst=f"{target_dir_rel}/{child.name}",
                                    reason=reason,
                                )
                            )
                            seen_srcs.add(child_rel)

        elif effective_type == "show":
            show_folder = _match_existing_show_folder(clean_folder, snapshot)
            if src_abs.is_file():
                if intent.season is None:
                    warnings.append(
                        f"Skipped '{src_rel}': AI did not determine season number for show episode."
                    )
                    continue
                season_folder = _resolve_season_folder(
                    show_folder, intent.season, snapshot, season_pad_width, intent.pad_season
                )
                dst_rel = f"shows/{show_folder}/{season_folder}/{src_abs.name}"
                operations.append(
                    PlannedOperation(op="move_file", src=src_rel, dst=dst_rel, reason=reason)
                )
                seen_srcs.add(src_rel)
            elif src_abs.is_dir():
                parts = PurePosixPath(src_rel).parts
                # Case A: Renaming an existing Season.N folder (e.g. Season.1 -> Season.01)
                if len(parts) == 3 and intent.season is not None and intent.pad_season:
                    season_folder = f"Season.{intent.season:0{season_pad_width}d}"
                    dst_rel = f"shows/{show_folder}/{season_folder}"
                    if dst_rel != src_rel:
                        operations.append(
                            PlannedOperation(op="rename_dir", src=src_rel, dst=dst_rel, reason=reason)
                        )
                        seen_srcs.add(src_rel)
                # Case B: Episode release subfolder under shows/<Show>/<ReleaseSubdir>
                elif len(parts) >= 3 and intent.season is not None:
                    season_folder = _resolve_season_folder(
                        show_folder, intent.season, snapshot, season_pad_width, intent.pad_season
                    )
                    target_season_rel = f"shows/{show_folder}/{season_folder}"
                    for child in sorted(src_abs.rglob("*"), key=lambda p: p.as_posix().lower()):
                        if child.is_file() and not child.name.startswith("."):
                            child_rel = child.relative_to(media_root).as_posix()
                            if child_rel in seen_srcs:
                                continue
                            operations.append(
                                PlannedOperation(
                                    op="move_file",
                                    src=child_rel,
                                    dst=f"{target_season_rel}/{child.name}",
                                    reason=reason,
                                )
                            )
                            seen_srcs.add(child_rel)
                # Case C: Non-standard top-level show directory (e.g. shows/Some Show (2025))
                elif len(parts) == 2:
                    dst_rel = f"shows/{show_folder}"
                    if dst_rel != src_rel:
                        operations.append(
                            PlannedOperation(op="rename_dir", src=src_rel, dst=dst_rel, reason=reason)
                        )
                        seen_srcs.add(src_rel)
                else:
                    warnings.append(
                        f"Skipped '{src_rel}': missing season number for show subfolder."
                    )

    # Deduplicate any subtitle files already covered when compiling
    deduped: list[PlannedOperation] = []
    seen_op_srcs: set[str] = set()
    for op in operations:
        if op.src in seen_op_srcs:
            continue
        # Avoid redundant subtitle-only ops if parent directory rename already moves them
        if op.op == "move_file" and Path(op.src).suffix.lower() in SUBTITLE_EXTENSIONS:
            pass
        seen_op_srcs.add(op.src)
        deduped.append(op)

    return MovePlan(summary=semantic.summary, operations=deduped, warnings=warnings)
