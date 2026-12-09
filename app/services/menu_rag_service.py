import json
import re
from pathlib import Path
from typing import Optional

from app.core.config import settings
from app.models.api_schemas import (
    ComensalesResumen,
    MenuHistorico,
    MenuHistoricoDetalle,
    TransaccionHistoricaItem,
)
from app.services.catalog_service import normalizar_categoria_srs, normalizar_texto


STOPWORDS_CULINARIAS = {
    "DE",
    "CON",
    "EN",
    "AL",
    "LA",
    "EL",
    "LOS",
    "LAS",
    "Y",
    "O",
    "A",
    "PORCION",
    "RODAJA",
    "PERSONAL",
    "JUGO",
    "SOPA",
    "ARROZ",
    "ENSALADA",
    "AGUA",
}


def _extraer_tokens_culinarios(texto: str) -> set[str]:
    limpio = normalizar_texto(texto)
    palabras = re.findall(r"[A-Z]{3,}", limpio)
    return {p for p in palabras if p not in STOPWORDS_CULINARIAS}


class MenuRagService:
    """
    Cruza menus_historicos.json con transacciones_detalle.json por fecha.
    Sirve tanto los endpoints /menus de Android como el contexto RAG Few-Shot para Gemini 2.5.
    """

    def __init__(
        self,
        menus_path: Path = settings.MENUS_PATH,
        transacciones_path: Path = settings.TRANSACCIONES_PATH,
    ):
        self.menus_path = menus_path
        self.transacciones_path = transacciones_path
        self._menus: list[MenuHistorico] = []
        self._menus_by_fecha: dict[str, MenuHistorico] = {}
        self._tx_by_fecha: dict[str, list[TransaccionHistoricaItem]] = {}
        self._tokens_by_fecha: dict[str, set[str]] = {}
        self._load()

    def _load(self) -> None:
        with open(self.menus_path, "r", encoding="utf-8") as f:
            raw_menus = json.load(f)

        with open(self.transacciones_path, "r", encoding="utf-8") as f:
            raw_tx = json.load(f)

        for tx in raw_tx:
            fecha = str(tx.get("fecha") or "").strip()
            if not fecha:
                continue
            especie = normalizar_texto(tx.get("especie", ""))
            categoria = normalizar_categoria_srs(especie, tx.get("categoria", ""))
            cantidad = float(tx.get("cantidad") or 0.0)
            v_unit = float(tx.get("v_unitario") or 0.0)
            subtotal = float(tx.get("v_total_calculado") or round(cantidad * v_unit, 2))
            item = TransaccionHistoricaItem(
                categoria=categoria,
                especie=especie,
                unidad=normalizar_texto(tx.get("unidad", "UNIDAD")),
                cantidad=cantidad,
                v_unitario=v_unit,
                subtotal=round(subtotal, 2),
            )
            self._tx_by_fecha.setdefault(fecha, []).append(item)

        for m in raw_menus:
            fecha = str(m.get("fecha") or "").strip()
            com = m.get("comensales") or {}
            des_n = int(com.get("desayuno") or 0)
            alm_n = int(com.get("almuerzo") or 0)
            mer_n = int(com.get("merienda") or 0)
            tot_n = int(com.get("total_raciones") or (des_n + alm_n + mer_n))

            menu_obj = MenuHistorico(
                fecha=fecha,
                desayuno=str(m.get("desayuno") or ""),
                lunch=str(m.get("lunch") or ""),
                almuerzo=str(m.get("almuerzo") or ""),
                merienda=str(m.get("merienda") or ""),
                comensales=ComensalesResumen(
                    desayuno=des_n,
                    almuerzo=alm_n,
                    merienda=mer_n,
                    total_raciones=tot_n,
                ),
            )
            self._menus.append(menu_obj)
            self._menus_by_fecha[fecha] = menu_obj

            texto_dia = " ".join([menu_obj.desayuno, menu_obj.lunch, menu_obj.almuerzo, menu_obj.merienda])
            self._tokens_by_fecha[fecha] = _extraer_tokens_culinarios(texto_dia)

        # Orden cronológico descendente para la vista de historial móvil
        self._menus.sort(key=lambda x: x.fecha, reverse=True)

    def list_menus(self) -> list[MenuHistorico]:
        return self._menus

    def get_menu_detalle(self, fecha: str) -> Optional[MenuHistoricoDetalle]:
        base = self._menus_by_fecha.get(fecha)
        if not base:
            return None
        compras = self._tx_by_fecha.get(fecha, [])
        total = round(sum(c.subtotal for c in compras), 2)
        return MenuHistoricoDetalle(
            **base.model_dump(),
            compras_reales=compras,
            total_compras_reales=total,
        )

    def retrieve_similar_days(
        self,
        desayuno: str,
        lunch: str,
        almuerzo: str,
        merienda: str,
        top_k: int = 3,
    ) -> list[MenuHistoricoDetalle]:
        """Recupera los K días históricos más similares junto con sus compras reales en Gualaquiza."""
        query_tokens = _extraer_tokens_culinarios(" ".join([desayuno, lunch, almuerzo, merienda]))
        almuerzo_tokens = _extraer_tokens_culinarios(almuerzo)

        scored: list[tuple[float, str]] = []
        for fecha, hist_tokens in self._tokens_by_fecha.items():
            if not hist_tokens:
                continue
            if not query_tokens:
                score = 0.0
            else:
                inter = len(query_tokens & hist_tokens)
                union = len(query_tokens | hist_tokens)
                alm_bonus = 0.15 * len(almuerzo_tokens & hist_tokens)
                score = (inter / union) + alm_bonus
            scored.append((score, fecha))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        selected_fechas = [fecha for _, fecha in scored[:top_k]]
        return [d for f in selected_fechas if (d := self.get_menu_detalle(f)) is not None]

    def build_few_shot_context(
        self, desayuno: str, lunch: str, almuerzo: str, merienda: str, top_k: int = 3
    ) -> tuple[str, list[str]]:
        """Construye el bloque RAG con ejemplos reales del Batallón para inyectar a Gemini 2.5."""
        similares = self.retrieve_similar_days(desayuno, lunch, almuerzo, merienda, top_k=top_k)
        fechas_usadas = [s.fecha for s in similares]
        blocks: list[str] = []

        for ej in similares:
            insumos_txt = ", ".join(
                f"{c.especie}: {c.cantidad:g} {c.unidad}"
                for c in ej.compras_reales
                if c.especie not in {"ARROZ", "AZUCAR", "BIDON DE AGUA", "GAS"}
            )
            blocks.append(
                f"### Ejemplo Histórico Real ({ej.fecha} | Raciones: Des={ej.comensales.desayuno}, "
                f"Alm={ej.comensales.almuerzo}, Mer={ej.comensales.merienda}, Total={ej.comensales.total_raciones})\n"
                f"- Desayuno: {ej.desayuno}\n"
                f"- Lunch: {ej.lunch or 'N/A'}\n"
                f"- Almuerzo: {ej.almuerzo}\n"
                f"- Merienda: {ej.merienda}\n"
                f"- Compras reales registradas ese día (excluyendo fijos): {insumos_txt}"
            )

        return "\n\n".join(blocks), fechas_usadas


menu_rag_service = MenuRagService()
