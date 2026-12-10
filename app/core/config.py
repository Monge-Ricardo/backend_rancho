from decimal import Decimal
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    PROJECT_NAME: str = "Backend Rancho Gualaquiza API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    # Gemini configuration
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"

    # JWT Security
    JWT_SECRET_KEY: str = "rancho-gualaquiza-dev-secret-key-change-in-prod"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440  # 24 horas

    # Default credentials for mobile login
    DEFAULT_ADMIN_USER: str = "economo"
    DEFAULT_ADMIN_PASSWORD: str = "rancho2026"
    DEFAULT_AUX_USER: str = "admin"
    DEFAULT_AUX_PASSWORD: str = "admin123"

    # SRS 3.1: Tarifas fijas diarias (confronta)
    TARIFA_DESAYUNO: Decimal = Decimal("1.55")
    TARIFA_ALMUERZO: Decimal = Decimal("3.05")
    TARIFA_MERIENDA: Decimal = Decimal("1.55")

    # SRS 3.2: Insumos fijos diarios
    BIDONES_AGUA_FIJOS: int = 12
    CILINDROS_GAS_FIJOS: int = 4

    # Data paths bundled inside repo for Render
    CATALOGO_PATH: Path = DATA_DIR / "catalogo_maestro.json"
    MENUS_PATH: Path = DATA_DIR / "menus_historicos.json"
    TRANSACCIONES_PATH: Path = DATA_DIR / "transacciones_detalle.json"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
