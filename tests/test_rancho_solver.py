import math

import pytest

from app.models.api_schemas import ComensalesResumen
from app.models.llm_schemas import (
    AnalisisRanchoLLM,
    AnalisisTiempoComidaLLM,
    ComensalesExtraidosLLM,
    InsumoSecundarioLLM,
    ProteinaRigidaLLM,
)
from app.services.catalog_service import catalog_service
from app.services.menu_rag_service import menu_rag_service
from app.services.rancho_solver import rancho_solver


def test_srs_3_1_calculo_ingresos():
    # Desayuno 145 * 1.55 = 224.75 | Almuerzo 167 * 3.05 = 509.35 | Merienda 136 * 1.55 = 210.80 -> Total 944.90
    ingresos = rancho_solver.calcular_ingresos(145, 167, 136)
    assert float(ingresos) == 944.90


def test_srs_3_3_categorizacion_obligatoria():
    queso = catalog_service.resolve_especie("QUESO")
    leche = catalog_service.resolve_especie("LECHE")
    salchicha = catalog_service.resolve_especie("SALCHICHA")
    jamon = catalog_service.resolve_especie("JAMON")
    mondongo = catalog_service.resolve_especie("MONDONGO")
    durazno = catalog_service.resolve_especie("DURAZNO")
    granadilla = catalog_service.resolve_especie("GRANADILLA")

    assert queso is not None and queso["categoria"] == "BARRACA Y BODEGA"
    assert leche is not None and leche["categoria"] == "BARRACA Y BODEGA"
    assert salchicha is not None and salchicha["categoria"] == "TERCENA"
    assert jamon is not None and jamon["categoria"] == "TERCENA"
    assert mondongo is not None and mondongo["categoria"] == "TERCENA"
    assert durazno is not None and isinstance(durazno["cant_por_100_raciones"], float)
    assert granadilla is not None and isinstance(granadilla["cant_por_100_raciones"], float)


def test_rag_historico_recupera_dias_similares():
    similares = menu_rag_service.retrieve_similar_days(
        desayuno="MOTE SUCIO CON CHICHARRON Y HUEVO FRITO",
        lunch="",
        almuerzo="SOPA DE HUESO BLANCO | SECO DE CARNE DE CERDO Y ENSALADA RUSA",
        merienda="LOMO SALTEADO CON AGUA AROMATICA Y PAN",
        top_k=3,
    )
    assert len(similares) == 3
    # El día 2026-03-03 tiene exactamente mote sucio, hueso blanco, seco de cerdo y lomo salteado
    assert similares[0].fecha == "2026-03-03"
    assert len(similares[0].compras_reales) > 10


def test_srs_3_2_y_3_4_reglas_rigidas_y_cuadre_exacto_cero():
    comensales = ComensalesResumen(
        desayuno=149,
        almuerzo=167,
        merienda=136,
        total_raciones=452,
    )
    # Merienda NO lleva arroz (Hot Dog), Desayuno y Almuerzo SÍ llevan arroz (149 + 167 = 316 -> 316/4 = 79 lb)
    # Azúcar: ceil(452 / 10) = 46 lb
    # Huevos en desayuno: 149 u
    # Pollo en almuerzo: ceil(167 / 10) * 6 = 17 * 6 = 102 lb
    # Hueso blanco en almuerzo: ceil(167 / 6) = 28 lb
    # Carne de cerdo en desayuno: ceil(149 / 4) = 38 lb
    # Durazno en almuerzo: 167 u
    # Pan NO está en el menú (aunque lo metamos como trampa en secundarios, debe quedar excluido)
    analisis = AnalisisRanchoLLM(
        comensales_confronta=ComensalesExtraidosLLM(
            detectado_en_imagen=True,
            desayuno=149,
            almuerzo=167,
            merienda=136,
        ),
        comidas=[
            AnalisisTiempoComidaLLM(
                tiempo="desayuno",
                lleva_arroz=True,
                lleva_huevo_unidad=True,
                lleva_pan_unidad=False,
                especie_panaderia="",
                proteinas_rigidas=[
                    ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CARNE DE CERDO")
                ],
                frutas_por_unidad=[],
            ),
            AnalisisTiempoComidaLLM(
                tiempo="almuerzo",
                lleva_arroz=True,
                lleva_huevo_unidad=False,
                lleva_pan_unidad=False,
                especie_panaderia="",
                proteinas_rigidas=[
                    ProteinaRigidaLLM(tipo_regla="HUESO_MENUDENCIA", especie_catalogo="HUESO BLANCO"),
                    ProteinaRigidaLLM(tipo_regla="POLLO", especie_catalogo="POLLO"),
                ],
                frutas_por_unidad=["DURAZNO"],
            ),
            AnalisisTiempoComidaLLM(
                tiempo="merienda",
                lleva_arroz=False,
                lleva_huevo_unidad=False,
                lleva_pan_unidad=False,
                especie_panaderia="",
                proteinas_rigidas=[],
                frutas_por_unidad=[],
            ),
        ],
        insumos_secundarios=[
            InsumoSecundarioLLM(especie_catalogo="PAN", cantidad_sugerida=100),  # Trampa: debe bloquearse
            InsumoSecundarioLLM(especie_catalogo="PAPA", cantidad_sugerida=60),
            InsumoSecundarioLLM(especie_catalogo="CEBOLLA", cantidad_sugerida=18),
            InsumoSecundarioLLM(especie_catalogo="TOMATE", cantidad_sugerida=20),
            InsumoSecundarioLLM(especie_catalogo="NARANJILLA", cantidad_sugerida=30),
            InsumoSecundarioLLM(especie_catalogo="LENTEJA", cantidad_sugerida=15),
            InsumoSecundarioLLM(especie_catalogo="PAN DE HOT DOG", cantidad_sugerida=17),
            InsumoSecundarioLLM(especie_catalogo="SALCHICHA", cantidad_sugerida=10),
        ],
        resumen_ejecutivo="Prueba integral de reglas rígidas y cuadre contable.",
    )

    res = rancho_solver.resolver(analisis=analisis, comensales=comensales, fechas_rag=["2026-03-02"])
    por_especie = {m.especie: m for m in res.materiales}

    # Verificar cantidades inalterables (SRS 3.2)
    assert por_especie["ARROZ"].cantidad == 79.0
    assert por_especie["AZUCAR"].cantidad == 46.0
    assert por_especie["HUEVO"].cantidad == 149.0
    assert por_especie["POLLO"].cantidad == 102.0
    assert por_especie["POLLO"].cantidad % 6 == 0
    assert por_especie["HUESO BLANCO"].cantidad == 28.0
    assert por_especie["CARNE DE CERDO"].cantidad == 38.0
    assert por_especie["DURAZNO"].cantidad == 167.0
    assert por_especie["BIDON DE AGUA"].cantidad == 12.0
    assert por_especie["GAS"].cantidad == 4.0
    assert "PAN" not in por_especie  # Excluido porque ningún tiempo de comida llevó pan explícito

    # Verificar exactitud contable (SRS 3.4: SALDO ACTUAL == $0.00)
    assert res.balance is not None
    assert res.balance.saldo_actual == 0.0
    suma_subtotales = round(sum(round(m.cantidad * m.precio_unitario, 2) for m in res.materiales), 2)
    assert suma_subtotales == res.balance.ingresos_confronta
    assert res.total_estimado == res.balance.ingresos_confronta


@pytest.mark.parametrize(
    "n_des,n_alm,n_mer,tipo_prot,esp_prot,divisor_esperado",
    [
        (130, 146, 120, "PESCADO_ALBACORA", "ALBACORA", 4.86),
        (160, 175, 140, "MONDONGO", "MONDONGO", 4.0),
        (155, 181, 143, "CAMARON", "CAMARON", 30.0 / 7.0),
    ],
)
def test_escenarios_mariscos_mondongo_y_pan_explicito(
    n_des, n_alm, n_mer, tipo_prot, esp_prot, divisor_esperado
):
    comensales = ComensalesResumen(
        desayuno=n_des,
        almuerzo=n_alm,
        merienda=n_mer,
        total_raciones=n_des + n_alm + n_mer,
    )
    analisis = AnalisisRanchoLLM(
        comensales_confronta=ComensalesExtraidosLLM(
            detectado_en_imagen=True, desayuno=n_des, almuerzo=n_alm, merienda=n_mer
        ),
        comidas=[
            AnalisisTiempoComidaLLM(
                tiempo="desayuno",
                lleva_arroz=False,
                lleva_huevo_unidad=True,
                lleva_pan_unidad=True,
                especie_panaderia="PAN",
                proteinas_rigidas=[
                    ProteinaRigidaLLM(tipo_regla="POLLO", especie_catalogo="POLLO")
                ],
                frutas_por_unidad=["GRANADILLA"],
            ),
            AnalisisTiempoComidaLLM(
                tiempo="almuerzo",
                lleva_arroz=True,
                lleva_huevo_unidad=False,
                lleva_pan_unidad=False,
                proteinas_rigidas=[
                    ProteinaRigidaLLM(tipo_regla=tipo_prot, especie_catalogo=esp_prot)
                ],
                frutas_por_unidad=[],
            ),
            AnalisisTiempoComidaLLM(
                tiempo="merienda",
                lleva_arroz=True,
                lleva_huevo_unidad=False,
                lleva_pan_unidad=False,
                proteinas_rigidas=[
                    ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CARNE DE TERNERA")
                ],
                frutas_por_unidad=[],
            ),
        ],
        insumos_secundarios=[
            InsumoSecundarioLLM(especie_catalogo="YUCA", cantidad_sugerida=45),
            InsumoSecundarioLLM(especie_catalogo="CEBOLLA", cantidad_sugerida=25),
            InsumoSecundarioLLM(especie_catalogo="MANI", cantidad_sugerida=8),
            InsumoSecundarioLLM(especie_catalogo="SANDIA", cantidad_sugerida=6),
        ],
        resumen_ejecutivo="Escenario parametrizado.",
    )

    res = rancho_solver.resolver(analisis=analisis, comensales=comensales)
    por_esp = {m.especie: m for m in res.materiales}

    # Pollo en desayuno usa divisor 11 * 6 lb
    assert por_esp["POLLO"].cantidad == math.ceil(n_des / 11) * 6
    assert por_esp["PAN"].cantidad == float(n_des)
    assert por_esp["GRANADILLA"].cantidad == float(n_des)

    if tipo_prot == "CAMARON":
        esperado_prot = math.ceil((n_alm * 7) / 30)
    else:
        esperado_prot = math.ceil(n_alm / divisor_esperado)
    assert por_esp[esp_prot].cantidad == float(esperado_prot)

    assert res.balance is not None
    assert res.balance.saldo_actual == 0.0
    suma_subtotales = round(sum(round(m.cantidad * m.precio_unitario, 2) for m in res.materiales), 2)
    assert suma_subtotales == res.balance.ingresos_confronta
