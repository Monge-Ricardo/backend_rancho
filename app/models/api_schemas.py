from typing import Optional
from pydantic import BaseModel, Field


# ==============================================================================
# AUTH SCHEMAS (Compatibles con Kotlin data class)
# ==============================================================================


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, examples=["economo"])
    password: str = Field(..., min_length=1, examples=["rancho2026"])


class UserInfo(BaseModel):
    username: str
    nombre: str
    rol: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserInfo


# ==============================================================================
# CATALOGO SCHEMAS (Grid y Lista en Android)
# ==============================================================================


class CategoriaItem(BaseModel):
    nombre: str
    total_productos: int


class ProductoCatalogo(BaseModel):
    categoria: str
    especie: str
    unidad: str
    ultimo_precio: float
    precio_promedio: float
    precio_min: float = 0.0
    precio_max: float = 0.0
    paso_compra: float = 1.0
    cant_por_100_raciones: float = 0.0
    ultima_fecha: str = ""


# ==============================================================================
# MENUS HISTORICOS SCHEMAS
# ==============================================================================


class ComensalesResumen(BaseModel):
    desayuno: int
    almuerzo: int
    merienda: int
    total_raciones: int


class TransaccionHistoricaItem(BaseModel):
    categoria: str
    especie: str
    unidad: str
    cantidad: float
    v_unitario: float
    subtotal: float


class MenuHistorico(BaseModel):
    fecha: str
    desayuno: str
    lunch: str = ""
    almuerzo: str
    merienda: str
    comensales: ComensalesResumen


class MenuHistoricoDetalle(MenuHistorico):
    compras_reales: list[TransaccionHistoricaItem] = Field(default_factory=list)
    total_compras_reales: float = 0.0


# ==============================================================================
# RANCHO GENERAR LISTA (Contrato Android + Balance Contable SRS)
# ==============================================================================


class MaterialSugerido(BaseModel):
    categoria: str
    especie: str
    unidad: str
    cantidad: float
    precio_unitario: float
    subtotal: float
    bloqueado_regla_rigida: bool = False


class BalanceContable(BaseModel):
    ingresos_confronta: float
    egresos_totales: float
    saldo_actual: float
    tarifa_desayuno: float
    tarifa_almuerzo: float
    tarifa_merienda: float
    menus_referencia_rag: list[str] = Field(default_factory=list)


class GenerarListaResponse(BaseModel):
    comensales_detectados: ComensalesResumen
    resumen_ia: str
    total_estimado: float
    materiales: list[MaterialSugerido]
    advertencias: list[str] = Field(default_factory=list)
    balance: Optional[BalanceContable] = None
