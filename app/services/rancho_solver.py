from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
import math
from typing import Optional

from app.core.config import settings
from app.models.api_schemas import (
    BalanceContable,
    ComensalesResumen,
    GenerarListaResponse,
    MaterialSugerido,
)
from app.models.llm_schemas import AnalisisRanchoLLM, AnalisisTiempoComidaLLM
from app.services.catalog_service import (
    CatalogService,
    FRUTAS_UNIDAD_SRS,
    ORDEN_CATEGORIAS,
    catalog_service,
    normalizar_texto,
)

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def to_dec(val: float | int | str | Decimal) -> Decimal:
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val))


def round_cent(val: Decimal) -> Decimal:
    return val.quantize(CENT, rounding=ROUND_HALF_UP)


def ceil_int(val: Decimal) -> Decimal:
    return val.to_integral_value(rounding=ROUND_CEILING)


def round_to_step(val: Decimal, step: Decimal) -> Decimal:
    """Redondea una cantidad hacia arriba o al múltiplo más cercano de paso_compra (>= step)."""
    if step <= ZERO:
        step = Decimal("1")
    if val <= ZERO:
        return ZERO
    multiples = (val / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if multiples < 1:
        multiples = Decimal("1")
    return (multiples * step).normalize()


@dataclass
class LineaTrabajo:
    categoria: str
    especie: str
    unidad: str
    cantidad: Decimal
    precio_unitario: Decimal
    precio_min: Decimal
    precio_max: Decimal
    paso_compra: Decimal
    locked: bool  # True = SRS 3.2 Cantidad Inalterable
    cantidad_base: Decimal

    @property
    def subtotal(self) -> Decimal:
        return round_cent(self.cantidad * self.precio_unitario)


# Insumos base de cocina para respaldo flexible en ajuste macro/fino si el menú trae pocos secundarios
BASICOS_FLEXIBLES_COCINA = [
    ("ACEITE", Decimal("8")),
    ("CEBOLLA", Decimal("15")),
    ("TOMATE", Decimal("15")),
    ("PAPA", Decimal("40")),
    ("ZANAHORIA", Decimal("12")),
    ("PIMIENTO", Decimal("15")),
    ("SAL", Decimal("2")),
    ("AJO", Decimal("1")),
    ("HIERBITA", Decimal("1")),
    ("ACHIOTE", Decimal("1")),
    ("COMINO", Decimal("1")),
]

ESPECIES_RESERVADAS_MOTOR_RIGIDO = {
    "ARROZ",
    "AZUCAR",
    "BIDON DE AGUA",
    "GAS",
}


class RanchoSolver:
    """
    Motor Determinista Contable (SRS 3.1, 3.2, 3.3 y 3.4).
    Garantiza:
      1. Ingresos exactos según tarifas fijas de confronta.
      2. Bloqueo estricto de cantidades para insumos de rendimiento rígido (SRS 3.2).
      3. Categorización obligatoria (SRS 3.3).
      4. Algoritmo de Cuadre Contable en 3 etapas para SALDO ACTUAL = $0.00 (SRS 3.4).
    """

    def __init__(self, catalog: CatalogService = catalog_service):
        self.catalog = catalog

    def calcular_ingresos(
        self,
        n_desayuno: int,
        n_almuerzo: int,
        n_merienda: int,
        t_desayuno: Optional[Decimal] = None,
        t_almuerzo: Optional[Decimal] = None,
        t_merienda: Optional[Decimal] = None,
    ) -> Decimal:
        td = t_desayuno if t_desayuno is not None else settings.TARIFA_DESAYUNO
        ta = t_almuerzo if t_almuerzo is not None else settings.TARIFA_ALMUERZO
        tm = t_merienda if t_merienda is not None else settings.TARIFA_MERIENDA
        total = (Decimal(n_desayuno) * td) + (Decimal(n_almuerzo) * ta) + (Decimal(n_merienda) * tm)
        return round_cent(total)

    def _crear_linea(
        self,
        especie_raw: str,
        cantidad: Decimal,
        locked: bool,
        fallback_especie: Optional[str] = None,
    ) -> Optional[LineaTrabajo]:
        entry = self.catalog.resolve_especie(especie_raw)
        if entry is None and fallback_especie:
            entry = self.catalog.resolve_especie(fallback_especie)
        if entry is None or cantidad <= ZERO:
            return None

        p_unit = round_cent(to_dec(entry["ultimo_precio"]))
        p_min = round_cent(to_dec(entry["precio_min"]))
        p_max = round_cent(to_dec(entry["precio_max"]))
        paso = to_dec(entry["paso_compra"])

        return LineaTrabajo(
            categoria=entry["categoria"],
            especie=entry["especie"],
            unidad=entry["unidad"],
            cantidad=cantidad,
            precio_unitario=p_unit,
            precio_min=min(p_min, p_unit),
            precio_max=max(p_max, p_unit),
            paso_compra=paso if paso > ZERO else Decimal("1"),
            locked=locked,
            cantidad_base=cantidad,
        )

    def _comensales_por_tiempo(
        self, tiempo: str, comensales: ComensalesResumen
    ) -> int:
        if tiempo == "desayuno":
            return comensales.desayuno
        if tiempo == "lunch":
            # En planillas históricas (ej. 02-03-2026), el lunch usa la base de comensales de la mañana
            return comensales.desayuno or comensales.almuerzo
        if tiempo == "almuerzo":
            return comensales.almuerzo
        if tiempo == "merienda":
            return comensales.merienda
        return 0

    def resolver(
        self,
        analisis: AnalisisRanchoLLM,
        comensales: ComensalesResumen,
        fechas_rag: Optional[list[str]] = None,
        advertencias_previas: Optional[list[str]] = None,
    ) -> GenerarListaResponse:
        advertencias: list[str] = list(advertencias_previas or [])
        fechas_rag = fechas_rag or []

        ingresos = self.calcular_ingresos(
            comensales.desayuno, comensales.almuerzo, comensales.merienda
        )

        lineas: dict[str, LineaTrabajo] = {}

        def acumular_rigido(especie_nombre: str, cant: Decimal, fallback: Optional[str] = None) -> None:
            if cant <= ZERO:
                return
            nueva = self._crear_linea(especie_nombre, cant, locked=True, fallback_especie=fallback)
            if nueva is None:
                advertencias.append(f"Especie rígida no encontrada en catálogo: {especie_nombre}")
                return
            existente = lineas.get(nueva.especie)
            if existente:
                existente.cantidad += nueva.cantidad
                existente.cantidad_base = existente.cantidad
                existente.locked = True
            else:
                lineas[nueva.especie] = nueva

        # Indexar análisis por tiempo de comida (evitando duplicados si el LLM repite un tiempo)
        comidas_map: dict[str, AnalisisTiempoComidaLLM] = {}
        for c in analisis.comidas:
            comidas_map[c.tiempo] = c

        # ======================================================================
        # 1. REGLAS RÍGIDAS DE RENDIMIENTO (SRS 3.2 - Cantidades Inalterables)
        # ======================================================================

        # A) ARROZ: sum(N_comidas_con_arroz) / 4 -> ceil (1 lb rinde 4 personas)
        raciones_con_arroz = 0
        for tiempo_key in ("desayuno", "almuerzo", "merienda"):
            c_info = comidas_map.get(tiempo_key)
            n_tiempo = self._comensales_por_tiempo(tiempo_key, comensales)
            if c_info and c_info.lleva_arroz and n_tiempo > 0:
                raciones_con_arroz += n_tiempo
        if raciones_con_arroz > 0:
            lbs_arroz = ceil_int(Decimal(raciones_con_arroz) / Decimal("4"))
            acumular_rigido("ARROZ", lbs_arroz)

        # B) AZUCAR: (N_desayuno + N_almuerzo + N_merienda) / 10 -> ceil
        total_raciones_principales = comensales.desayuno + comensales.almuerzo + comensales.merienda
        if total_raciones_principales > 0:
            lbs_azucar = ceil_int(Decimal(total_raciones_principales) / Decimal("10"))
            acumular_rigido("AZUCAR", lbs_azucar)

        # C) AGUA Y GAS FIJOS DIARIOS
        acumular_rigido("BIDON DE AGUA", Decimal(settings.BIDONES_AGUA_FIJOS))
        acumular_rigido("GAS", Decimal(settings.CILINDROS_GAS_FIJOS))

        # D) REGLAS POR TIEMPO DE COMIDA (Huevos, Proteínas, Frutas por unidad, Panadería)
        algun_tiempo_lleva_pan = False

        for tiempo_key, c_info in comidas_map.items():
            n_com = self._comensales_por_tiempo(tiempo_key, comensales)
            if n_com <= 0:
                continue
            n_dec = Decimal(n_com)

            # Huevos: 1 unidad * N_comensales por comida con huevo duro/frito
            if c_info.lleva_huevo_unidad:
                acumular_rigido("HUEVO", n_dec)

            # Panadería / Pan explícito (SRS 3.2: Pan solo si el menú lo incluye explícitamente)
            esp_pan = normalizar_texto(c_info.especie_panaderia)
            if c_info.lleva_pan_unidad:
                algun_tiempo_lleva_pan = True
                especie_pan_final = esp_pan if esp_pan in {"PAN", "PAN DE COCO", "PAN DE LECHE"} else "PAN"
                acumular_rigido(especie_pan_final, n_dec, fallback="PAN")
            elif esp_pan and esp_pan not in {"PAN", "PAN DE COCO", "PAN DE LECHE"}:
                # Otros productos de panadería explícitos (ej. EMPANADA DE QUESO, DONA, MONCAIBA)
                entry_pan = self.catalog.resolve_especie(esp_pan)
                if entry_pan and entry_pan["categoria"] == "PANADERIA":
                    acumular_rigido(entry_pan["especie"], n_dec)

            # Frutas por unidad (1 unidad * N_comida)
            for fruta_raw in c_info.frutas_por_unidad:
                f_norm = normalizar_texto(fruta_raw)
                entry_fruta = self.catalog.resolve_especie(f_norm)
                if entry_fruta and entry_fruta["especie"] in FRUTAS_UNIDAD_SRS:
                    acumular_rigido(entry_fruta["especie"], n_dec)

            # Proteínas con reglas rígidas de rendimiento
            for prot in c_info.proteinas_rigidas:
                regla = prot.tipo_regla
                esp_prot = prot.especie_catalogo

                if regla == "POLLO":
                    # Almuerzo: ceil(N / 10) pollos * 6 lb | Desayuno/Merienda: ceil(N / 11) pollos * 6 lb
                    divisor = Decimal("10") if tiempo_key == "almuerzo" else Decimal("11")
                    n_pollos = ceil_int(n_dec / divisor)
                    lbs_pollo = n_pollos * Decimal("6")
                    acumular_rigido(esp_prot, lbs_pollo, fallback="POLLO")

                elif regla == "CARNE_PURA":
                    # 1 lb rinde 4 personas -> ceil
                    lbs_carne = ceil_int(n_dec / Decimal("4"))
                    acumular_rigido(esp_prot, lbs_carne, fallback="CARNE DE TERNERA")

                elif regla == "MONDONGO":
                    # 1 lb rinde 4 personas -> ceil
                    lbs_mondongo = ceil_int(n_dec / Decimal("4"))
                    acumular_rigido("MONDONGO", lbs_mondongo)

                elif regla == "HUESO_MENUDENCIA":
                    # 1 lb rinde 6 personas para sopas o menestrones -> ceil
                    lbs_hueso = ceil_int(n_dec / Decimal("6"))
                    acumular_rigido(esp_prot, lbs_hueso, fallback="HUESO BLANCO")

                elif regla == "CAMARON":
                    # (N * 7 camarones) / 30 camarones_por_lb -> ceil
                    lbs_camaron = ceil_int((n_dec * Decimal("7")) / Decimal("30"))
                    acumular_rigido("CAMARON", lbs_camaron)

                elif regla == "PESCADO_ALBACORA":
                    # N / 4.86 -> ceil
                    lbs_pescado = ceil_int(n_dec / Decimal("4.86"))
                    acumular_rigido(esp_prot, lbs_pescado, fallback="ALBACORA")

        # ======================================================================
        # 2. INSUMOS SECUNDARIOS FLEXIBLES (locked = False)
        # ======================================================================
        factor_raciones = Decimal(max(total_raciones_principales, 100)) / Decimal("450")

        for sec in analisis.insumos_secundarios:
            entry = self.catalog.resolve_especie(sec.especie_catalogo)
            if not entry:
                continue
            esp = entry["especie"]

            # Nunca sobreescribir un ítem bloqueado ni permitir PAN si no fue declarado explícitamente
            if esp in lineas or esp in ESPECIES_RESERVADAS_MOTOR_RIGIDO:
                continue
            if esp in {"PAN", "PAN DE COCO", "PAN DE LECHE"} and not algun_tiempo_lleva_pan:
                continue
            if esp in FRUTAS_UNIDAD_SRS:
                # Si una fruta por unidad viene solo como secundario, evitar violar regla por unidad
                continue

            paso = to_dec(entry["paso_compra"])
            sugerida = to_dec(max(sec.cantidad_sugerida, 0.0))
            if sugerida <= ZERO:
                ref_100 = to_dec(entry.get("cant_por_100_raciones") or 1.0)
                sugerida = (ref_100 * Decimal(max(total_raciones_principales, 100))) / Decimal("100")

            cant_ajustada = round_to_step(sugerida, paso)
            linea_sec = self._crear_linea(esp, cant_ajustada, locked=False)
            if linea_sec:
                lineas[esp] = linea_sec

        # Asegurar insumos básicos de cocina reales de Gualaquiza si el LLM omitió secundarios básicos
        for esp_basica, cant_ref_450 in BASICOS_FLEXIBLES_COCINA:
            if esp_basica not in lineas:
                entry = self.catalog.resolve_especie(esp_basica)
                if not entry:
                    continue
                paso = to_dec(entry["paso_compra"])
                escala = cant_ref_450 * factor_raciones if cant_ref_450 > Decimal("2") else cant_ref_450
                cant_inicial = round_to_step(max(escala, paso), paso)
                linea_b = self._crear_linea(esp_basica, cant_inicial, locked=False)
                if linea_b:
                    lineas[esp_basica] = linea_b

        # ======================================================================
        # 3. ALGORITMO DE CUADRE CONTABLE (SRS 3.4 -> SALDO ACTUAL = $0.00)
        # ======================================================================
        self._cuadrar_balance(lineas, ingresos, advertencias)

        # Construir respuesta ordenada por categoría oficial y nombre de especie
        ordenadas = sorted(
            [l for l in lineas.values() if l.cantidad > ZERO],
            key=lambda item: (
                ORDEN_CATEGORIAS.index(item.categoria) if item.categoria in ORDEN_CATEGORIAS else 99,
                item.especie,
            ),
        )

        materiales_out = [
            MaterialSugerido(
                categoria=l.categoria,
                especie=l.especie,
                unidad=l.unidad,
                cantidad=float(l.cantidad),
                precio_unitario=float(l.precio_unitario),
                subtotal=float(l.subtotal),
                bloqueado_regla_rigida=l.locked,
            )
            for l in ordenadas
        ]

        egresos_finales = sum((l.subtotal for l in ordenadas), ZERO)
        saldo_final = round_cent(ingresos - egresos_finales)

        balance = BalanceContable(
            ingresos_confronta=float(ingresos),
            egresos_totales=float(egresos_finales),
            saldo_actual=float(saldo_final),
            tarifa_desayuno=float(settings.TARIFA_DESAYUNO),
            tarifa_almuerzo=float(settings.TARIFA_ALMUERZO),
            tarifa_merienda=float(settings.TARIFA_MERIENDA),
            menus_referencia_rag=fechas_rag,
        )

        resumen_base = analisis.resumen_ejecutivo.strip() or "Lista generada conforme a reglas del Rancho Gualaquiza."
        resumen_completo = (
            f"{resumen_base} Ingresos confronta: ${ingresos:.2f} | "
            f"Egresos: ${egresos_finales:.2f} | Saldo actual: ${saldo_final:.2f}."
        )

        return GenerarListaResponse(
            comensales_detectados=comensales,
            resumen_ia=resumen_completo,
            total_estimado=float(egresos_finales),
            materiales=materiales_out,
            advertencias=advertencias,
            balance=balance,
        )

    def _egresos_actuales(self, lineas: dict[str, LineaTrabajo]) -> Decimal:
        return sum((l.subtotal for l in lineas.values() if l.cantidad > ZERO), ZERO)

    def _cuadrar_balance(
        self,
        lineas: dict[str, LineaTrabajo],
        ingresos: Decimal,
        advertencias: list[str],
    ) -> None:
        """
        Ejecuta en orden SRS 3.4:
          1) Ajuste Macro (|Δ| > $1.00): cantidades de verduras y abarrotes secundarios (locked=False).
          2) Ajuste Medio ($0.10 <= |Δ| <= $1.00): V/UNITARIO en productos de volumen dentro de banda.
          3) Ajuste Fino ($0.01 <= |Δ| <= $0.09): V/UNITARIO ±$0.01 en ítem de baja cantidad hasta Δ = $0.00.
        """
        flexibles = [
            l for l in lineas.values()
            if not l.locked and l.categoria in {"VERDURAS Y HORTALIZAS", "BARRACA Y BODEGA"}
        ]
        # Priorizar verduras y abarrotes de mayor rotación para absorber diferencias macro
        flexibles.sort(
            key=lambda l: (
                0 if l.categoria == "VERDURAS Y HORTALIZAS" else 1,
                -l.subtotal,
            )
        )

        # Verificar caso extremo: costos rígidos bloqueados ya superan ingresos (ej. prueba con 2 comensales)
        costo_rigidos = sum((l.subtotal for l in lineas.values() if l.locked), ZERO)
        if costo_rigidos > ingresos:
            # Reducir secundarios a cero sin tocar jamás los bloqueados
            for fl in list(lineas.keys()):
                if not lineas[fl].locked:
                    del lineas[fl]
            advertencias.append(
                f"Los insumos rígidos obligatorios (${costo_rigidos:.2f}) superan los ingresos de la confronta "
                f"(${ingresos:.2f}) debido a un número muy bajo de comensales. Se respetaron las cantidades rígidas."
            )
            return

        # ----------------------------------------------------------------------
        # PASO 1: AJUSTE MACRO (|Δ| > $1.00) variando cantidades no bloqueadas
        # ----------------------------------------------------------------------
        delta = ingresos - self._egresos_actuales(lineas)

        # 1A) Si falta gastar presupuesto (delta > $1.00): incrementar secundarios por paso_compra
        if delta > Decimal("1.00") and flexibles:
            # Evitar inflar los ítems ancla de cantidad 1 usados para ajuste fino (COMINO, ACHIOTE)
            candidatos_subida = [
                l for l in flexibles if l.especie not in {"COMINO", "ACHIOTE", "HIERBITA"}
            ] or flexibles

            for max_mult in (Decimal("3"), Decimal("6"), Decimal("15"), Decimal("50")):
                progreso = True
                while delta > Decimal("1.00") and progreso:
                    progreso = False
                    for item in candidatos_subida:
                        if delta <= Decimal("1.00"):
                            break
                        costo_paso = round_cent(item.paso_compra * item.precio_unitario)
                        if costo_paso <= ZERO:
                            continue
                        tope = max(item.cantidad_base * max_mult, item.paso_compra * max_mult)
                        if item.cantidad + item.paso_compra <= tope and costo_paso <= delta + Decimal("0.45"):
                            item.cantidad += item.paso_compra
                            delta = ingresos - self._egresos_actuales(lineas)
                            progreso = True

        # 1B) Si los egresos iniciales superan ingresos (delta < -$1.00): reducir secundarios por paso_compra
        if delta < Decimal("-1.00") and flexibles:
            candidatos_bajada = sorted(flexibles, key=lambda l: -l.subtotal)
            progreso = True
            while delta < Decimal("-1.00") and progreso:
                progreso = False
                for item in candidatos_bajada:
                    if delta >= Decimal("-1.00"):
                        break
                    if item.cantidad - item.paso_compra >= item.paso_compra:
                        item.cantidad -= item.paso_compra
                        delta = ingresos - self._egresos_actuales(lineas)
                        progreso = True

            # Si aún excede ingresos con todos en 1 paso_compra, retirar secundarios no esenciales (dejando 1 ancla)
            if delta < Decimal("-1.00"):
                ancla_reservada = False
                for item in sorted(flexibles, key=lambda l: l.subtotal):
                    if not ancla_reservada and item.cantidad == Decimal("1"):
                        ancla_reservada = True
                        continue
                for item in sorted(flexibles, key=lambda l: -l.subtotal):
                    if delta >= Decimal("-0.50"):
                        break
                    if item.especie in {"ACHIOTE", "SAL"} and item.cantidad == Decimal("1"):
                        continue
                    item.cantidad = ZERO
                    delta = ingresos - self._egresos_actuales(lineas)

        # Limpiar líneas que quedaron en cantidad 0
        for k in [esp for esp, l in lineas.items() if l.cantidad <= ZERO]:
            del lineas[k]

        # ----------------------------------------------------------------------
        # PASO 2: AJUSTE MEDIO ($0.10 <= |Δ| <= $1.00 o remanente de paso_compra)
        # Ajusta V/UNITARIO a 2 decimales en productos de alto volumen dentro de banda
        # ----------------------------------------------------------------------
        delta = ingresos - self._egresos_actuales(lineas)
        if abs(delta) >= Decimal("0.10"):
            volumen_items = sorted(
                [l for l in lineas.values() if l.cantidad >= Decimal("4")],
                key=lambda l: (
                    0 if l.precio_max > l.precio_min else 1,
                    -l.cantidad,
                ),
            )
            for item in volumen_items:
                if abs(delta) < Decimal("0.10"):
                    break
                # Usar banda histórica real; si en marzo fue plana, permitir ±10% operativo
                b_min = item.precio_min
                b_max = item.precio_max
                if b_min == b_max:
                    b_min = max(Decimal("0.05"), round_cent(item.precio_unitario * Decimal("0.90")))
                    b_max = round_cent(item.precio_unitario * Decimal("1.10"))

                # Cuántos centavos por unidad podemos mover sin pasar de delta
                cambio_por_centavo = round_cent(item.cantidad * CENT)
                if cambio_por_centavo <= ZERO:
                    continue

                pasos_cent = int((abs(delta) / cambio_por_centavo).to_integral_value(rounding=ROUND_FLOOR))
                if pasos_cent <= 0:
                    continue

                signo = Decimal("1") if delta > ZERO else Decimal("-1")
                nuevo_p = item.precio_unitario + (signo * CENT * Decimal(pasos_cent))
                nuevo_p = max(b_min, min(b_max, nuevo_p))
                if nuevo_p != item.precio_unitario:
                    item.precio_unitario = nuevo_p
                    delta = ingresos - self._egresos_actuales(lineas)

        # ----------------------------------------------------------------------
        # PASO 3: AJUSTE FINO DE CENTAVOS (Lograr SALDO ACTUAL = $0.00 exacto)
        # Prioriza ítems de cantidad baja (1 o 2 unidades, ej. COMINO, ACHIOTE, VERDE, GAS)
        # ----------------------------------------------------------------------
        delta = ingresos - self._egresos_actuales(lineas)
        if delta == ZERO:
            return

        # 3A) Buscar ítem existente con cantidad == 1 (absorbe cualquier centavo exacto sin error)
        preferidos_fino = {"COMINO", "ACHIOTE", "HIERBITA", "AJO", "SAL", "VERDE"}
        candidatos_q1 = sorted(
            [l for l in lineas.values() if l.cantidad == Decimal("1")],
            key=lambda l: (0 if l.especie in preferidos_fino else 1, l.locked, -l.precio_unitario),
        )
        for item in candidatos_q1:
            nuevo_p = item.precio_unitario + delta
            if nuevo_p >= Decimal("0.05"):
                item.precio_unitario = round_cent(nuevo_p)
                if ingresos - self._egresos_actuales(lineas) == ZERO:
                    return

        # 3B) Buscar ítem de cantidad baja entera (2..6, incluyendo GAS=4) que divida exactamente los centavos
        delta = ingresos - self._egresos_actuales(lineas)
        delta_cents = int((delta / CENT).to_integral_value(rounding=ROUND_HALF_UP))

        baja_cant = sorted(
            [
                l for l in lineas.values()
                if l.cantidad == l.cantidad.to_integral_value() and Decimal("2") <= l.cantidad <= Decimal("8")
            ],
            key=lambda l: (0 if l.especie in {"COMINO", "VERDE", "GAS"} else 1, l.cantidad),
        )
        for item in baja_cant:
            q_int = int(item.cantidad)
            if delta_cents % q_int == 0:
                ajuste_unit = CENT * Decimal(delta_cents // q_int)
                if item.precio_unitario + ajuste_unit >= Decimal("0.05"):
                    item.precio_unitario = round_cent(item.precio_unitario + ajuste_unit)
                    if ingresos - self._egresos_actuales(lineas) == ZERO:
                        return

        # 3C) Combinación exacta de 2 ítems con cantidades coprimas (identidad de Bézout en centavos)
        enteros = [
            l for l in lineas.values()
            if l.cantidad == l.cantidad.to_integral_value() and Decimal("1") <= l.cantidad <= Decimal("25")
        ]
        for i in range(len(enteros)):
            for j in range(i + 1, len(enteros)):
                it1, it2 = enteros[i], enteros[j]
                q1, q2 = int(it1.cantidad), int(it2.cantidad)
                if math.gcd(q1, q2) != 1:
                    continue
                mejor_par: Optional[tuple[int, int]] = None
                for a in range(-25, 26):
                    rem = delta_cents - (a * q1)
                    if rem % q2 == 0:
                        b = rem // q2
                        p1_new = it1.precio_unitario + (CENT * Decimal(a))
                        p2_new = it2.precio_unitario + (CENT * Decimal(b))
                        if p1_new >= Decimal("0.05") and p2_new >= Decimal("0.05"):
                            if mejor_par is None or (abs(a) + abs(b)) < (abs(mejor_par[0]) + abs(mejor_par[1])):
                                mejor_par = (a, b)
                if mejor_par is not None:
                    it1.precio_unitario = round_cent(it1.precio_unitario + CENT * Decimal(mejor_par[0]))
                    it2.precio_unitario = round_cent(it2.precio_unitario + CENT * Decimal(mejor_par[1]))
                    if ingresos - self._egresos_actuales(lineas) == ZERO:
                        return

        # 3D) Respaldo final garantizado: insertar 1 unidad de ACHIOTE o COMINO si cabe en ingresos
        delta = ingresos - self._egresos_actuales(lineas)
        if delta > Decimal("0.05"):
            ancla = self._crear_linea("ACHIOTE", Decimal("1"), locked=False)
            if ancla:
                ancla.precio_unitario = round_cent(delta)
                lineas[ancla.especie] = ancla


rancho_solver = RanchoSolver()
