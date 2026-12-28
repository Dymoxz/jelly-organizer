from __future__ import annotations

import re
from pathlib import Path

from jelly_organizer.models import AnomalyItem, LibrarySnapshot

CLEAN_TITLE_YEAR_RE = re.compile(r"^[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*\.(?:19|20)\d{2}$")
CLEAN_SEASON_RE = re.compile(r"^Season\.\d{1,2}$")

# Standard Jellyfin extras & subtitle subdirectories (matched case-insensitively)
JELLYFIN_STANDARD_SUBDIRS = frozenset(
    {
        "featurettes",
        "extras",
        "trailers",
        "behind the scenes",
        "deleted scenes",
        "interviews",
        "scenes",
        "samples",
        "shorts",
        "other",
        "specials",
        "theme-music",
        "backdrops",
        "extrafanart",
        "subs",
        "subtitles",
    }
)

VIDEO_EXTENSIONS = frozenset({".mkv", ".mp4", ".avi", ".mov", ".m4v", ".wmv", ".ts", ".webm"})
SUBTITLE_EXTENSIONS = frozenset({".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup"})
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS


def _rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _is_hidden(path: Path) -> bool:
    return path.name.startswith(".")


def _list_contents(directory: Path, root: Path, max_depth: int = 2) -> list[str]:
    """Collect relative paths of files under directory up to max_depth."""
    items: list[str] = []

    def _walk(curr: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = sorted(curr.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for entry in entries:
            if _is_hidden(entry):
                continue
            if entry.is_file():
                items.append(_rel_posix(entry, root))
            elif entry.is_dir():
                if depth == max_depth:
                    items.append(_rel_posix(entry, root) + "/")
                else:
                    _walk(entry, depth + 1)

    _walk(directory, 1)
    return items


def scan_library(media_root: Path) -> LibrarySnapshot:
    """Scan media_root/{movies,shows} and classify compliant folders vs anomalies."""
    snapshot = LibrarySnapshot()

    movies_dir = media_root / "movies"
    shows_dir = media_root / "shows"

    if not movies_dir.exists():
        snapshot.scanner_warnings.append(f"Movies directory not found: {movies_dir}")
    else:
        for entry in sorted(movies_dir.iterdir(), key=lambda p: p.name.lower()):
            if _is_hidden(entry):
                continue
            if entry.is_file():
                snapshot.movies_anomalies.append(
                    AnomalyItem(
                        kind="loose_movie_file",
                        path=_rel_posix(entry, media_root),
                    )
                )
            elif entry.is_dir():
                if CLEAN_TITLE_YEAR_RE.match(entry.name):
                    snapshot.movies_compliant.append(entry.name)
                    # Flag unexpected subdirectories inside an otherwise clean movie folder
                    for child in sorted(entry.iterdir(), key=lambda p: p.name.lower()):
                        if _is_hidden(child):
                            continue
                        if child.is_dir() and child.name.lower() not in JELLYFIN_STANDARD_SUBDIRS:
                            snapshot.movies_anomalies.append(
                                AnomalyItem(
                                    kind="nested_movie_subdir",
                                    path=_rel_posix(child, media_root),
                                    contents=_list_contents(child, media_root),
                                )
                            )
                else:
                    snapshot.movies_anomalies.append(
                        AnomalyItem(
                            kind="nonstandard_movie_dir",
                            path=_rel_posix(entry, media_root),
                            contents=_list_contents(entry, media_root),
                        )
                    )

    if not shows_dir.exists():
        snapshot.scanner_warnings.append(f"Shows directory not found: {shows_dir}")
    else:
        for show_entry in sorted(shows_dir.iterdir(), key=lambda p: p.name.lower()):
            if _is_hidden(show_entry):
                continue
            if show_entry.is_file():
                snapshot.shows_anomalies.append(
                    AnomalyItem(
                        kind="loose_show_file",
                        path=_rel_posix(show_entry, media_root),
                    )
                )
                continue
            if not show_entry.is_dir():
                continue

            seasons: list[str] = []
            if not CLEAN_TITLE_YEAR_RE.match(show_entry.name):
                snapshot.shows_anomalies.append(
                    AnomalyItem(
                        kind="nonstandard_show_dir",
                        path=_rel_posix(show_entry, media_root),
                        contents=_list_contents(show_entry, media_root, max_depth=3),
                    )
                )

            for child in sorted(show_entry.iterdir(), key=lambda p: p.name.lower()):
                if _is_hidden(child):
                    continue
                if child.is_file():
                    snapshot.shows_anomalies.append(
                        AnomalyItem(
                            kind="loose_episode_file",
                            path=_rel_posix(child, media_root),
                        )
                    )
                elif child.is_dir():
                    if CLEAN_SEASON_RE.match(child.name):
                        seasons.append(child.name)
                        # Check for nested release subdirs inside a season folder
                        for sub in sorted(child.iterdir(), key=lambda p: p.name.lower()):
                            if (
                                not _is_hidden(sub)
                                and sub.is_dir()
                                and sub.name.lower() not in JELLYFIN_STANDARD_SUBDIRS
                            ):
                                snapshot.shows_anomalies.append(
                                    AnomalyItem(
                                        kind="nonstandard_show_subdir",
                                        path=_rel_posix(sub, media_root),
                                        contents=_list_contents(sub, media_root),
                                    )
                                )
                    elif child.name.lower() not in JELLYFIN_STANDARD_SUBDIRS:
                        snapshot.shows_anomalies.append(
                            AnomalyItem(
                                kind="nonstandard_show_subdir",
                                path=_rel_posix(child, media_root),
                                contents=_list_contents(child, media_root),
                            )
                        )

            snapshot.shows_existing[show_entry.name] = seasons

    return snapshot
