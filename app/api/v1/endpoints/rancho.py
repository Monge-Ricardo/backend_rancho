from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.core.security import get_current_user
from app.models.api_schemas import ComensalesResumen, GenerarListaResponse, UserInfo
from app.services.gemini_service import gemini_rancho_service
from app.services.rancho_solver import rancho_solver

router = APIRouter()


def _parse_optional_int(raw_val: Optional[str], field_name: str) -> Optional[int]:
    if raw_val is None:
        return None
    cleaned = raw_val.strip()
    if cleaned.lower() in {"", "null", "none", "undefined"}:
        return None
    try:
        val = int(cleaned)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"El campo '{field_name}' debe ser un número entero válido.",
        ) from exc
    if val < 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"El campo '{field_name}' no puede ser negativo.",
        )
    return val


@router.post(
    "/generar-lista",
    response_model=GenerarListaResponse,
    summary="Analizar foto de confronta + menú (Gemini 2.5) y cuadrar lista de materiales (Saldo $0.00)",
)
async def generar_lista_rancho(
    foto_confronta: Optional[UploadFile] = File(
        default=None,
        description="Fotografía de la confronta diaria (JPEG o PNG)",
    ),
    desayuno: str = Form(default="", description="Menú del desayuno"),
    lunch: str = Form(default="", description="Menú del lunch (opcional)"),
    almuerzo: str = Form(default="", description="Menú del almuerzo"),
    merienda: str = Form(default="", description="Menú de la merienda"),
    comensales_manual: str = Form(
        default="",
        description="Opcional: comensales por comida (dejar vacío si subes foto de la confronta)",
    ),
    comensales_desayuno: str = Form(default="", description="Opcional: override manual desayuno"),
    comensales_almuerzo: str = Form(default="", description="Opcional: override manual almuerzo"),
    comensales_merienda: str = Form(default="", description="Opcional: override manual merienda"),
    _current_user: UserInfo = Depends(get_current_user),
) -> GenerarListaResponse:
    des_txt = (desayuno or "").strip()
    lun_txt = (lunch or "").strip()
    alm_txt = (almuerzo or "").strip()
    mer_txt = (merienda or "").strip()

    if not any([des_txt, lun_txt, alm_txt, mer_txt]):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Debe ingresar al menos un tiempo de comida en el menú (desayuno, lunch, almuerzo o merienda).",
        )

    manual_base = _parse_optional_int(comensales_manual, "comensales_manual")
    manual_des = _parse_optional_int(comensales_desayuno, "comensales_desayuno")
    manual_alm = _parse_optional_int(comensales_almuerzo, "comensales_almuerzo")
    manual_mer = _parse_optional_int(comensales_merienda, "comensales_merienda")

    tiene_manual = any(
        v is not None and v > 0 for v in (manual_base, manual_des, manual_alm, manual_mer)
    )

    foto_bytes: Optional[bytes] = None
    if foto_confronta is not None and foto_confronta.filename:
        raw_bytes = await foto_confronta.read()
        if raw_bytes:
            foto_bytes = raw_bytes

    if foto_bytes is None and not tiene_manual:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Debe adjuntar la fotografía de la confronta o ingresar el número de comensales manualmente.",
        )

    # 1. Invocar Gemini 2.5 Flash (+ RAG histórico de Gualaquiza)
    analisis_llm, fechas_rag, advertencias = gemini_rancho_service.analizar_confronta_y_menu(
        desayuno=des_txt,
        lunch=lun_txt,
        almuerzo=alm_txt,
        merienda=mer_txt,
        foto_bytes=foto_bytes,
        permitir_fallback_local=tiene_manual,
    )

    if analisis_llm.comensales_confronta.observacion_confronta:
        obs = analisis_llm.comensales_confronta.observacion_confronta.strip()
        if obs and not analisis_llm.comensales_confronta.detectado_en_imagen and foto_bytes:
            advertencias.append(obs)

    # 2. Resolver conteo definitivo de comensales (Prioridad: desglose explícito > OCR válido > comensales_manual)
    ocr = analisis_llm.comensales_confronta
    ocr_valido = ocr.detectado_en_imagen and (ocr.desayuno + ocr.almuerzo + ocr.merienda) > 0

    if any(v is not None for v in (manual_des, manual_alm, manual_mer)):
        base_f = manual_base or 0
        n_des = manual_des if manual_des is not None else (ocr.desayuno if ocr_valido else base_f)
        n_alm = manual_alm if manual_alm is not None else (ocr.almuerzo if ocr_valido else base_f)
        n_mer = manual_mer if manual_mer is not None else (ocr.merienda if ocr_valido else base_f)
    elif ocr_valido:
        n_des = max(ocr.desayuno, 0)
        n_alm = max(ocr.almuerzo, 0)
        n_mer = max(ocr.merienda, 0)
    elif manual_base and manual_base > 0:
        n_des = manual_base if des_txt else 0
        n_alm = manual_base if alm_txt else 0
        n_mer = manual_base if mer_txt else 0
        # Si solo escribieron lunch, asignar base a desayuno para cálculo de ingreso mínimo
        if (n_des + n_alm + n_mer) == 0:
            n_des = manual_base
        if foto_bytes is not None:
            advertencias.append(
                "No se distinguieron números claros en la foto; se aplicó el respaldo de comensales manuales."
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "No se pudo extraer el número de comensales de la imagen de la confronta. "
                "Tome una fotografía más nítida y nivelada o ingrese 'comensales_manual'."
            ),
        )

    comensales_resumen = ComensalesResumen(
        desayuno=n_des,
        almuerzo=n_alm,
        merienda=n_mer,
        total_raciones=n_des + n_alm + n_mer,
    )

    # 3. Ejecutar Motor Determinista Contable (SRS 3.1, 3.2, 3.3 y 3.4 -> Saldo $0.00)
    return rancho_solver.resolver(
        analisis=analisis_llm,
        comensales=comensales_resumen,
        fechas_rag=fechas_rag,
        advertencias_previas=advertencias,
    )
