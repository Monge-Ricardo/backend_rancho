from typing import Literal
from pydantic import BaseModel, Field


class ComensalesExtraidosLLM(BaseModel):
    detectado_en_imagen: bool = Field(
        description="True solo si se adjuntó imagen de confronta y se pudieron leer los números de comensales."
    )
    desayuno: int = Field(
        default=0,
        description="Cantidad de comensales para desayuno leída de la confronta (0 si no hay imagen o no es legible).",
    )
    almuerzo: int = Field(
        default=0,
        description="Cantidad de comensales para almuerzo leída de la confronta (0 si no hay imagen o no es legible).",
    )
    merienda: int = Field(
        default=0,
        description="Cantidad de comensales para merienda leída de la confronta (0 si no hay imagen o no es legible).",
    )
    observacion_confronta: str = Field(
        default="",
        description="Nota breve sobre la lectura de la confronta o advertencia si algún dato estaba borroso.",
    )


class ProteinaRigidaLLM(BaseModel):
    tipo_regla: Literal[
        "POLLO",
        "CARNE_PURA",
        "MONDONGO",
        "HUESO_MENUDENCIA",
        "CAMARON",
        "PESCADO_ALBACORA",
    ] = Field(
        description=(
            "Clasificación obligatoria según SRS 3.2: "
            "POLLO (presas/pollo entero/filete de pollo), "
            "CARNE_PURA (res/ternera, cerdo/chancho, chuleta, costilla, carne molida), "
            "MONDONGO (guatita/mondongo), "
            "HUESO_MENUDENCIA (hueso blanco/res, hueso de cerdo, menudencia para sopas/menestrón), "
            "CAMARON, o PESCADO_ALBACORA (albacora/pescado/encebollado)."
        )
    )
    especie_catalogo: str = Field(
        description="Nombre exacto de la especie en el catálogo maestro (ej. POLLO, CARNE DE TERNERA, CARNE DE CERDO, CHULETA, MONDONGO, HUESO BLANCO, HUESO DE CERDO, MENUDENCIA, CAMARON, ALBACORA)."
    )


class AnalisisTiempoComidaLLM(BaseModel):
    tiempo: Literal["desayuno", "lunch", "almuerzo", "merienda"]
    lleva_arroz: bool = Field(
        description="True si este tiempo de comida incluye arroz (ej. arroz blanco, seco, arroz relleno, arroz verde). False si NO lleva arroz (ej. hot dog, parrillada sin arroz, lunch de empanada)."
    )
    lleva_huevo_unidad: bool = Field(
        description="True si este tiempo de comida incluye huevo frito o huevo duro por comensal."
    )
    lleva_pan_unidad: bool = Field(
        description="True ÚNICAMENTE si el menú menciona explícitamente PAN (pan, pan de coco, pan de leche). False en caso contrario."
    )
    especie_panaderia: str = Field(
        default="",
        description="Especie exacta de PANADERIA si aplica en esta comida (ej. PAN, PAN DE COCO, PAN DE LECHE, EMPANADA DE QUESO, DONA, MONCAIBA, PANCAKE), o cadena vacía si no aplica.",
    )
    proteinas_rigidas: list[ProteinaRigidaLLM] = Field(
        default_factory=list,
        description="Proteínas animales presentes en esta comida sujetas a reglas rígidas de rendimiento (puede incluir hueso para sopa + proteína para plato fuerte).",
    )
    frutas_por_unidad: list[str] = Field(
        default_factory=list,
        description="Frutas servidas por unidad individual por comensal en esta comida: MANDARINA, DURAZNO, MANZANA, GRANADILLA o NARANJA.",
    )


class InsumoSecundarioLLM(BaseModel):
    especie_catalogo: str = Field(
        description="Nombre exacto de la especie en el catálogo maestro (verduras, tubérculos, frutas de jugo, granos, lácteos, embutidos, fideos, aceite, condimentos). NO incluir aquí ARROZ, AZUCAR, BIDON DE AGUA ni GAS porque los calcula el motor rígido."
    )
    cantidad_sugerida: float = Field(
        description="Cantidad total sugerida para el día completo respetando la unidad del catálogo y tomando como guía los ejemplos históricos del Rancho Gualaquiza."
    )


class AnalisisRanchoLLM(BaseModel):
    comensales_confronta: ComensalesExtraidosLLM
    comidas: list[AnalisisTiempoComidaLLM]
    insumos_secundarios: list[InsumoSecundarioLLM]
    resumen_ejecutivo: str = Field(
        description="Resumen claro en español (1-2 oraciones) del menú analizado y los insumos seleccionados."
    )
