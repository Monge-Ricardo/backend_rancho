from fastapi import APIRouter

from app.api.v1.endpoints import auth, catalogo, menus, rancho

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["Autenticación"])
api_router.include_router(catalogo.router, prefix="/catalogo", tags=["Catálogo Maestro"])
api_router.include_router(menus.router, prefix="/menus", tags=["Menús Históricos"])
api_router.include_router(rancho.router, prefix="/rancho", tags=["Rancho IA & Solver Contable"])
