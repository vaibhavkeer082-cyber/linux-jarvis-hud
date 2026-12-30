"""Tests for configuration and dotenv parsing."""

from pathlib import Path

from jarvis_hud.config import Settings, parse_env_file


def test_parse_env_file_handles_quotes_comments_and_export(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        """
        # JarvisHUD config
        GEMINI_API_KEY="gemini-secret"
        export OPENROUTER_API_KEY='openrouter-secret'
        JARVIS_BACKEND=openrouter
        GEMINI_MODEL=gemini-flash-latest  # inline comment
        INVALID LINE WITHOUT EQUALS
        1BAD=nope
        """,
        encoding="utf-8",
    )
    values = parse_env_file(env_file)
    assert values == {
        "GEMINI_API_KEY": "gemini-secret",
        "OPENROUTER_API_KEY": "openrouter-secret",
        "JARVIS_BACKEND": "openrouter",
        "GEMINI_MODEL": "gemini-flash-latest",
    }


def test_parse_env_file_missing_returns_empty(tmp_path: Path):
    assert parse_env_file(tmp_path / "missing.env") == {}


def test_environment_overrides_dotenv_file(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY=from-file\nOPENROUTER_API_KEY=or-from-file\nJARVIS_BACKEND=gemini\n",
        encoding="utf-8",
    )
    settings = Settings.from_env(
        env={
            "JARVIS_HUD_ENV_FILE": str(env_file),
            "GEMINI_API_KEY": "from-env",
        }
    )
    assert settings.gemini_api_key == "from-env"
    assert settings.openrouter_api_key == "or-from-file"
    assert settings.backend == "gemini"
    assert settings.backend_order() == ["gemini"]


def test_auto_backend_order_prefers_gemini_then_openrouter():
    settings = Settings(gemini_api_key="g", openrouter_api_key="o")
    assert settings.backend_order() == ["gemini", "openrouter"]
    assert "Gemini → OpenRouter + offline fallback" == settings.backend_summary()


def test_no_keys_means_offline():
    settings = Settings.from_env(env={"JARVIS_HUD_ENV_FILE": "/nonexistent"})
    assert settings.backend_order() == []
    assert settings.backend == "auto"
    assert "Offline mode" in settings.backend_summary()


def test_forced_backend_without_key_reports_missing_key():
    gemini = Settings(backend="gemini")
    assert gemini.backend_order() == []
    assert gemini.missing_key_hint() == "GEMINI_API_KEY is not set"
    assert "key missing" in gemini.backend_summary()

    openrouter = Settings(backend="openrouter")
    assert openrouter.backend_order() == []
    assert openrouter.missing_key_hint() == "OPENROUTER_API_KEY is not set"


def test_explicit_offline_backend_ignores_keys():
    settings = Settings(backend="offline", gemini_api_key="g", openrouter_api_key="o")
    assert settings.backend_order() == []


def test_invalid_backend_and_timeout_are_normalized():
    settings = Settings.from_env(
        env={
            "JARVIS_HUD_ENV_FILE": "/nonexistent",
            "JARVIS_BACKEND": "magic",
            "JARVIS_TIMEOUT": "999",
        }
    )
    assert settings.backend == "auto"
    assert settings.timeout == 120.0

    settings = Settings.from_env(
        env={"JARVIS_HUD_ENV_FILE": "/nonexistent", "JARVIS_TIMEOUT": "nope"}
    )
    assert settings.timeout == 30.0


def test_default_models_and_overrides():
    defaults = Settings.from_env(env={"JARVIS_HUD_ENV_FILE": "/nonexistent"})
    assert defaults.gemini_model == "gemini-3-flash-preview"
    assert defaults.openrouter_model == "openrouter/free"

    custom = Settings.from_env(
        env={
            "JARVIS_HUD_ENV_FILE": "/nonexistent",
            "GEMINI_MODEL": "gemini-custom",
            "OPENROUTER_MODEL": "vendor/model:free",
        }
    )
    assert custom.gemini_model == "gemini-custom"
    assert custom.openrouter_model == "vendor/model:free"


def test_api_keys_hidden_from_repr():
    settings = Settings(gemini_api_key="super-secret", openrouter_api_key="other-secret")
    text = repr(settings)
    assert "super-secret" not in text
    assert "other-secret" not in text
