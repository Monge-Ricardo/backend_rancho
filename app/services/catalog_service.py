import json
import re
import unicodedata
from pathlib import Path
from typing import Optional

from app.core.config import settings
from app.models.api_schemas import CategoriaItem, ProductoCatalogo


def normalizar_texto(texto: Optional[str]) -> str:
    if not texto:
        return ""
    texto_limpio = str(texto).strip().upper()
    texto_limpio = "".join(
        c for c in unicodedata.normalize("NFD", texto_limpio) if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"\s+", " ", texto_limpio)


# ==============================================================================
# SRS 3.3: REGLAS DE CATEGORIZACIÓN OBLIGATORIA
# ==============================================================================

LACTEOS_Y_BARRACA_FORZADOS = {
    "LECHE",
    "QUESO",
    "QUESO MESA",
    "MANTEQUILLA",
    "CREMA DE LECHE 900GR",
    "FUNDA DE YOGURT 24 UNIDADES",
    "HUEVO",
}

EMBUTIDOS_Y_TERCENA_FORZADOS = {
    "SALCHICHA",
    "JAMON",
    "CHORIZO",
    "MONDONGO",
}

ORDEN_CATEGORIAS = [
    "VERDURAS Y HORTALIZAS",
    "BARRACA Y BODEGA",
    "TERCENA",
    "PANADERIA",
    "AGUAS Y BEBIDAS",
    "GAS Y VARIOS",
]

ALIAS_ESPECIES = {
    "PAPAS": "PAPA",
    "HUEVOS": "HUEVO",
    "BOTELLON DE AGUA": "BIDON DE AGUA",
    "BOTELLONES DE AGUA": "BIDON DE AGUA",
    "BIDONES DE AGUA": "BIDON DE AGUA",
    "CILINDRO DE GAS": "GAS",
    "CILINDROS DE GAS": "GAS",
    "TANQUE DE GAS": "GAS",
    "CARNE DE RES": "CARNE DE TERNERA",
    "RES": "CARNE DE TERNERA",
    "CARNE TERNERA": "CARNE DE TERNERA",
    "CHANCHO": "CARNE DE CERDO",
    "CERDO": "CARNE DE CERDO",
    "GUATITA": "MONDONGO",
    "GUATA": "MONDONGO",
    "HUESO DE RES": "HUESO BLANCO",
    "PESCADO ALBACORA": "ALBACORA",
    "PLATANO VERDE": "VERDE",
    "RACIMA DE VERDE": "VERDE",
    "MADURO": "PLATANO MADURO",
    "EMPANADAS DE QUESO": "EMPANADA DE QUESO",
    "MANDARINAS": "MANDARINA",
    "MANZANAS": "MANZANA",
    "DURAZNOS": "DURAZNO",
    "GRANADILLAS": "GRANADILLA",
    "NARANJAS": "NARANJA",
}

FRUTAS_UNIDAD_SRS = {"MANDARINA", "DURAZNO", "MANZANA", "GRANADILLA", "NARANJA"}


def normalizar_categoria_srs(especie: str, categoria_original: str) -> str:
    """Aplica la categorización obligatoria de SRS 3.3."""
    esp = normalizar_texto(especie)
    cat = normalizar_texto(categoria_original)

    if esp in LACTEOS_Y_BARRACA_FORZADOS:
        return "BARRACA Y BODEGA"
    if esp in EMBUTIDOS_Y_TERCENA_FORZADOS:
        return "TERCENA"
    if esp == "BIDON DE AGUA":
        return "AGUAS Y BEBIDAS"
    if esp == "GAS":
        return "GAS Y VARIOS"
    return cat


class CatalogService:
    """Servicio en memoria para consulta rápida y resolución determinista del catálogo."""

    def __init__(self, catalogo_path: Path = settings.CATALOGO_PATH):
        self.catalogo_path = catalogo_path
        self._items: list[ProductoCatalogo] = []
        self._raw_by_especie: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        with open(self.catalogo_path, "r", encoding="utf-8") as f:
            raw_list = json.load(f)

        seen_primary: dict[str, tuple[int, ProductoCatalogo, dict]] = {}
        items_out: list[ProductoCatalogo] = []

        for entry in raw_list:
            especie = normalizar_texto(entry.get("especie", ""))
            if not especie:
                continue

            categoria = normalizar_categoria_srs(especie, entry.get("categoria", ""))
            unidad = normalizar_texto(entry.get("unidad", "UNIDAD"))
            frecuencia = int(entry.get("frecuencia_dias") or 0)

            ultimo_precio = float(entry.get("ultimo_precio") or entry.get("precio_promedio") or 0.0)
            precio_prom = float(entry.get("precio_promedio") or ultimo_precio)
            precio_min = float(entry.get("precio_min") or ultimo_precio)
            precio_max = float(entry.get("precio_max") or ultimo_precio)
            paso_compra = float(entry.get("paso_compra") or 1.0)

            cant_100 = entry.get("cant_por_100_raciones")
            if cant_100 is None:
                if especie in FRUTAS_UNIDAD_SRS:
                    cant_100_val = 100.0
                else:
                    raciones_prom = float(entry.get("raciones_dia_prom") or 0.0)
                    cant_prom = float(entry.get("cant_promedio") or 0.0)
                    cant_100_val = round((cant_prom / raciones_prom) * 100.0, 2) if raciones_prom > 0 else 0.0
            else:
                cant_100_val = float(cant_100)

            prod = ProductoCatalogo(
                categoria=categoria,
                especie=especie,
                unidad=unidad,
                ultimo_precio=round(ultimo_precio, 4),
                precio_promedio=round(precio_prom, 4),
                precio_min=round(min(precio_min, ultimo_precio), 4),
                precio_max=round(max(precio_max, ultimo_precio), 4),
                paso_compra=paso_compra if paso_compra > 0 else 1.0,
                cant_por_100_raciones=cant_100_val,
                ultima_fecha=str(entry.get("ultima_fecha") or ""),
            )

            enriched_raw = {
                **entry,
                "categoria": categoria,
                "especie": especie,
                "unidad": unidad,
                "ultimo_precio": prod.ultimo_precio,
                "precio_promedio": prod.precio_promedio,
                "precio_min": prod.precio_min,
                "precio_max": prod.precio_max,
                "paso_compra": prod.paso_compra,
                "cant_por_100_raciones": prod.cant_por_100_raciones,
            }

            # Si una especie aparece con dos unidades en el ETL, priorizamos la de mayor frecuencia
            prev = seen_primary.get(especie)
            if prev is None or frecuencia > prev[0]:
                seen_primary[especie] = (frecuencia, prod, enriched_raw)

            items_out.append(prod)

        # Para evitar duplicados confusos en listas y solver, exponemos la entrada canónica por especie
        canonical_items = [val[1] for val in seen_primary.values()]
        canonical_items.sort(
            key=lambda p: (
                ORDEN_CATEGORIAS.index(p.categoria) if p.categoria in ORDEN_CATEGORIAS else 99,
                p.especie,
            )
        )

        self._items = canonical_items
        self._raw_by_especie = {esp: val[2] for esp, val in seen_primary.items()}

    def get_categorias(self) -> list[CategoriaItem]:
        counts: dict[str, int] = {}
        for item in self._items:
            counts[item.categoria] = counts.get(item.categoria, 0) + 1

        ordered = sorted(
            counts.items(),
            key=lambda kv: ORDEN_CATEGORIAS.index(kv[0]) if kv[0] in ORDEN_CATEGORIAS else 99,
        )
        return [CategoriaItem(nombre=cat, total_productos=total) for cat, total in ordered]

    def get_catalogo(
        self, categoria: Optional[str] = None, query: Optional[str] = None
    ) -> list[ProductoCatalogo]:
        results = self._items
        if categoria:
            cat_norm = normalizar_texto(categoria)
            results = [p for p in results if normalizar_texto(p.categoria) == cat_norm]
        if query:
            q_norm = normalizar_texto(query)
            results = [p for p in results if q_norm in normalizar_texto(p.especie)]
        return results

    def resolve_especie(self, nombre_raw: str) -> Optional[dict]:
        """Resuelve un nombre de especie (con o sin tildes/plurales/sinónimos) a su registro maestro."""
        norm = normalizar_texto(nombre_raw)
        if not norm:
            return None
        if norm in self._raw_by_especie:
            return self._raw_by_especie[norm]

        mapped = ALIAS_ESPECIES.get(norm)
        if mapped and mapped in self._raw_by_especie:
            return self._raw_by_especie[mapped]

        # Singularización básica (ej. TOMATES -> TOMATE, LIMONES -> LIMON)
        if norm.endswith("ES") and norm[:-2] in self._raw_by_especie:
            return self._raw_by_especie[norm[:-2]]
        if norm.endswith("S") and norm[:-1] in self._raw_by_especie:
            return self._raw_by_especie[norm[:-1]]

        return None

    def build_prompt_catalog_reference(self) -> str:
        """Resumen compacto de todas las especies válidas con unidad y referencia cada 100 raciones."""
        lines: list[str] = []
        for item in self._items:
            lines.append(
                f"- {item.especie} | cat={item.categoria} | unidad={item.unidad} "
                f"| ref_100_rac={item.cant_por_100_raciones} | paso={item.paso_compra}"
            )
        return "\n".join(lines)


catalog_service = CatalogService()
