# Backend Rancho Gualaquiza — FastAPI + Gemini 2.5 Flash + Solver Contable

Backend REST desacoplado para la aplicación móvil en **Android Studio (Kotlin)** del **Rancho del Batallón de Selva N.63 Gualaquiza**.

Combina:
1. **IA Multimodal (`gemini-2.5-flash` con `google-genai`):** Lectura OCR de la fotografía de la **confronta diaria** y descomposición semántica del menú con *Structured Outputs*.
2. **RAG Histórico en Memoria:** Cruza `menus_historicos.json` con `transacciones_detalle.json` para inyectar en el prompt los **3 días reales más parecidos** y sus compras en Gualaquiza.
3. **Motor Determinista en `Decimal` ([SRS_Backend.md](SRS_Backend.md)):**
   - **SRS 3.1 (Ingresos):** Desayuno `$1.55`, Almuerzo `$3.05`, Merienda `$1.55`.
   - **SRS 3.2 (Cantidades Rígidas Bloqueadas):** Arroz, Azúcar, Huevos, Pollo (almuerzo vs. desayuno/merienda en múltiplos de 6 lb), Carnes/Chuleta, Mondongo, Hueso/Menudencia, Camarón, Albacora, Frutas por unidad, **12 Bidones de Agua**, **4 Cilindros de Gas** y **Pan condicional**.
   - **SRS 3.3 (Categorización Obligatoria):** Normalización automática a `VERDURAS Y HORTALIZAS`, `BARRACA Y BODEGA`, `TERCENA`, `PANADERIA`, `AGUAS Y BEBIDAS`, `GAS Y VARIOS`.
   - **SRS 3.4 (Cuadre Contable Exacto):** Ajuste Macro → Medio → Fino hasta lograr **`SALDO ACTUAL = $0.00`**.

---

## 1. Ejecución Local

```powershell
cd c:\Users\andre\Documents\Proyectos\rancho_Gualaquiza\1ETL\backend_rancho
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Copia .env.example a .env y pega tu GEMINI_API_KEY
Copy-Item .env.example .env

# Levantar servidor local
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- **Documentación interactiva (Swagger UI):** `http://localhost:8000/docs`
- **Healthcheck:** `http://localhost:8000/health`
- **Credenciales por defecto para Login móvil:**
  - Usuario: `economo` | Contraseña: `rancho2026`
  - Usuario: `admin` | Contraseña: `admin123`

### Ejecutar Pruebas Automatizadas
```powershell
pytest -v
```

---

## 2. Despliegue en Render (con HTTPS Gratis para Android Studio)

El repositorio ya incluye [`render.yaml`](render.yaml) y los datos ETL empaquetados en `app/data/`.

1. Haz commit y push de este repositorio a GitHub (`Monge-Ricardo/backend_rancho`):
   ```powershell
   git add .
   git commit -m "feat: backend FastAPI + Gemini 2.5 + solver contable Rancho Gualaquiza"
   git push origin main
   ```
2. Entra a [Render Dashboard](https://dashboard.render.com/) → **New +** → **Web Service** (o **Blueprint** para que lea `render.yaml` automáticamente) y selecciona tu repositorio `backend_rancho`.
3. Verifica los comandos (si usas Web Service manual):
   - **Runtime:** `Python 3`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
4. En **Environment Variables**, agrega:
   - `GEMINI_API_KEY` = `<tu_clave_de_google_ai_studio>`
   - `PYTHON_VERSION` = `3.12.8`
   - *(Opcional)* `JWT_SECRET_KEY` = `<cadena_aleatoria_segura>`
5. Una vez desplegado, Render te entregará tu URL HTTPS:
   `https://backend-rancho-gualaquiza.onrender.com`
6. Pásale a tu compañero de Android Studio la `BASE_URL`:
   ```kotlin
   const val BASE_URL = "https://TU-SERVICIO.onrender.com/api/v1/"
   ```
   *(Tip para la defensa: abre `https://TU-SERVICIO.onrender.com/health` 2 minutos antes de exponer para despertar la instancia gratuita de Render).*

---

## 3. Resumen de Endpoints

| Método | Endpoint | Auth | Uso en Android Studio |
| :--- | :--- | :---: | :--- |
| `GET` | `/health` | No | Healthcheck de Render y estado del servidor |
| `POST` | `/api/v1/auth/login` | No | Pantalla de Login (retorna `access_token` Bearer) |
| `GET` | `/api/v1/auth/me` | Sí | Perfil del usuario en sesión |
| `GET` | `/api/v1/catalogo/categorias` | Sí | **Grid** de 6 categorías con total de productos |
| `GET` | `/api/v1/catalogo?categoria=...&q=...` | Sí | **Lista** y buscador del catálogo maestro |
| `GET` | `/api/v1/menus` | Sí | **Lista** histórica de menús diarios |
| `GET` | `/api/v1/menus/{fecha}` | Sí | Detalle de menú + compras reales de ese día |
| `POST` | `/api/v1/rancho/generar-lista` | Sí | `Multipart`: Foto confronta + menú → Lista cuadrada a `$0.00` |
