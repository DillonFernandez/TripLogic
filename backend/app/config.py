"""Loads and checks the backend settings from the environment."""

from functools import lru_cache
import os
from pathlib import Path

from pydantic import (
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
)
from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)

BACKEND_DIRECTORY = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    app_name: str = Field(
        default="Trip Logic API",
        validation_alias="APP_NAME",
    )

    environment: str = Field(
        default="development",
        validation_alias="ENVIRONMENT",
    )

    # Uses the production settings on Render, which sets RENDER itself, so the live server never
    # runs as a development one.
    @field_validator("environment")
    @classmethod
    def resolve_environment(cls, value: str) -> str:
        return "production" if os.getenv("RENDER") else value.strip().lower()

    # Tells whether development extras such as the API documentation may be on.
    @property
    def is_development(self) -> bool:
        return self.environment == "development"

    overture_index: Path = Field(default=Path("data/places-20261222/overture.sqlite"), validation_alias="OVERTURE_INDEX")
    osm_index: Path = Field(default=Path("data/places-20261222/osm.sqlite"), validation_alias="OSM_INDEX")

    # Makes a relative path start at the backend folder, wherever the server was started from. The
    # server does not start without its place data.
    @field_validator("overture_index", "osm_index")
    @classmethod
    def resolve_index(cls, value: Path) -> Path:
        path = (BACKEND_DIRECTORY / value).resolve()
        if not path.is_file():
            raise ValueError(f"Place data was not found: {path}")
        return path

    firebase_credentials_path: Path = Field(
        validation_alias="FIREBASE_CREDENTIALS_PATH",
    )

    openrouteservice_api_key: SecretStr = Field(
        validation_alias="OPENROUTESERVICE_API_KEY",
    )

    openai_api_key: SecretStr = Field(
        validation_alias="OPENAI_API_KEY",
    )

    openai_model: str = Field(
        default="gpt-6-luna",
        validation_alias="OPENAI_MODEL",
    )

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIRECTORY / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_default=True,
    )

    # Checks at the start that the Firebase credentials file exists and is a JSON file.
    @field_validator("firebase_credentials_path")
    @classmethod
    def validate_firebase_credentials_path(
        cls,
        value: Path,
    ) -> Path:
        resolved_path = value.expanduser().resolve()

        if not resolved_path.is_file():
            raise ValueError(
                "Firebase credentials file was not found: " f"{resolved_path}"
            )

        if resolved_path.suffix.lower() != ".json":
            raise ValueError("Firebase credentials must be a JSON file.")

        return resolved_path

    # Rejects an empty key or a placeholder that was never replaced.
    @field_validator(
        "openrouteservice_api_key",
        "openai_api_key",
    )
    @classmethod
    def validate_api_key(
        cls,
        value: SecretStr,
        info: ValidationInfo,
    ) -> SecretStr:
        raw_value = value.get_secret_value().strip()

        if not raw_value:
            raise ValueError(f"{info.field_name} cannot be empty.")

        if raw_value.upper().startswith("PASTE_"):
            raise ValueError("Replace the placeholder value for " f"{info.field_name}.")

        return SecretStr(raw_value)

    # Rejects a model name that is empty, a placeholder or contains spaces.
    @field_validator("openai_model")
    @classmethod
    def validate_openai_model(
        cls,
        value: str,
    ) -> str:
        normalized_value = value.strip()

        if not normalized_value:
            raise ValueError("openai_model cannot be empty.")

        if normalized_value.upper().startswith("PASTE_"):
            raise ValueError("Replace the placeholder value for openai_model.")

        if any(character.isspace() for character in normalized_value):
            raise ValueError("openai_model cannot contain spaces.")

        return normalized_value


# Reads the settings once and reuses them for every request.
@lru_cache
def get_settings() -> Settings:
    return Settings()
