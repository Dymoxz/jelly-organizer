from pathlib import Path

from jelly_organizer.compiler import compile_semantic_plan, format_dot_title_year
from jelly_organizer.models import OrganizeIntent, SemanticPlan
from jelly_organizer.scanner import scan_library
from jelly_organizer.validator import validate_plan


def test_format_dot_title_year_matches_user_convention() -> None:
    assert format_dot_title_year("The World's Fastest Indian", 2005) == "The.Worlds.Fastest.Indian.2005"
    assert format_dot_title_year("He's Just Not That Into You", 2009) == "Hes.Just.Not.That.Into.You.2009"
    assert format_dot_title_year("Spider-Man: Brand New Day", 2026) == "Spider.Man.Brand.New.Day.2026"
    assert format_dot_title_year("Grey's Anatomy", 2005) == "Greys.Anatomy.2005"
    assert format_dot_title_year("JFK 1991", 1991) == "JFK.1991"


def test_compile_semantic_plan_handles_all_user_anomalies(media_root: Path) -> None:
    snap = scan_library(media_root)
    semantic = SemanticPlan(
        summary="Organize movies and shows",
        items=[
            OrganizeIntent(
                src="movies/The Nightmare Before Christmas 1993 1080p BluRay HEVC x265 5.1 BONE.mkv",
                media_type="movie",
                title="The Nightmare Before Christmas",
                year=1993,
            ),
            OrganizeIntent(
                src="movies/The World's Fastest Indian (2005) [720p] [BluRay] [YTS.MX]",
                media_type="movie",
                title="The World's Fastest Indian",
                year=2005,
            ),
            OrganizeIntent(
                src="movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]",
                media_type="movie",
                title="White Christmas",
                year=1954,
            ),
            OrganizeIntent(
                src="shows/Greys.Anatomy.2005/Greys.Anatomy.S23E06.1080p.x265-ELiTE",
                media_type="show",
                title="Grey's Anatomy",
                year=2005,
                season=23,
            ),
            OrganizeIntent(
                src="shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                media_type="show",
                title="Harry Potter",
                year=2026,
                season=1,
            ),
            OrganizeIntent(
                src="shows/Harry.Potter.2026/Harry.Potter.S01E02.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                media_type="show",
                title="Harry Potter",
                year=2026,
                season=1,
            ),
        ],
    )

    move_plan = compile_semantic_plan(semantic, snap, media_root)
    validated = validate_plan(move_plan, media_root)

    assert len(validated.rejected) == 0
    # 1 Nightmare mkv + 1 auto-paired Nightmare .nld.srt + 2 YTS rename_dir
    # + 2 Greys files unpacked (.mkv + .nld.srt) + 2 Harry Potter episodes = 8 ops
    assert len(validated.operations) == 8
    dsts = {op.dst for op in validated.operations}
    assert "movies/The.Worlds.Fastest.Indian.2005" in dsts
    assert "movies/White.Christmas.1954" in dsts
    assert "shows/Greys.Anatomy.2005/Season.23/Greys.Anatomy.S23E06.1080p.x265-ELiTE.mkv" in dsts
    assert "shows/Greys.Anatomy.2005/Season.23/Greys.Anatomy.S23E06.1080p.x265-ELiTE.nld.srt" in dsts
    assert (
        "shows/Harry.Potter.2026/Season.01/"
        "Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv"
    ) in dsts


def test_compile_resolves_numeric_anomaly_ids(media_root: Path) -> None:
    snap = scan_library(media_root)
    # Anomaly 5 in fixture order is Greys.Anatomy.S23E06 subdir (after 4 movie anomalies)
    semantic = SemanticPlan(
        summary="Fix Grey's Anatomy by ID",
        items=[
            OrganizeIntent(
                id=5,
                media_type="show",
                title="Grey's Anatomy",
                year=2005,
                season=23,
            )
        ],
    )
    move_plan = compile_semantic_plan(semantic, snap, media_root)
    assert len(move_plan.operations) == 2
    assert all(op.dst.startswith("shows/Greys.Anatomy.2005/Season.23/") for op in move_plan.operations)


def test_compile_locks_media_type_to_source_library_section(media_root: Path) -> None:
    """Even if a small LLM mis-tags a movie in movies/ as media_type='show', keep it in movies/."""
    snap = scan_library(media_root)
    semantic = SemanticPlan(
        summary="Organize White Christmas",
        items=[
            OrganizeIntent(
                src="movies/White Christmas (1954) [BluRay] [720p] [YTS.AM]",
                media_type="show",  # deliberate small-model mistake
                title="White Christmas",
                year=1954,
            )
        ],
    )
    move_plan = compile_semantic_plan(semantic, snap, media_root)
    assert len(move_plan.operations) == 1
    assert move_plan.operations[0].dst == "movies/White.Christmas.1954"


def test_compile_reuses_existing_unpadded_season_folder(media_root: Path) -> None:
    # Drop a loose S01E02 episode into The.Bear.2022 (which already has Season.1)
    loose = media_root / "shows/The.Bear.2022/The.Bear.S01E02.1080p.mkv"
    loose.write_text("ep2", encoding="utf-8")

    snap = scan_library(media_root)
    semantic = SemanticPlan(
        summary="Move The Bear S01E02",
        items=[
            OrganizeIntent(
                src="shows/The.Bear.2022/The.Bear.S01E02.1080p.mkv",
                media_type="show",
                title="The Bear",
                year=2022,
                season=1,
            )
        ],
    )
    move_plan = compile_semantic_plan(semantic, snap, media_root)
    assert len(move_plan.operations) == 1
    assert move_plan.operations[0].dst == "shows/The.Bear.2022/Season.1/The.Bear.S01E02.1080p.mkv"


def test_organize_intent_tolerates_llm_media_type_and_string_variants() -> None:
    """Models may return 'episode', 'series', null, or string years/seasons; should never crash."""
    plan = SemanticPlan.model_validate(
        {
            "summary": "Fix episodes",
            "items": [
                {
                    "id": 6,
                    "media_type": "episode",
                    "title": "Harry Potter",
                    "year": "2026",
                    "season": "Season 01",
                },
                {
                    "id": 7,
                    "media_type": None,
                    "title": "Harry Potter",
                    "year": "",
                    "season": "01",
                },
            ],
        }
    )
    assert plan.items[0].media_type == "show"
    assert plan.items[0].year == 2026
    assert plan.items[0].season == 1
    assert plan.items[1].media_type == ""
    assert plan.items[1].year is None
    assert plan.items[1].season == 1
