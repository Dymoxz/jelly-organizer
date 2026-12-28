from pathlib import Path

from jelly_organizer.executor import PlanExecutor
from jelly_organizer.models import MovePlan, PlannedOperation
from jelly_organizer.scanner import scan_library
from jelly_organizer.validator import validate_plan


def _snapshot_tree(root: Path) -> dict[str, str]:
    """Capture every file path and its content relative to root for bit-for-bit verification."""
    return {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_executor_apply_and_full_undo_roundtrip(media_root: Path, tmp_path: Path) -> None:
    before_files = _snapshot_tree(media_root)

    raw_plan = MovePlan(
        summary="Organize all loose and non-standard movies and shows.",
        operations=[
            PlannedOperation(
                op="move_file",
                src="movies/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.mkv",
                dst="movies/The.Nightmare.Before.Christmas.1993/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.mkv",
                reason="Put loose movie in dot-separated folder",
            ),
            PlannedOperation(
                op="rename_dir",
                src="movies/The World's Fastest Indian (2005) [720p] [BluRay] [YTS.MX]",
                dst="movies/The.Worlds.Fastest.Indian.2005",
                reason="Normalize YTS folder name",
            ),
            PlannedOperation(
                op="rename_dir",
                src="movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]",
                dst="movies/White.Christmas.1954",
                reason="Normalize YTS folder name",
            ),
            PlannedOperation(
                op="move_file",
                src="shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE/Greys.Anatomy.S23E06.1080p.x265-ELiTE.mkv",
                dst="shows/Greys.Anatomy.2005/Season.23/Greys.Anatomy.S23E06.1080p.x265-ELiTE.mkv",
                reason="Unpack episode into existing Season.23",
            ),
            PlannedOperation(
                op="move_file",
                src="shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                dst="shows/Harry.Potter.2026/Season.01/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                reason="Move loose S01E01 into Season.01",
            ),
            PlannedOperation(
                op="move_file",
                src="shows/Harry.Potter.2026/Harry.Potter.S01E02.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                dst="shows/Harry.Potter.2026/Season.01/Harry.Potter.S01E02.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                reason="Move loose S01E02 into Season.01",
            ),
        ],
    )

    validated = validate_plan(raw_plan, media_root)
    assert len(validated.rejected) == 0
    # 6 explicit ops + 2 auto-paired .nld.srt sidecars (Nightmare Before Christmas + Grey's Anatomy)
    assert len(validated.auto_added_sidecars) == 2
    assert len(validated.operations) == 8

    executor = PlanExecutor(media_root=media_root, data_dir=tmp_path / "data")
    record = executor.apply(validated, prompt="organize everything")

    # After applying, scanner should report ZERO anomalies!
    after_snap = scan_library(media_root)
    assert after_snap.total_anomalies == 0
    assert (media_root / "movies/The.Nightmare.Before.Christmas.1993/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.nld.srt").exists()
    assert (media_root / "shows/Greys.Anatomy.2005/Season.23/Greys.Anatomy.S23E06.1080p.x265-ELiTE.nld.srt").exists()
    assert not (media_root / "shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE").exists()
    assert "shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE" in record.removed_empty_dirs

    # Undo should restore the exact original directory tree bit-for-bit
    undone = executor.undo(record.run_id)
    assert undone.undone is True
    assert _snapshot_tree(media_root) == before_files
    assert not (media_root / "movies/The.Nightmare.Before.Christmas.1993").exists()
    assert not (media_root / "shows/Harry.Potter.2026/Season.01").exists()
