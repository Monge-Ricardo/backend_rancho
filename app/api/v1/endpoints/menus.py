from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import get_current_user
from app.models.api_schemas import MenuHistorico, MenuHistoricoDetalle, UserInfo
from app.services.menu_rag_service import menu_rag_service

router = APIRouter()


@router.get(
    "",
    response_model=list[MenuHistorico],
    summary="Listar historial de menús diarios y comensales",
)
def listar_menus(
    _current_user: UserInfo = Depends(get_current_user),
) -> list[MenuHistorico]:
    return menu_rag_service.list_menus()


@router.get(
    "/{fecha}",
    response_model=MenuHistoricoDetalle,
    summary="Obtener detalle de un menú histórico y sus compras reales (YYYY-MM-DD)",
)
def obtener_menu_detalle(
    fecha: str,
    _current_user: UserInfo = Depends(get_current_user),
) -> MenuHistoricoDetalle:
    detalle = menu_rag_service.get_menu_detalle(fecha)
    if detalle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No existe registro histórico para la fecha {fecha}.",
        )
    return detalle
