from __future__ import annotations

from pathlib import Path

import pytest


def create_user_library_fixture(root: Path) -> Path:
    """Create a realistic mock filesystem reproducing the user's exact Jellyfin tree."""
    files = [
        # Compliant movies
        "movies/Haul.Out.the.Halloween.2025/Haul Out the Halloween 2025 1080p WEB-DL HEVC x265 BONE.mkv",
        "movies/A.Danish.Christmas.2026/A Danish Christmas 2026 1080p WEB-DL HEVC x265 5.1 BONE.mkv",
        "movies/Avatar.2009/Avatar.2009.EXTENDED.1080p.BluRay.10bit.HEVC.6CH.MkvCage.ws.mkv",
        "movies/Black.Panther.2018/Black.Panther.2018.REPACK.1080p.BluRay.AC3.6CH.MkvCage.Com.mkv",
        "movies/Hes.Just.Not.That.Into.You.2009/Hes Just Not That Into You 2009 1080p BluRay x265-YAWNTiC.mkv",
        "movies/JFK.1991/JFK 1991 Remastered 1080p BluRay HEVC x265 5.1 BONE.mkv",
        "movies/Spider.Man.Brand.New.Day.2026/Spider-Man.Brand.New.Day.2026.1080p.AMZN.WEB-DL.DDP5.1.H.264-KyoGo.mkv",
        "movies/The.12.Dates.Of.Christmas.2026/The 12 Dates Of Christmas 2026 1080p WEB-DL HEVC x265 5.1 BONE.mkv",
        "movies/The.Odyssey.2026/The Odyssey 2026.mkv",
        # Anomalous movies: loose movie + Dutch subtitle
        "movies/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.mkv",
        "movies/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.nld.srt",
        # Anomalous movies: non-standard YTS release directories
        "movies/The World's Fastest Indian (2005) [720p] [BluRay] [YTS.MX]/The.World's.Fastest.Indian.2005.720p.BluRay.x264.AAC-[YTS.MX].mp4",
        "movies/The World's Fastest Indian (2005) [720p] [BluRay] [YTS.MX]/The.World's.Fastest.Indian.2005.720p.BluRay.x264.AAC-[YTS.MX].srt",
        "movies/The World's Fastest Indian (2005) [720p] [BluRay] [YTS.MX]/www.YTS.MX.jpg",
        "movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]/White.Christmas.1954.720p.BluRay.x264-[YTS.AM].mp4",
        # Music (must NEVER be touched)
        "music/Music/Bill Withers/Ain't No Sunshine.mp3",
        # Compliant shows
        "shows/Avatar.The.Last.Airbender.2005/Season.1/Avatar.S01E01.mkv",
        "shows/Avatar.The.Last.Airbender.2005/Season.2/Avatar.S02E01.mkv",
        "shows/The.Bear.2022/Season.00/The.Bear.S00E01.mkv",
        "shows/The.Bear.2022/Season.1/The.Bear.S01E01.mkv",
        "shows/The.Bear.2022/Season.5/The.Bear.S05E01.mkv",
        # Anomalous shows: episode release subfolder under Greys.Anatomy.2005
        "shows/Greys.Anatomy.2005/Season.23/Greys.Anatomy.S23E05.1080p.x265-ELiTE.mkv",
        "shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE/Greys.Anatomy.S23E06.1080p.x265-ELiTE.mkv",
        "shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE/Greys.Anatomy.S23E06.1080p.x265-ELiTE.nld.srt",
        # Anomalous shows: loose episodes directly under Harry.Potter.2026
        "shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
        "shows/Harry.Potter.2026/Harry.Potter.S01E02.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
    ]

    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"dummy:{rel}", encoding="utf-8")

    return root


@pytest.fixture
def media_root(tmp_path: Path) -> Path:
    return create_user_library_fixture(tmp_path / "jellyfin")
