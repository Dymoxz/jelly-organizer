from pathlib import Path

from jelly_organizer.scanner import scan_library


def test_scanner_classifies_user_library_accurately(media_root: Path) -> None:
    snap = scan_library(media_root)

    assert snap.scanner_warnings == []
    assert len(snap.movies_compliant) == 9
    assert "Haul.Out.the.Halloween.2025" in snap.movies_compliant
    assert "The.12.Dates.Of.Christmas.2026" in snap.movies_compliant

    movie_anomaly_paths = {a.path: a.kind for a in snap.movies_anomalies}
    assert movie_anomaly_paths == {
        "movies/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.mkv": "loose_movie_file",
        "movies/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.nld.srt": "loose_movie_file",
        "movies/The World's Fastest Indian (2005) [720p] [BluRay] [YTS.MX]": "nonstandard_movie_dir",
        "movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]": "nonstandard_movie_dir",
    }

    show_anomaly_paths = {a.path: a.kind for a in snap.shows_anomalies}
    assert show_anomaly_paths == {
        "shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE": "nonstandard_show_subdir",
        "shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv": "loose_episode_file",
        "shows/Harry.Potter.2026/Harry.Potter.S01E02.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv": "loose_episode_file",
    }

    greys = next(
        a
        for a in snap.shows_anomalies
        if a.path == "shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE"
    )
    assert len(greys.contents) == 2
    assert snap.shows_existing["Greys.Anatomy.2005"] == ["Season.23"]
    assert snap.shows_existing["The.Bear.2022"] == ["Season.00", "Season.1", "Season.5"]
    assert snap.shows_existing["Harry.Potter.2026"] == []


def test_scanner_ignores_standard_jellyfin_extras_subdirs(media_root: Path) -> None:
    """Standard Jellyfin folders like featurettes, extras, trailers, and subs should not be flagged."""
    (media_root / "movies/Avatar.2009/Featurettes").mkdir()
    (media_root / "movies/Avatar.2009/Featurettes/making_of.mkv").write_text("x", encoding="utf-8")
    (media_root / "shows/The.Bear.2022/featurettes").mkdir()
    (media_root / "shows/The.Bear.2022/Season.1/Subs").mkdir()

    snap = scan_library(media_root)
    all_anomaly_paths = {a.path for a in snap.movies_anomalies + snap.shows_anomalies}
    assert "movies/Avatar.2009/Featurettes" not in all_anomaly_paths
    assert "shows/The.Bear.2022/featurettes" not in all_anomaly_paths
    assert "shows/The.Bear.2022/Season.1/Subs" not in all_anomaly_paths
