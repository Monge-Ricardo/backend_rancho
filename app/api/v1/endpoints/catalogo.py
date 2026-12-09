from typing import Optional
from fastapi import APIRouter, Depends, Query

from app.core.security import get_current_user
from app.models.api_schemas import CategoriaItem, ProductoCatalogo, UserInfo
from app.services.catalog_service import catalog_service

router = APIRouter()


@router.get(
    "/categorias",
    response_model=list[CategoriaItem],
    summary="Listar categorías con conteo de productos (Grid Android)",
)
def listar_categorias(
    _current_user: UserInfo = Depends(get_current_user),
) -> list[CategoriaItem]:
    return catalog_service.get_categorias()


@router.get(
    "",
    response_model=list[ProductoCatalogo],
    summary="Listar catálogo maestro de precios (filtrable por categoría y búsqueda)",
)
def listar_catalogo(
    categoria: Optional[str] = Query(default=None, description="Filtrar por nombre de categoría"),
    q: Optional[str] = Query(default=None, description="Buscar por nombre de especie"),
    _current_user: UserInfo = Depends(get_current_user),
) -> list[ProductoCatalogo]:
    return catalog_service.get_catalogo(categoria=categoria, query=q)
