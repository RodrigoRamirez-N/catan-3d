# Catán 3D — Edición Coleccionista (Web)

Copia web completa del juego de mesa **Catán (versión base, 3–4 jugadores)** con todas las reglas oficiales, bots IA estratégicos, salas multijugador en tiempo real por WebSockets y un tablero 3D interactivo de estilo **diorama artesanal + fantasía épica cinematográfica**.

## Características principales

- **100% reglas oficiales de Catán base:**
  - Isla de 19 hexágonos (tablero clásico oficial o aleatorio equilibrado sin `6` y `8` adyacentes), 54 vértices, 72 aristas y 9 puertos (`4 × 3:1` y `5 × 2:1`).
  - Despliegue inicial en orden ida y vuelta con cobro inicial en el 2.º poblado.
  - Banca de 19 cartas por recurso con regla oficial de escasez.
  - Regla del 7 con descarte simultáneo (`>7` cartas), movimiento obligatorio del Ladrón y robo a rival adyacente.
  - Mazo completo de 25 cartas de desarrollo (14 Caballeros, 5 PV ocultos, 2 Construcción de Carreteras, 2 Año de Abundancia, 2 Monopolio) con bloqueo el mismo turno y límite de 1 por turno (jugables antes o después de tirar dados).
  - Comercio marítimo (`4:1`, `3:1`, `2:1`) y comercio entre jugadores con contraoferta de 1 paso.
  - Cálculo exacto de **Ruta Comercial más Larga** (detectando cortes por poblados rivales y devoluciones a la banca) y **Gran Ejército de Caballería**.
  - Victoria a **10 Puntos de Victoria** estrictamente en turno propio.
- **Diorama 3D interactivo y animaciones:**
  - Los 6 terrenos esculpidos en 3D con vida propia (bosques con viento, colinas de arcilla con horno encendido, pastos con ovejas animadas, campos de trigo ondulante y molino giratorio, montañas nevadas con vetas brillantes y niebla alpina, desierto con ruinas).
  - Shader GLSL de océano con olas, reflejos dorados y espuma costera abrazando la isla + 9 muelles y barcos veleros con emblemas de puerto.
  - Dados 3D físicos, elevación y haces dorados en hexágonos productores con orbes luminosos volando hacia poblados/ciudades, animaciones de construcción/mejora a ciudad, vuelo sombrío del Ladrón y efectos de sonido procedurales (Web Audio).
- **Modos de juego:**
  - **Jugar Solo en 1 clic** contra bots IA (`Casual` o `Táctico`).
  - **Salas con amigos (múltiples dispositivos):** código corto (`ISLA-XXXX`), enlace compartible, manos privadas, reconexión automática, pausa de sala, relevo temporal por bot y transferencia automática de anfitrión.

## Cómo ejecutar

Desde `d:\dev_work\catan-3d`:

```powershell
.\.venv\Scripts\python.exe run.py
```

El servidor abrirá:
- **Local:** `http://localhost:8000`
- **Red Wi-Fi (para amigos en celulares u otras PCs):** `http://<TU_IP_LOCAL>:8000`

## Ejecutar pruebas

```powershell
.\.venv\Scripts\pytest.exe tests/ -v
```
