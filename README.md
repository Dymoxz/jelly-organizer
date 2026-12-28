# jelly-organizer

Local AI-assisted media organizer for Jellyfin (`movies/` and `shows/`), designed to run on a home server (Intel NUC12WSKi7) with **Ollama** + a deterministic Python safety engine.

## How It Works

1. **Scanner** inspects `movies/` and `shows/` and separates already-clean directories from loose files or non-standard release folders.
2. **Local LLM (Ollama)** parses your natural-language prompt and messy filenames into compact semantic intents (`title`, `season`, `year`).
3. **Free Release-Year Resolver** automatically fills in missing years (e.g. a brand-new `shows/Harry.Potter.S01E01...mkv` before a show folder exists) using a 4-tier free waterfall:
   - Existing local folders → **Jellyfin RemoteSearch** (reuses `JELLYFIN_API_KEY`) → optional **TMDB** (`TMDB_API_KEY`) → zero-key **TVMaze** (shows) & **Wikidata** (movies).
   - Uses streaming/network hints (`HMAX`, `ATV`, `AMZN`, `NF`, `DSNP`) to disambiguate remakes and displays lookup provenance in the preview table.
4. **Validator** enforces strict safety rules:
   - Jail-checked paths strictly inside `movies/` and `shows/` (never touches `music/` or outside paths)
   - No silent overwrites and no cross-library moves (`movies/` stays in `movies/`, `shows/` stays in `shows/`)
   - Original video & subtitle filenames preserved verbatim
   - Automatic sidecar subtitle pairing (`.srt`, `.nld.srt`, `.ass`, `.vtt`, etc.)
5. **Dry-Run Preview & Confirmation** renders a colorized diff table and waits for `[y/N]` before moving anything.
6. **Executor & Undo Log** executes direct moves, cleans up emptied release folders, records a reversible transaction in `data/history/`, and triggers a Jellyfin `/Library/Refresh` scan.

## Naming Convention

- **Movies**: `movies/Movie.Title.YYYY/<original_filename.ext>`
- **Shows**: `shows/Show.Title.YYYY/Season.01/<original_filename.ext>` (reuses existing `Season.1` if already present unless you ask to normalize)
- Punctuation/apostrophes are omitted from folder names (e.g., `Hes.Just.Not.That.Into.You.2009`, `The.Worlds.Fastest.Indian.2005`).

## Deploying on `home-server-dkw`

1. SSH into `home-server-dkw` and clone the repository:
   ```bash
   git clone https://github.com/Dymoxz/jelly-organizer.git ~/jelly-organizer
   cd ~/jelly-organizer
   ```

2. Configure `.env`:
   ```bash
   cp .env.example .env
   mkdir -p data
   # Edit .env to set JELLYFIN_API_KEY (Dashboard -> API Keys) and verify MEDIA_ROOT / PUID / PGID
   nano .env
   ```

3. Start Ollama, pull the model, and build the organizer container:
   ```bash
   docker compose up -d ollama
   docker compose exec ollama ollama pull qwen2.5:7b
   docker compose build organizer
   ```

4. Make the `jelly-org` shortcut available everywhere over SSH:
   ```bash
   chmod +x ~/jelly-organizer/scripts/jelly-org
   sudo ln -sf ~/jelly-organizer/scripts/jelly-org /usr/local/bin/jelly-org
   ```

### Updating Later
```bash
cd ~/jelly-organizer && git pull && docker compose build organizer
```

## Usage

```bash
# Check Ollama, media mount, and Jellyfin connectivity
jelly-org status

# Inspect what the scanner detects (no AI call)
jelly-org scan

# Natural-language one-shot command (shows dry-run table & asks [y/N])
jelly-org "please make sure all new shows and movies are in correctly formatted directories"

# Dry-run only (never prompts to apply)
jelly-org ask --dry-run "organize new movies and shows"

# Interactive chat session to refine plans before applying
jelly-org chat

# Undo the most recent applied run
jelly-org undo
```

## Extending Later (Telegram / Discord / Web)

All planning, validation, execution, undo, and Jellyfin logic lives in `jelly_organizer.service.OrganizerService`, cleanly decoupled from the Typer CLI. Adding a Telegram or Discord bot later only requires writing a thin adapter calling `service.propose(...)`, `service.apply(...)`, and `service.undo(...)`.
