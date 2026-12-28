from __future__ import annotations

from pathlib import Path, PurePosixPath

from jelly_organizer.models import MovePlan, PlannedOperation, ValidatedPlan, ValidationIssue
from jelly_organizer.scanner import (
    CLEAN_SEASON_RE,
    CLEAN_TITLE_YEAR_RE,
    SUBTITLE_EXTENSIONS,
    VIDEO_EXTENSIONS,
)

ALLOWED_TOP_DIRS = frozenset({"movies", "shows"})


def _normalize_rel(raw: str) -> str | None:
    """Normalize a relative POSIX path, rejecting absolute paths or traversal attempts."""
    if not raw or raw.startswith("/") or "\\" in raw:
        return None
    cleaned = raw.lstrip("./") if raw.startswith("./") else raw
    pure = PurePosixPath(cleaned)
    if not pure.parts or any(part in ("", ".", "..") for part in pure.parts):
        return None
    if pure.parts[0] not in ALLOWED_TOP_DIRS:
        return None
    return pure.as_posix()


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _validate_target_convention(op: PlannedOperation, dst_rel: str) -> str | None:
    parts = PurePosixPath(dst_rel).parts
    section = parts[0]

    if op.op == "move_file":
        if section == "movies":
            if len(parts) != 3:
                return f"Movie destination must be movies/<Title.Year>/<file>, got '{dst_rel}'"
            if not CLEAN_TITLE_YEAR_RE.match(parts[1]):
                return f"Movie folder '{parts[1]}' does not match dot-separated Title.YYYY format"
        elif section == "shows":
            if len(parts) != 4:
                return (
                    f"Show destination must be shows/<Show.Year>/<Season.NN>/<file>, got '{dst_rel}'"
                )
            if not CLEAN_TITLE_YEAR_RE.match(parts[1]):
                return f"Show folder '{parts[1]}' does not match dot-separated Title.YYYY format"
            if not CLEAN_SEASON_RE.match(parts[2]):
                return f"Season folder '{parts[2]}' does not match Season.NN format"
    elif op.op == "rename_dir":
        if section == "movies":
            if len(parts) != 2:
                return f"Movie rename_dir must target movies/<Title.Year>, got '{dst_rel}'"
            if not CLEAN_TITLE_YEAR_RE.match(parts[1]):
                return f"Movie folder '{parts[1]}' does not match dot-separated Title.YYYY format"
        elif section == "shows":
            if len(parts) == 2:
                if not CLEAN_TITLE_YEAR_RE.match(parts[1]):
                    return f"Show folder '{parts[1]}' does not match dot-separated Title.YYYY format"
            elif len(parts) == 3:
                if not CLEAN_TITLE_YEAR_RE.match(parts[1]):
                    return f"Show folder '{parts[1]}' does not match dot-separated Title.YYYY format"
                if not CLEAN_SEASON_RE.match(parts[2]):
                    return f"Season folder '{parts[2]}' does not match Season.NN format"
            else:
                return (
                    f"Show rename_dir must target shows/<Show.Year> or "
                    f"shows/<Show.Year>/<Season.NN>, got '{dst_rel}'"
                )

    return None


def _find_matching_sidecars(video_abs: Path) -> list[Path]:
    """Find subtitle files in the same directory matching video_abs's stem (including lang tags)."""
    stem = video_abs.stem
    prefix = f"{stem}."
    matches: list[Path] = []
    if not video_abs.parent.exists():
        return matches

    for sibling in sorted(video_abs.parent.iterdir(), key=lambda p: p.name.lower()):
        if sibling == video_abs or not sibling.is_file():
            continue
        if sibling.suffix.lower() not in SUBTITLE_EXTENSIONS:
            continue
        if sibling.stem == stem or sibling.name.startswith(prefix):
            matches.append(sibling)
    return matches


def validate_plan(plan: MovePlan, media_root: Path) -> ValidatedPlan:
    """Deterministically validate an LLM MovePlan and auto-pair missing subtitle sidecars."""
    accepted: list[PlannedOperation] = []
    rejected: list[ValidationIssue] = []
    warnings = list(plan.warnings)
    auto_added: list[PlannedOperation] = []

    seen_srcs: set[str] = set()
    seen_dsts: set[str] = set()
    rename_dir_srcs: list[PurePosixPath] = []

    for raw_op in plan.operations:
        src_rel = _normalize_rel(raw_op.src)
        dst_rel = _normalize_rel(raw_op.dst)
        if src_rel is None:
            rejected.append(
                ValidationIssue(
                    operation=raw_op,
                    message=f"Rejected unsafe or out-of-scope source path: '{raw_op.src}'",
                )
            )
            continue
        if dst_rel is None:
            rejected.append(
                ValidationIssue(
                    operation=raw_op,
                    message=f"Rejected unsafe or out-of-scope destination path: '{raw_op.dst}'",
                )
            )
            continue

        if src_rel == dst_rel:
            warnings.append(f"Skipped no-op: '{src_rel}' is already at target path.")
            continue

        src_section = PurePosixPath(src_rel).parts[0]
        dst_section = PurePosixPath(dst_rel).parts[0]
        if src_section != dst_section:
            rejected.append(
                ValidationIssue(
                    operation=raw_op,
                    message=(
                        f"Refusing cross-library move from '{src_section}/' to '{dst_section}/': "
                        f"'{src_rel}' -> '{dst_rel}'"
                    ),
                )
            )
            continue

        op = PlannedOperation(op=raw_op.op, src=src_rel, dst=dst_rel, reason=raw_op.reason)
        src_abs = media_root / src_rel
        dst_abs = media_root / dst_rel

        allowed_src_root = media_root / PurePosixPath(src_rel).parts[0]
        allowed_dst_root = media_root / PurePosixPath(dst_rel).parts[0]

        if not _is_within(src_abs, allowed_src_root):
            rejected.append(
                ValidationIssue(operation=op, message=f"Source escapes media jail: '{src_rel}'")
            )
            continue
        if not _is_within(dst_abs.parent, allowed_dst_root):
            rejected.append(
                ValidationIssue(operation=op, message=f"Destination escapes media jail: '{dst_rel}'")
            )
            continue

        if not src_abs.exists():
            rejected.append(
                ValidationIssue(operation=op, message=f"Source does not exist: '{src_rel}'")
            )
            continue

        if op.op == "move_file":
            if not src_abs.is_file():
                rejected.append(
                    ValidationIssue(
                        operation=op, message=f"move_file source is not a file: '{src_rel}'"
                    )
                )
                continue
            if PurePosixPath(src_rel).name != PurePosixPath(dst_rel).name:
                rejected.append(
                    ValidationIssue(
                        operation=op,
                        message=(
                            f"Filename must be preserved verbatim ('{PurePosixPath(src_rel).name}' "
                            f"!= '{PurePosixPath(dst_rel).name}')"
                        ),
                    )
                )
                continue
        elif op.op == "rename_dir":
            if not src_abs.is_dir():
                rejected.append(
                    ValidationIssue(
                        operation=op, message=f"rename_dir source is not a directory: '{src_rel}'"
                    )
                )
                continue

        convention_err = _validate_target_convention(op, dst_rel)
        if convention_err:
            rejected.append(ValidationIssue(operation=op, message=convention_err))
            continue

        if dst_abs.exists():
            rejected.append(
                ValidationIssue(
                    operation=op,
                    message=f"Destination already exists (refusing to overwrite): '{dst_rel}'",
                )
            )
            continue

        if src_rel in seen_srcs:
            rejected.append(
                ValidationIssue(operation=op, message=f"Duplicate source in plan: '{src_rel}'")
            )
            continue
        if dst_rel in seen_dsts:
            rejected.append(
                ValidationIssue(operation=op, message=f"Duplicate destination in plan: '{dst_rel}'")
            )
            continue

        seen_srcs.add(src_rel)
        seen_dsts.add(dst_rel)
        if op.op == "rename_dir":
            rename_dir_srcs.append(PurePosixPath(src_rel))
        accepted.append(op)

    # Reject operations whose source lies inside a directory that is also being renamed in the same plan
    if rename_dir_srcs:
        filtered: list[PlannedOperation] = []
        for op in accepted:
            src_p = PurePosixPath(op.src)
            conflict = next(
                (r for r in rename_dir_srcs if r != src_p and r in src_p.parents),
                None,
            )
            if conflict is not None:
                rejected.append(
                    ValidationIssue(
                        operation=op,
                        message=(
                            f"Conflicts with rename_dir on parent directory '{conflict.as_posix()}'; "
                            "run in a second pass or use move_file directly."
                        ),
                    )
                )
                seen_srcs.discard(op.src)
                seen_dsts.discard(op.dst)
            else:
                filtered.append(op)
        accepted = filtered

    # Auto-pair matching subtitle sidecars for any video move_file not already included
    for op in list(accepted):
        if op.op != "move_file":
            continue
        src_abs = media_root / op.src
        if src_abs.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        dst_parent_rel = PurePosixPath(op.dst).parent
        for sidecar_abs in _find_matching_sidecars(src_abs):
            sidecar_src_rel = sidecar_abs.relative_to(media_root).as_posix()
            sidecar_dst_rel = (dst_parent_rel / sidecar_abs.name).as_posix()
            if sidecar_src_rel in seen_srcs or sidecar_dst_rel in seen_dsts:
                continue
            if (media_root / sidecar_dst_rel).exists():
                warnings.append(
                    f"Sidecar '{sidecar_src_rel}' skipped because '{sidecar_dst_rel}' already exists."
                )
                continue
            paired = PlannedOperation(
                op="move_file",
                src=sidecar_src_rel,
                dst=sidecar_dst_rel,
                reason=f"Auto-paired subtitle sidecar for {src_abs.name}",
            )
            seen_srcs.add(sidecar_src_rel)
            seen_dsts.add(sidecar_dst_rel)
            accepted.append(paired)
            auto_added.append(paired)

    return ValidatedPlan(
        summary=plan.summary,
        operations=accepted,
        warnings=warnings,
        rejected=rejected,
        auto_added_sidecars=auto_added,
    )
