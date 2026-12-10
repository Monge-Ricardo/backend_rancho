import io
from PIL import Image
from fastapi.testclient import TestClient

from app.main import app
from app.models.llm_schemas import (
    AnalisisRanchoLLM,
    AnalisisTiempoComidaLLM,
    ComensalesExtraidosLLM,
    InsumoSecundarioLLM,
    ProteinaRigidaLLM,
)
from app.services.gemini_service import gemini_rancho_service

client = TestClient(app)


def _get_auth_headers() -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "economo", "password": "rancho2026"},
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _make_dummy_confronta_jpeg() -> bytes:
    img = Image.new("RGB", (640, 480), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_health_endpoint():
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["tarifas"] == {"desayuno": 1.55, "almuerzo": 3.05, "merienda": 1.55}
    assert body["fijos_diarios"] == {"bidones_agua": 12, "cilindros_gas": 4}
    assert body["catalogo_items"] >= 135
    assert body["menus_historicos"] == 31


def test_auth_login_and_unauthorized():
    bad = client.post("/api/v1/auth/login", json={"username": "economo", "password": "wrong"})
    assert bad.status_code == 401

    unauth = client.get("/api/v1/catalogo")
    assert unauth.status_code == 401

    headers = _get_auth_headers()
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["username"] == "economo"


def test_catalogo_y_menus_endpoints_compatibilidad_android():
    headers = _get_auth_headers()

    cats = client.get("/api/v1/catalogo/categorias", headers=headers)
    assert cats.status_code == 200
    cats_data = cats.json()
    assert len(cats_data) == 6
    assert all("nombre" in c and "total_productos" in c for c in cats_data)

    prods = client.get("/api/v1/catalogo", params={"categoria": "TERCENA", "q": "mondongo"}, headers=headers)
    assert prods.status_code == 200
    items = prods.json()
    assert len(items) == 1
    assert items[0]["especie"] == "MONDONGO"
    assert items[0]["cant_por_100_raciones"] is not None

    menus = client.get("/api/v1/menus", headers=headers)
    assert menus.status_code == 200
    assert len(menus.json()) == 31

    detalle = client.get("/api/v1/menus/2026-03-01", headers=headers)
    assert detalle.status_code == 200
    assert len(detalle.json()["compras_reales"]) > 0


def test_generar_lista_con_foto_confronta_multipart(monkeypatch):
    headers = _get_auth_headers()

    def fake_gemini_analizar(desayuno, lunch, almuerzo, merienda, foto_bytes=None, permitir_fallback_local=False):
        assert foto_bytes is not None
        analisis = AnalisisRanchoLLM(
            comensales_confronta=ComensalesExtraidosLLM(
                detectado_en_imagen=True,
                desayuno=150,
                almuerzo=165,
                merienda=130,
                observacion_confronta="Confronta leída con nitidez.",
            ),
            comidas=[
                AnalisisTiempoComidaLLM(
                    tiempo="desayuno",
                    lleva_arroz=True,
                    lleva_huevo_unidad=True,
                    lleva_pan_unidad=False,
                    proteinas_rigidas=[
                        ProteinaRigidaLLM(tipo_regla="POLLO", especie_catalogo="POLLO")
                    ],
                    frutas_por_unidad=[],
                ),
                AnalisisTiempoComidaLLM(
                    tiempo="almuerzo",
                    lleva_arroz=True,
                    lleva_huevo_unidad=False,
                    lleva_pan_unidad=False,
                    proteinas_rigidas=[
                        ProteinaRigidaLLM(tipo_regla="HUESO_MENUDENCIA", especie_catalogo="HUESO BLANCO"),
                        ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CHULETA"),
                    ],
                    frutas_por_unidad=["MANZANA"],
                ),
                AnalisisTiempoComidaLLM(
                    tiempo="merienda",
                    lleva_arroz=True,
                    lleva_huevo_unidad=False,
                    lleva_pan_unidad=True,
                    especie_panaderia="PAN",
                    proteinas_rigidas=[
                        ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CARNE DE TERNERA")
                    ],
                    frutas_por_unidad=[],
                ),
            ],
            insumos_secundarios=[
                InsumoSecundarioLLM(especie_catalogo="PAPA", cantidad_sugerida=65),
                InsumoSecundarioLLM(especie_catalogo="FREJOL", cantidad_sugerida=20),
                InsumoSecundarioLLM(especie_catalogo="PINA", cantidad_sugerida=5),
            ],
            resumen_ejecutivo="Confronta de 445 raciones procesada con Gemini 2.5 Flash.",
        )
        return analisis, ["2026-03-01", "2026-03-03"], []

    monkeypatch.setattr(gemini_rancho_service, "analizar_confronta_y_menu", fake_gemini_analizar)

    jpeg_bytes = _make_dummy_confronta_jpeg()
    resp = client.post(
        "/api/v1/rancho/generar-lista",
        headers=headers,
        files={"foto_confronta": ("confronta.jpg", jpeg_bytes, "image/jpeg")},
        data={
            "desayuno": "SECO DE POLLO CON HUEVO FRITO | JUGO DE PINA",
            "lunch": "",
            "almuerzo": "SOPA DE HUESO BLANCO | ARROZ CON CHULETA Y MENESTRA DE FREJOL | MANZANA",
            "merienda": "ARROZ CON ESTOFADO DE RES | AGUA AROMATICA CON PAN",
            "comensales_manual": "null",  # Swagger UI pre-rellena "null" en campos string|null
            "comensales_desayuno": "null",
            "comensales_almuerzo": "",
            "comensales_merienda": "None",
        },
    )
    assert resp.status_code == 200
    data = resp.json()

    # Validar campos exactos del contrato Android Kotlin
    assert data["comensales_detectados"] == {
        "desayuno": 150,
        "almuerzo": 165,
        "merienda": 130,
        "total_raciones": 445,
    }
    assert isinstance(data["resumen_ia"], str) and len(data["resumen_ia"]) > 10
    assert data["balance"]["saldo_actual"] == 0.0
    assert data["total_estimado"] == data["balance"]["ingresos_confronta"]
    assert len(data["materiales"]) > 8


def test_failover_automatico_ante_503_y_429_de_google(monkeypatch):
    from app.core.config import settings
    from google import genai

    called_models: list[str] = []

    class FakeResponse:
        def __init__(self):
            self.parsed = AnalisisRanchoLLM(
                comensales_confronta=ComensalesExtraidosLLM(
                    detectado_en_imagen=True,
                    desayuno=145,
                    almuerzo=147,
                    merienda=126,
                    observacion_confronta="OK tras failover.",
                ),
                comidas=[
                    AnalisisTiempoComidaLLM(
                        tiempo="almuerzo",
                        lleva_arroz=True,
                        lleva_huevo_unidad=False,
                        lleva_pan_unidad=False,
                        proteinas_rigidas=[
                            ProteinaRigidaLLM(tipo_regla="CARNE_PURA", especie_catalogo="CHULETA")
                        ],
                        frutas_por_unidad=[],
                    )
                ],
                insumos_secundarios=[
                    InsumoSecundarioLLM(especie_catalogo="PAPA", cantidad_sugerida=50)
                ],
                resumen_ejecutivo="Recuperado automáticamente tras 503.",
            )
            self.text = ""

    class FakeModels:
        def generate_content(self, model, contents, config):
            called_models.append(model)
            if len(called_models) == 1:
                raise RuntimeError("503 UNAVAILABLE. {'error': {'code': 503, 'status': 'UNAVAILABLE'}}")
            if len(called_models) == 2:
                raise RuntimeError("429 RESOURCE_EXHAUSTED. Quota exceeded.")
            return FakeResponse()

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-valid-key-for-test")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(genai, "Client", FakeClient)

    analisis, _rag, adv = gemini_rancho_service.analizar_confronta_y_menu(
        desayuno="",
        lunch="",
        almuerzo="ARROZ CON CHULETA",
        merienda="",
        foto_bytes=_make_dummy_confronta_jpeg(),
    )
    # Verifica que ignoró gemini-2.5-flash sin llamarlo y saltó 503 -> 429 -> 3er modelo exitoso
    assert "gemini-2.5-flash" not in called_models
    assert called_models == ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.1-flash-lite"]
    assert analisis.comensales_confronta.almuerzo == 147
    assert adv == []

