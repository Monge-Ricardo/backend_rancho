from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.services.catalog_service import catalog_service
from app.services.menu_rag_service import menu_rag_service

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=(
        "API REST para la App Móvil Android del Rancho Gualaquiza. "
        "Integra lectura multimodal de confrontas con Gemini 2.5 Flash, RAG sobre menús históricos "
        "y motor determinista contable con cuadre exacto a Saldo $0.00."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/", tags=["Estado"])
def root() -> dict:
    return {
        "servicio": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["Estado"], summary="Healthcheck para Render y verificación desde Android")
def health_check() -> dict:
    gemini_configured = bool(
        settings.GEMINI_API_KEY
        and settings.GEMINI_API_KEY.strip() != "pon_tu_api_key_de_gemini_aqui"
    )
    return {
        "status": "ok",
        "version": settings.VERSION,
        "modelo_llm": settings.GEMINI_MODEL,
        "gemini_api_key_configurada": gemini_configured,
        "catalogo_items": len(catalog_service.get_catalogo()),
        "menus_historicos": len(menu_rag_service.list_menus()),
        "tarifas": {
            "desayuno": float(settings.TARIFA_DESAYUNO),
            "almuerzo": float(settings.TARIFA_ALMUERZO),
            "merienda": float(settings.TARIFA_MERIENDA),
        },
        "fijos_diarios": {
            "bidones_agua": settings.BIDONES_AGUA_FIJOS,
            "cilindros_gas": settings.CILINDROS_GAS_FIJOS,
        },
    }
