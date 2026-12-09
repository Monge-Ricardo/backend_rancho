

## 3. Reglas de Negocio del Backend (Motor Determinista)

### 3.1. Cálculo de Ingresos (Confronta)
* **Tarifas Fijas Diarias (No modificables por el algoritmo):**
  * **Desayuno:** $\$1.55$ por persona.
  * **Almuerzo:** $\$3.05$ (o $\$3.10$ según configuración vigente de la comisión) por persona.
  * **Merienda:** $\$1.55$ por persona.
* **Fórmula de Ingreso Total:**
  $$\text{Ingresos} = (N_{\text{desayuno}} \times T_{\text{desayuno}}) + (N_{\text{almuerzo}} \times T_{\text{almuerzo}}) + (N_{\text{merienda}} \times T_{\text{merienda}})$$

### 3.2. Reglas Rígidas de Rendimiento (Cantidades Inalterables)
El motor determinista debe bloquear las cantidades calculadas para los siguientes insumos críticos; el solver **no puede** modificar estas cantidades para cuadrar el balance:

| Categoría | Insumo / Especie | Regla de Cálculo | Regla de Redondeo (`paso_compra`) |
| :--- | :--- | :--- | :--- |
| **BARRACA** | **Arroz** | $\frac{\sum N_{\text{comidas con arroz}}}{4}$ *(1 lb rinde 4 personas. Si una comida no lleva arroz, ej. parrillada, se excluye de la suma).* | Entero superior (`ceil`) |
| **BARRACA** | **Azúcar** | $\frac{N_{\text{desayuno}} + N_{\text{almuerzo}} + N_{\text{merienda}}}{10}$ *(1 lb rinde 10 raciones).* | Entero superior (`ceil`) |
| **BARRACA** | **Huevos** | $1\text{ unidad} \times N_{\text{comensales}}$ por cada comida que incluya huevo duro/frito. | Exacto por unidad |
| **TERCENA** | **Pollo (Almuerzo)** | $\frac{N_{\text{almuerzo}}}{10}\text{ pollos} \times 6\text{ lb}$ *(10 presas por pollo; peso base 6 a 6.5 lb).* | Múltiplo de $6\text{ lb}$ |
| **TERCENA** | **Pollo (Desayuno/Merienda)** | $\frac{N_{\text{comida}}}{11}\text{ pollos} \times 6\text{ lb}$ *(11 presas por pollo; peso base 6 lb).* | Múltiplo de $6\text{ lb}$ |
| **TERCENA** | **Carne pura de Res / Chancho / Chuleta** | $\frac{N_{\text{comida}}}{4}$ *(1 lb rinde 4 personas en cualquier tiempo de comida).* | Entero superior (`ceil`) |
| **TERCENA** | **Mondongo (Guatita)** | $\frac{N_{\text{comida}}}{4}$ *(Tratado bajo el estándar cárnico de 1 lb cada 4 personas).* | Entero superior (`ceil`) |
| **TERCENA** | **Hueso de Res / Menudencia** | $\frac{N_{\text{comida}}}{6}$ *(1 lb rinde 6 personas para sopas o menestrones).* | Entero superior (`ceil`) |
| **TERCENA** | **Camarón** | $\frac{N_{\text{comida}} \times 7\text{ camarones}}{30\text{ camarones/lb}}$ | Entero superior (`ceil`) |
| **TERCENA** | **Pescado (Albacora)** | $\frac{N_{\text{comida}}}{4.86}$ *(Referencia: $30\text{ lb}$ para $146$ personas en encebollado).* | Entero superior (`ceil`) |
| **VERDURAS** | **Frutas por unidad** | $1\text{ unidad} \times N_{\text{comida}}$ *(Aplica a mandarina, durazno, manzana, granadilla).* | Exacto por unidad |
| **AGUAS** | **Botellón de Agua** | **Cantidad fija:** $12\text{ unidades}$ diarias. | Fijo ($12$) |
| **GAS** | **Cilindro de Gas** | **Cantidad fija:** $3\text{ o }4\text{ cilindros}$ diarios según hoja base. | Fijo ($3\text{ o }4$) |
| **PANADERÍA** | **Pan** | Solo se registra si el menú incluye pan explícitamente; caso contrario total = $\$0.00$. | Exacto / $\$0.00$ |

### 3.3. Reglas de Categorización Obligatoria
* **VERDURAS:** Hortalizas, vegetales, tubérculos (papa, yuca), hierbas aromáticas y frutas.
* **BARRACA:** Víveres secos, granos (lenteja, fréjol, canguil), lácteos (leche, queso, mantequilla), huevos, aceites, salsas y condimentos.
* **TERCENA:** Toda proteína animal (res, chancho, pollo, menudencia, mondongo/guata, embutidos, pescados y mariscos).

### 3.4. Algoritmo de Cuadre Contable (`SALDO ACTUAL = $0.00`)
Para absorber la diferencia $\Delta = \text{Ingresos} - \text{Egresos}_{\text{iniciales}}$, el motor determinista ejecutará en orden los siguientes pasos:
1. **Ajuste Macro (Diferencias $> \$1.00$):** Variar las cantidades de verduras y abarrotes secundarios (papas, cebolla, tomate, sandía, naranjilla, aceite, granos) respetando pasos de compra lógicos (`paso_compra`, ej. medios sacos, racimas enteras o medias, libras enteras).
2. **Ajuste Medio (Diferencias entre $\$0.10$ y $\$1.00$):** Ajustar los precios unitarios (`V/UNITARIO`) de productos de alto volumen (arroz, carnes, frutas) dentro de su banda histórica `[precio_min, precio_max]` a 2 decimales.
3. **Ajuste Fino de Centavos (Diferencias de $\$0.01$ a $\$0.09$):** Seleccionar un ítem de cantidad baja (idealmente de $1$ o $2$ unidades, como `COMINO`, `RACIMA DE VERDE` o `CILINDRO DE GAS`) y ajustar su `V/UNITARIO` en $\pm\$0.01$ hasta lograr que $\Delta = 0.00$ exacto.
```