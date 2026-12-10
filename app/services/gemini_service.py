import io
import logging
import time
from typing import Optional

from fastapi import HTTPException, status
from google import genai
from google.genai import types
from PIL import Image, UnidentifiedImageError

from app.core.config import settings
from app.models.llm_schemas import (
    AnalisisRanchoLLM,
    AnalisisTiempoComidaLLM,
    ComensalesExtraidosLLM,
    InsumoSecundarioLLM,
    ProteinaRigidaLLM,
)
from app.services.catalog_service import FRUTAS_UNIDAD_SRS, catalog_service, normalizar_texto
from app.services.menu_rag_service import menu_rag_service

logger = logging.getLogger(__name__)


SYSTEM_INSTRUCTION_RANCHO = """Eres el Analista Logístico Senior del Rancho del Batallón de Selva N.63 Gualaquiza.
Tu misión consta de dos tareas precisas:
1. LECTURA DE CONFRONTA DEL BS63 "GUALAQUIZA" (si se adjunta una imagen):
   - El formato oficial de confronta tiene columnas: PERSONAL | DES. | ALM. | MER. | V. DES. | V. ALM. | V. MER. | TOTAL, con filas por reparto (OFICIALES, VOLUNTARIOS, SLDR, CPTO...) y una última fila "TOTAL".
   - Extrae de la fila "TOTAL" el número entero de comensales de las columnas DES. (desayuno), ALM. (almuerzo) y MER. (merienda).
   - VERIFICACIÓN CRUZADA OBLIGATORIA contra fotos borrosas:
     * Comprueba que la suma vertical de las filas de personal coincida con la fila TOTAL en DES., ALM. y MER.
     * Comprueba además contra las columnas monetarias: DES. = V. DES. / 1.55, ALM. = V. ALM. / 3.05 y MER. = V. MER. / 1.55 (ej. si un dígito parece 128 pero V. MER. es 195,30 y la suma de filas da 126, el valor exacto es 126 porque 126 * 1.55 = 195.30).
   - Si no se adjuntó imagen o los números son totalmente ilegibles, pon detectado_en_imagen=false y 0 en los conteos.

2. DESCOMPOSICIÓN SEMÁNTICA DEL MENÚ:
   - Analiza desayuno, lunch, almuerzo y merienda siguiendo las prácticas culinarias reales del Rancho Gualaquiza mostradas en los EJEMPLOS HISTÓRICOS.
   - En cada comida marca con exactitud:
     * lleva_arroz: true SOLO si esa comida lleva arroz (ej. arroz blanco, seco, arroz verde, arroz relleno, porción de arroz). Si es hot dog, parrillada sin arroz, empanada, etc., pon false.
     * lleva_huevo_unidad: true si incluye huevo frito o huevo duro por comensal.
     * lleva_pan_unidad: true ÚNICAMENTE si el texto del menú incluye explícitamente pan (PAN, PAN DE COCO, PAN DE LECHE).
     * especie_panaderia: usa la especie exacta del catálogo si el menú incluye panadería (PAN, EMPANADA DE QUESO, DONA, MONCAIBA, PAN DE COCO, PAN DE LECHE, PANCAKE).
     * proteinas_rigidas: clasifica toda proteína principal o hueso de sopa usando las categorías obligatorias (POLLO, CARNE_PURA, MONDONGO, HUESO_MENUDENCIA, CAMARON, PESCADO_ALBACORA) y el nombre EXACTO en el catálogo.
     * frutas_por_unidad: incluye solo frutas servidas enteras por persona (MANDARINA, DURAZNO, MANZANA, GRANADILLA, NARANJA). Frutas licuadas en jugo (ej. jugo de naranja/naranjilla/piña/mora/sandía) van en insumos_secundarios, NO en frutas_por_unidad.
   - En insumos_secundarios:
     * Lista TODOS los demás ingredientes necesarios del catálogo maestro (verduras, tubérculos, plátano verde/maduro, frutas para jugo, granos/menestra, fideos, lácteos, embutidos, salsas, aceite, condimentos).
     * Usa EXCLUSIVAMENTE nombres exactos del catálogo maestro provisto y sugiere cantidades coherentes con los ejemplos históricos de Gualaquiza.
     * NO incluyas ARROZ, AZUCAR, BIDON DE AGUA ni GAS en insumos_secundarios (esos los calcula el motor determinista).
"""


def _preparar_imagen_jpeg(image_bytes: bytes, max_side: int = 1536) -> bytes:
    """Valida, normaliza a RGB y redimensiona la imagen de confronta antes de enviarla a Gemini 2.5."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img_rgb = img.convert("RGB")
            w, h = img_rgb.size
            if max(w, h) > max_side:
                ratio = max_side / float(max(w, h))
                img_rgb = img_rgb.resize((int(w * ratio), int(h * ratio)), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img_rgb.save(buf, format="JPEG", quality=85, optimize=True)
            return buf.getvalue()
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo adjunto en foto_confronta no es una imagen válida (use JPEG o PNG).",
        ) from exc


class GeminiRanchoService:
    """Servicio de integración con Gemini 2.5 Flash usando google-genai + Structured Outputs + RAG."""

    def _has_valid_api_key(self) -> bool:
        key = (settings.GEMINI_API_KEY or "").strip()
        return bool(key) and key != "pon_tu_api_key_de_gemini_aqui"

    def analizar_confronta_y_menu(
        self,
        desayuno: str,
        lunch: str,
        almuerzo: str,
        merienda: str,
        foto_bytes: Optional[bytes] = None,
        permitir_fallback_local: bool = False,
    ) -> tuple[AnalisisRanchoLLM, list[str], list[str]]:
        """
        Retorna (AnalisisRanchoLLM, fechas_referencia_rag, advertencias).
        """
        rag_context, fechas_rag = menu_rag_service.build_few_shot_context(
            desayuno=desayuno,
            lunch=lunch,
            almuerzo=almuerzo,
            merienda=merienda,
            top_k=3,
        )

        if not self._has_valid_api_key():
            if foto_bytes and not permitir_fallback_local:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="GEMINI_API_KEY no está configurada en el servidor para leer la foto de la confronta.",
                )
            analisis_fb = self._analisis_heuristico_respaldo(desayuno, lunch, almuerzo, merienda)
            return (
                analisis_fb,
                fechas_rag,
                ["Modo respaldo heurístico activo (configure GEMINI_API_KEY para activar Gemini 2.5 Flash)."],
            )

        catalogo_ref = catalog_service.build_prompt_catalog_reference()
        user_prompt = (
            "Analiza la siguiente solicitud diaria del Rancho Gualaquiza.\n\n"
            f"=== MENÚ DEL DÍA A PREPARAR ===\n"
            f"- DESAYUNO: {desayuno or 'NO ESPECIFICADO'}\n"
            f"- LUNCH: {lunch or 'SIN LUNCH'}\n"
            f"- ALMUERZO: {almuerzo or 'NO ESPECIFICADO'}\n"
            f"- MERIENDA: {merienda or 'NO ESPECIFICADO'}\n\n"
            f"=== EJEMPLOS HISTÓRICOS REALES DEL RANCHO GUALAQUIZA (GUÍA RAG) ===\n"
            f"{rag_context}\n\n"
            f"=== CATÁLOGO MAESTRO DE ESPECIES VÁLIDAS ===\n"
            f"{catalogo_ref}\n"
        )

        contents: list = []
        if foto_bytes:
            jpeg_bytes = _preparar_imagen_jpeg(foto_bytes)
            contents.append(types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"))
            user_prompt = (
                "Se adjunta la fotografía de la CONFRONTA diaria. Extrae los comensales de la imagen "
                "y analiza el menú.\n\n" + user_prompt
            )
        else:
            user_prompt = (
                "No se adjuntó fotografía de confronta (pon detectado_en_imagen=false). "
                "Analiza detalladamente el menú.\n\n" + user_prompt
            )

        contents.append(user_prompt)

        try:
            client = genai.Client(api_key=settings.GEMINI_API_KEY.strip())
            configured_model = settings.GEMINI_MODEL.strip()
            # Evitar llamadas 404 innecesarias si en el entorno quedó configurado gemini-2.5-flash
            if configured_model in {"", "gemini-2.5-flash", "models/gemini-2.5-flash"}:
                configured_model = "gemini-3.5-flash-lite"

            candidate_models = list(
                dict.fromkeys(
                    [
                        configured_model,
                        "gemini-3.5-flash-lite",
                        "gemini-3.5-flash",
                        "gemini-3.1-flash-lite",
                        "gemini-3.8-flash",
                    ]
                )
            )
            transient_markers = (
                "404",
                "NOT_FOUND",
                "NO LONGER AVAILABLE",
                "503",
                "UNAVAILABLE",
                "OVERLOADED",
                "429",
                "RESOURCE_EXHAUSTED",
                "QUOTA",
                "500",
                "502",
                "504",
                "INTERNAL",
                "DEADLINE_EXCEEDED",
            )
            last_exc: Optional[Exception] = None
            response = None
            for idx, model_name in enumerate(candidate_models):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_INSTRUCTION_RANCHO,
                            response_mime_type="application/json",
                            response_schema=AnalisisRanchoLLM,
                            temperature=0.1,
                        ),
                    )
                    break
                except Exception as model_exc:
                    last_exc = model_exc
                    err_str = str(model_exc).upper()
                    if any(marker in err_str for marker in transient_markers):
                        logger.warning(
                            "Fallo temporal/disponibilidad en modelo %s (%s); saltando al siguiente modelo de respaldo...",
                            model_name,
                            model_exc,
                        )
                        if idx < len(candidate_models) - 1:
                            time.sleep(0.6)
                        continue
                    raise

            if response is None and last_exc is not None:
                raise last_exc

            if response is not None and response.parsed is not None and isinstance(response.parsed, AnalisisRanchoLLM):
                return response.parsed, fechas_rag, []

            if response is None or not response.text:
                raise ValueError("Gemini devolvió una respuesta vacía.")

            parsed = AnalisisRanchoLLM.model_validate_json(response.text)
            return parsed, fechas_rag, []

        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Error invocando Gemini (%s): %s", settings.GEMINI_MODEL, exc)
            if permitir_fallback_local:
                analisis_fb = self._analisis_heuristico_respaldo(desayuno, lunch, almuerzo, merienda)
                return (
                    analisis_fb,
                    fechas_rag,
                    [f"Respaldo determinista activado por error temporal en servicio LLM: {type(exc).__name__}"],
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Error al procesar la confronta con Gemini: {str(exc)}",
            ) from exc

    def _analisis_heuristico_respaldo(
        self, desayuno: str, lunch: str, almuerzo: str, merienda: str
    ) -> AnalisisRanchoLLM:
        """Analizador determinista local cuando se opera con comensales manuales sin API key."""
        comidas_out: list[AnalisisTiempoComidaLLM] = []
        secundarios_acum: dict[str, float] = {}

        mapa_entradas = [
            ("desayuno", desayuno),
            ("lunch", lunch),
            ("almuerzo", almuerzo),
            ("merienda", merienda),
        ]

        for tiempo, texto_raw in mapa_entradas:
            txt = normalizar_texto(texto_raw)
            if not txt:
                continue

            lleva_arroz = any(k in txt for k in ("ARROZ", "SECO DE", "RISOTTO"))
            lleva_huevo = "HUEVO" in txt
            lleva_pan = any(
                p in txt.split() for p in ("PAN",)
            ) or any(k in txt for k in ("PAN DE COCO", "PAN DE LECHE", "CON PAN"))

            esp_pan = ""
            for cand_pan in (
                "EMPANADA DE QUESO",
                "EMPANADA DE CROCANTE",
                "PAN DE COCO",
                "PAN DE LECHE",
                "DONA",
                "MONCAIBA",
                "PANCAKE",
                "PAN",
            ):
                if cand_pan in txt and cand_pan not in ("PAN DE HOT DOG", "PAN DE HAMBURGUESA"):
                    esp_pan = cand_pan
                    break

            proteinas: list[ProteinaRigidaLLM] = []
            if "FILETE DE POLLO" in txt:
                proteinas.append(ProteinaRigidaLLM(tipo_regla="POLLO", especie_catalogo="FILETE DE POLLO"))
            elif "POLLO" in txt:
                proteinas.append(ProteinaRigidaLLM(tipo_regla="POLLO", especie_catalogo="POLLO"))

            if "CHULETA" in txt:
                proteinas.append(ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CHULETA"))
            if "CERDO" in txt or "CHANCHO" in txt:
                if "HUESO DE CERDO" in txt:
                    proteinas.append(
                        ProteinaRigidaLLM(tipo_regla="HUESO_MENUDENCIA", especie_catalogo="HUESO DE CERDO")
                    )
                else:
                    proteinas.append(
                        ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CARNE DE CERDO")
                    )
            if any(k in txt for k in ("RES", "TERNERA", "LOMO", "BISTEC", "ESTOFADO")):
                proteinas.append(
                    ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CARNE DE TERNERA")
                )
            if "MONDONGO" in txt or "GUATITA" in txt:
                proteinas.append(ProteinaRigidaLLM(tipo_regla="MONDONGO", especie_catalogo="MONDONGO"))
            if "HUESO BLANCO" in txt or "HUESO DE RES" in txt:
                proteinas.append(
                    ProteinaRigidaLLM(tipo_regla="HUESO_MENUDENCIA", especie_catalogo="HUESO BLANCO")
                )
            if "MENUDENCIA" in txt:
                proteinas.append(
                    ProteinaRigidaLLM(tipo_regla="HUESO_MENUDENCIA", especie_catalogo="MENUDENCIA")
                )
            if "CAMARON" in txt:
                proteinas.append(ProteinaRigidaLLM(tipo_regla="CAMARON", especie_catalogo="CAMARON"))
            if "ALBACORA" in txt or "ENCEBOLLADO" in txt or "PESCADO" in txt:
                esp_pesc = "ALBACORA" if ("ALBACORA" in txt or "ENCEBOLLADO" in txt) else "PESCADO"
                proteinas.append(ProteinaRigidaLLM(tipo_regla="PESCADO_ALBACORA", especie_catalogo=esp_pesc))

            frutas_u: list[str] = []
            for f_u in FRUTAS_UNIDAD_SRS:
                if f_u in txt and f"JUGO DE {f_u}" not in txt:
                    frutas_u.append(f_u)

            comidas_out.append(
                AnalisisTiempoComidaLLM(
                    tiempo=tiempo,  # type: ignore[arg-type]
                    lleva_arroz=lleva_arroz,
                    lleva_huevo_unidad=lleva_huevo,
                    lleva_pan_unidad=lleva_pan,
                    especie_panaderia=esp_pan,
                    proteinas_rigidas=proteinas,
                    frutas_por_unidad=frutas_u,
                )
            )

            # Detectar ingredientes secundarios mencionados o derivados de días similares RAG
            for item_cat in catalog_service.get_catalogo():
                esp = item_cat.especie
                if esp in {"ARROZ", "AZUCAR", "BIDON DE AGUA", "GAS", "PAN", "POLLO", "HUEVO"}:
                    continue
                if esp in FRUTAS_UNIDAD_SRS and f"JUGO DE {esp}" not in txt:
                    continue
                if esp in txt:
                    sug = max(item_cat.cant_por_100_raciones * 4.5, item_cat.paso_compra)
                    secundarios_acum[esp] = max(secundarios_acum.get(esp, 0.0), round(sug, 2))

        # Enriquecer con ingredientes frecuentes de los días históricos similares (RAG)
        similares = menu_rag_service.retrieve_similar_days(desayuno, lunch, almuerzo, merienda, top_k=2)
        if similares:
            for compra in similares[0].compras_reales:
                if compra.categoria in {"VERDURAS Y HORTALIZAS", "BARRACA Y BODEGA"}:
                    if compra.especie not in {"ARROZ", "AZUCAR", "HUEVO"} and compra.especie not in FRUTAS_UNIDAD_SRS:
                        secundarios_acum.setdefault(compra.especie, compra.cantidad)

        insumos_sec = [
            InsumoSecundarioLLM(especie_catalogo=esp, cantidad_sugerida=cant)
            for esp, cant in list(secundarios_acum.items())[:25]
        ]

        return AnalisisRanchoLLM(
            comensales_confronta=ComensalesExtraidosLLM(
                detectado_en_imagen=False,
                desayuno=0,
                almuerzo=0,
                merienda=0,
                observacion_confronta="Análisis realizado con comensales ingresados manualmente.",
            ),
            comidas=comidas_out,
            insumos_secundarios=insumos_sec,
            resumen_ejecutivo="Menú analizado con apoyo del historial operativo del Rancho Gualaquiza.",
        )


gemini_rancho_service = GeminiRanchoService()
