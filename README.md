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

## Deploying via Dockge (Zero Git Clone Needed)

1. In **Dockge**, click **+ Compose** and create a stack named `jelly-organizer`.
2. Paste the contents of [`docker-compose.yml`](docker-compose.yml) into the Compose editor.
3. Paste your settings into Dockge's **`.env`** panel (see `.env.example`):
   ```env
   MEDIA_ROOT=/mnt/external_hdd/jellyfin
   PUID=1000
   PGID=1000
   OLLAMA_MODEL=qwen2.5:7b
   JELLYFIN_URL=http://host.docker.internal:8096
   JELLYFIN_API_KEY=your-jellyfin-api-key
   METADATA_LOOKUP_ENABLED=true
   TMDB_API_KEY=
   ```
4. Click **Deploy** — Dockge pulls `ghcr.io/dymoxz/jelly-organizer:latest`, starts Ollama, and `ollama-init` automatically pulls `qwen2.5:7b` on first boot.
5. *(Optional)* Add a 1-line alias to `~/.bashrc` on `home-server-dkw` so you can just type `jelly-org` over SSH:
   ```bash
   echo "alias jelly-org='docker exec -it jelly-organizer jelly-org'" >> ~/.bashrc
   source ~/.bashrc
   ```

### Updating Later in Dockge
Just click **Update** in Dockge (GitHub Actions automatically rebuilds `ghcr.io/dymoxz/jelly-organizer:latest` on every push to `main`).

## Usage

```bash
# Check Ollama, media mount, and Jellyfin connectivity
jelly-org status

# Inspect what the scanner detects (no AI call)
jelly-org scan

# One-word shortcut to organize all new movies and shows (shows preview & asks [y/N])
jelly-org fix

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
