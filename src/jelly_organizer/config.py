from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    media_root: Path = Path("/mnt/external_hdd/jellyfin")
    data_dir: Path = Path("./data")
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout: float = 300.0
    jellyfin_url: str = "http://localhost:8096"
    jellyfin_api_key: str = ""
    season_pad_width: int = 2
    metadata_lookup_enabled: bool = True
    tmdb_api_key: str = ""
    metadata_timeout: float = 10.0
