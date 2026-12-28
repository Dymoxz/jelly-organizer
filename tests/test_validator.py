from pathlib import Path

from jelly_organizer.models import MovePlan, PlannedOperation
from jelly_organizer.validator import validate_plan


def test_validator_auto_pairs_sidecar_subtitles(media_root: Path) -> None:
    """If the LLM moves the movie video but forgets the .nld.srt, validator auto-pairs it."""
    plan = MovePlan(
        summary="Move Nightmare Before Christmas",
        operations=[
            PlannedOperation(
                op="move_file",
                src="movies/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.mkv",
                dst="movies/The.Nightmare.Before.Christmas.1993/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.mkv",
                reason="Place loose movie in dot-separated folder",
            )
        ],
    )
    validated = validate_plan(plan, media_root)

    assert len(validated.rejected) == 0
    assert len(validated.operations) == 2
    assert len(validated.auto_added_sidecars) == 1
    assert validated.auto_added_sidecars[0].src.endswith(".nld.srt")
    assert validated.auto_added_sidecars[0].dst == (
        "movies/The.Nightmare.Before.Christmas.1993/"
        "The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.nld.srt"
    )


def test_validator_blocks_unsafe_paths_and_overwrites(media_root: Path) -> None:
    plan = MovePlan(
        summary="Bad operations",
        operations=[
            # Path traversal
            PlannedOperation(
                op="move_file",
                src="movies/../music/Music/Bill Withers/Ain't No Sunshine.mp3",
                dst="movies/Bill.Withers.1971/Ain't No Sunshine.mp3",
                reason="escape attempt",
            ),
            # Out of scope (music/)
            PlannedOperation(
                op="rename_dir",
                src="music/Music",
                dst="music/Clean.Music.2020",
                reason="touching music",
            ),
            # Filename rename violation
            PlannedOperation(
                op="move_file",
                src="shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                dst="shows/Harry.Potter.2026/Season.01/Harry Potter S01E01.mkv",
                reason="should not rename original file",
            ),
            # Overwrite existing directory
            PlannedOperation(
                op="rename_dir",
                src="movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]",
                dst="movies/Avatar.2009",
                reason="collision",
            ),
            # Bad target folder naming (spaces & brackets)
            PlannedOperation(
                op="rename_dir",
                src="movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]",
                dst="movies/White Christmas (1954)",
                reason="wrong convention",
            ),
        ],
    )
    validated = validate_plan(plan, media_root)

    assert len(validated.operations) == 0
    assert len(validated.rejected) == 5


def test_validator_rejects_conflicting_rename_dir_and_child_move(media_root: Path) -> None:
    plan = MovePlan(
        summary="Conflicting ops",
        operations=[
            PlannedOperation(
                op="rename_dir",
                src="movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]",
                dst="movies/White.Christmas.1954",
                reason="rename folder",
            ),
            PlannedOperation(
                op="move_file",
                src="movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]/White.Christmas.1954.720p.BluRay.x264-[YTS.AM].mp4",
                dst="movies/White.Christmas.1954/White.Christmas.1954.720p.BluRay.x264-[YTS.AM].mp4",
                reason="conflicting child move",
            ),
        ],
    )
    validated = validate_plan(plan, media_root)

    assert len(validated.operations) == 1
    assert validated.operations[0].op == "rename_dir"
    assert len(validated.rejected) == 1
    assert "Conflicts with rename_dir" in validated.rejected[0].message
