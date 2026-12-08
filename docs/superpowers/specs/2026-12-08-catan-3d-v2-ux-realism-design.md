# Catán 3D v2 — Mejoras de UX, Construcción Directa, Estadísticas y Terrenos 3D Realistas

**Fecha:** 2026-12-08  
**Proyecto:** `d:\dev_work\catan-3d`  
**Tamaño del trabajo:** Actualización mayor multi-subsistema (corrección de modales y flujos de regreso, construcción directa multi-estructura sobre tablero 3D, inventario de piezas, panel de estadísticas de dados respaldado en servidor y reconstrucción fotorrealista PBR/heightfield de los 6 terrenos en Three.js puro).

---

## 1. Intención y Porqué

Tras probar la primera versión jugable de Catán 3D, surgieron seis oportunidades de alto impacto para llevar la fluidez de juego y el realismo visual al siguiente nivel:
1. Eliminar fricciones y bugs en modales (`Cerrar` roto, pre-selección peligrosa en banca) y en todos los flujos de regreso al Lobby.
2. Hacer que construir sea tan natural como jugar en mesa: en vez de presionar un botón de modo (`Camino`/`Poblado`/`Ciudad`) antes de elegir dónde, el tablero ilumina directamente todo lo que puedes construir con tus recursos actuales.
3. Dar información táctica esencial siempre visible: cuántas carreteras, poblados y ciudades has colocado y cuántas te quedan, más un panel desplegable con estadísticas reales de los dados (`2–12`).
4. Dar un salto gráfico drástico en los 6 terrenos hexagonales hacia un aspecto **mucho más realista y detallado** aprovechando el pipeline PBR completo de Three.js puro (relieve esculpido, mapas PBR procedurales, IBL y props de alto detalle).

---

## 2. Objetivos, No-Objetivos y Anti-Objetivos

### Objetivos
1. **Modales infalibles y comercio seguro con la banca:** todos los botones de cierre/cancelación (`✕`, `Cerrar`, `Cancelar`, `Entendido`) y la tecla `Esc` (en modales cerrables) funcionan siempre; al abrir Comercio → Banca no hay ningún recurso pre-seleccionado ni en *Entregas* ni en *Recibes*.
2. **Los 3 flujos de regreso limpios y seguros:**
   - En **sala de espera (`🚪 Salir`)**, el servidor libera realmente el asiento ocupado y transfiere el anfitrión si correspondía.
   - En **partida activa (`🚪 Salir` / Volver al Lobby)**, aparece un modal de confirmación antes de abandonar y al confirmar se detiene y limpia la cola de animaciones 3D (`AnimationQueue`), las piezas y el historial.
   - El botón **Atrás del navegador (`popstate`)** cierra primero un modal abierto, sale limpiamente si estás en sala de espera o partida terminada, o pide confirmación sin romper la partida si estás jugando.
3. **Construcción directa en 1 clic sobre el tablero 3D:** sin botones previos de `Camino`/`Poblado`/`Ciudad`; durante tu fase `MAIN` se iluminan a la vez todas las estructuras legalmente construibles con tus recursos y reserva actuales, con diferenciación visual clara por tipo, fantasma 3D y *tooltip* flotante con costo junto al cursor.
4. **Visibilidad permanente del inventario de piezas:** mostrar construidas y disponibles de Carreteras (`15`), Poblados (`5`) y Ciudades (`4`).
5. **Estadísticas de dados en tiempo real:** panel desplegable `📊 Dados` (junto a `📜 Historial`) con histograma `2–12`, conteos, porcentajes y marca de distribución teórica, respaldado por el estado del servidor para sobrevivir reconexiones.
6. **Terrenos 3D significativamente más realistas (Enfoque A — Three.js puro):** mallas hexagonales subdivididas con relieve real (*heightfield*), texturas PBR procedurales (`albedo + bump/normal + roughness`), iluminación ambiental física IBL (`PMREMGenerator`) y props compuestos de gran detalle para los 6 terrenos, manteniendo 100% de legibilidad de fichas numéricas y buen rendimiento en `Épico` y `Equilibrado`.

7. **Copiado confiable en HTTP/LAN e invitación directa por enlace (`?room=ISLA-XXXX`):** los botones `📋 Copiar Código` y `🔗 Copiar Enlace` funcionan incluso en HTTP sobre Wi-Fi local (donde `navigator.clipboard` no existe por contexto no seguro), el enlace usa automáticamente la IP LAN real del servidor cuando el anfitrión está en `localhost` e incluye siempre `/?room=ISLA-XXXX`, y al abrir ese enlace el invitado ve una tarjeta dedicada de invitación a esa sala con los jugadores conectados y unión en 1 clic.

### No-Objetivos
- Descargar modelos `.glb` o texturas fotográficas externas pesadas (todo sigue siendo 100% Three.js puro y autocontenido sin CDN).
- Cambiar las reglas oficiales de Catán base ya implementadas y verificadas.

### Anti-Objetivos
- **Construcciones accidentales (*mis-clicks*)** al rotar la cámara o por solapamiento entre un vértice (poblado/ciudad) y una arista adyacente (camino).
- **Relieve o árboles que tapen las fichas numéricas** o los vértices/caminos de los jugadores.
- **Pérdida de fluidez** al generar texturas PBR en cada recarga (las texturas se sintetizan una sola vez en caché compartida).

---

## 3. Enfoques Considerados y Elección

1. **Enfoque A — Relieve 3D subdividido (*Heightfield*) + Texturas PBR Procedurales en Canvas (`albedo`/`bump`/`roughness`) + IBL (`PMREMGenerator`) + Props de alto detalle en Three.js puro *(Elegido por el usuario)***
   - Usa el pipeline PBR nativo de `MeshStandardMaterial`, sombras suaves, IBL y mapas procedurales 512×512 en caché (256×256 en modo `Equilibrado`).
   - *Ventajas:* salto visual enorme hacia realismo, cero peso binario en repo/Wi-Fi, compatibilidad total con niebla, sombras y *bloom*.
2. **Enfoque B — Shaders GLSL Triplanares (`onBeforeCompile`)** — descartado por mayor fragilidad con sombras/IBL de Three.js y alto costo en GPU móvil/software.
3. **Enfoque C — Texturas/modelos externos descargados (`.jpg`/`.glb`)** — descartado por peso en repositorio, licencias e inconsistencia estética.

---

## 4. Especificación Detallada por Subsistema

### 4.1 Corrección de Modales y Comercio con Banca (`static/js/ui/ModalsUI.js`)
- **Todos los botones de cierre activos:** en `_open()`, sustituir `this.root.querySelector('[data-close-modal]')` por `this.root.querySelectorAll('[data-close-modal]').forEach(...)` para que tanto la `✕` esquinada como `Cerrar`, `Cancelar` y `Entendido` cierren el modal.
- **Tecla `Escape`:** mientras exista un modal con `dismissible === true`, pulsar `Escape` lo cierra limpiamente; el listener se remueve en `close()`. Los modales obligatorios (`discard` y `steal`) ignoran `Escape`.
- **Comercio con la banca sin pre-selección:**
  - Al abrir `openTrade()`, inicializar `bankGive = null` y `bankRecv = null`.
  - Si el jugador selecciona en *Entregas* el mismo recurso que estaba en *Recibes*, limpiar `bankRecv = null` (nunca autoseleccionar otro recurso).
  - El botón de confirmación permanece deshabilitado hasta que ambos recursos estén seleccionados explícitamente y la operación sea válida, mostrando texto explícito: `"⚓ Selecciona qué entregas y qué recibes"` mientras falte alguno, o `"⚓ Cambiar 4 Madera → 1 Mineral"` cuando ambos estén elegidos.

### 4.2 Flujos de Regreso y Salida — Los 3 Casos (`server/rooms.py`, `static/js/main.js`, `static/js/scene/Animations.js`, `static/js/ui/ModalsUI.js`)
1. **Sala de espera (`🚪 Salir`):**
   - Nuevo comando WebSocket `{"type": "leave_room"}` en `server/rooms.py`.
   - Si `room.game is None`: vacía el asiento del jugador (`Seat(seat_index=idx)`), cancela su temporizador de desconexión, cierra su socket y si era `room.host_id` transfiere `host_id` al primer humano restante (o elimina la sala de `self.rooms` si ya no quedan humanos). Difunde el estado actualizado al resto de la sala.
   - Si `room.game is not None`: `leave_room` devuelve `ActionError("GAME_IN_PROGRESS", ...)` para proteger partidas multijugador activas (en partida activa el cliente simplemente cierra su socket y vuelve al Lobby sin destruir los asientos del resto de amigos; si es una sala `mode == "solo"` y queda sin sockets humanos conectados, `_run_bot_loop` se detiene para no consumir CPU huérfana).
2. **Partida activa (`🚪 Salir` / Volver al Lobby):**
   - En la barra superior, el botón `#btn-exit-game` pasa a mostrar `🚪 Salir` y abre el modal de confirmación `ModalsUI.openConfirmLeave()` (`"Seguir jugando"` vs `"Salir al Lobby"`, aclarando que abandonar al Lobby es definitivo para tu sesión —mientras que recargar la página sigue reconectando automáticamente—) cuando `game.phase !== "GAME_OVER"`.
   - `_leaveRoom()` ejecuta además `this.animQueue.clear()` (nueva función en `Animations.js` que vacía la cola pendiente, cancela `Dice3D`, limpia todos los efectos 3D activos de `fxGroup` y elimina etiquetas flotantes `#floating-labels`), borra `localStorage` (salida definitiva de un solo sentido para el cliente), limpia piezas 3D, historial y estadísticas, y recarga el tablero preview. En multijugador, el asiento sigue en el servidor únicamente para no romper la partida del resto y permitir al anfitrión activar `temp_bot_takeover`.
3. **Botón Atrás del navegador (`history.pushState` / `popstate`):**
   - Al entrar a una sala (espera o partida), el cliente registra un estado en el historial (`history.pushState({ catanView: 'room', code }, '')`).
   - Al recibir `popstate`:
     - Si hay un modal cerrable abierto → cierra el modal y repone el estado del historial (no saca de la sala).
     - Si estás en sala de espera → envía `leave_room` y regresa al Lobby.
     - Si estás en partida activa (`phase !== 'GAME_OVER'`) → repone el estado del historial y abre el modal `openConfirmLeave()` para evitar salidas accidentales.
     - Si la partida ya terminó (`GAME_OVER`) → regresa limpio al Lobby.

### 4.3 Construcción Directa en el Tablero (`static/js/scene/PiecesBuilder.js`, `CatanScene.js`, `HudUI.js`, `main.js`)
- **Eliminación de pre-selección:** se eliminan de la barra inferior los botones `#btn-build-road`, `#btn-build-settlement`, `#btn-build-city` y `#btn-cancel-mode`. La barra de acciones queda limpia: `🎲 Tirar Dados` (solo en `PRE_ROLL`), `🃏 Desarrollo (N)`, `🤝 Comerciar`, `✅ Fin de Turno` y un botón discreto `👁️ Guías` (activado por defecto) que permite ocultar temporalmente los marcadores si el jugador solo quiere contemplar la isla.
- **Iluminación simultánea diferenciada en fase `MAIN`:**
  - `PiecesBuilder.showMultiTargets(groups, colorHex)` acepta `{ road: [...], settlement: [...], city: [...], robber: [...] }` simultáneamente:
    - **Caminos (`road`):** franja luminosa ámbar-dorada (`#ffd56b`) discreta sobre cada arista legal.
    - **Poblados (`settlement`):** aro luminoso verde-esmeralda/dorado (`#5cf29c`) con cristal flotante sobre cada vértice libre legal.
    - **Mejora a Ciudad (`city`):** doble aro azul-celeste/dorado (`#66ccff`) elevado rodeando tu poblado mejorable con flecha/corona ascendente.
    - **Ladrón (`robber`):** contorno hexagonal violeta (`#c952ff`) en fase `MOVE_ROBBER`.
- **Prevención de *mis-clicks* (Escritorio 1 clic · Móvil táctil 2 toques) *(decisión por defecto)*:**
  - En `CatanScene._pickTarget()`, los impactos sobre vértices (`settlement` / `city`) tienen **prioridad estricta** sobre aristas (`road`) cuando ambos están cerca del rayo, evitando construir un camino por error al apuntar a un vértice.
  - Se conserva el filtro de arrastre (`> 8px` = rotar cámara, nunca construye).
  - **En escritorio (`mouse`/`pen`):** al pasar el cursor sobre cualquier objetivo iluminado aparece la **silueta fantasma 3D** exacta de la pieza + un **tooltip flotante junto al cursor** (`#board-hover-tip`) con el nombre y costo exacto (ej. `🏠 Construir Poblado · 1🌲 1🧱 1🐑 1🌾`, `🛣️ Construir Camino · 1🌲 1🧱`, `🏰 Mejorar a Ciudad · 2🌾 3⛏`, o `Gratis` en despliegue/Carreteras Gratis); **1 clic construye de inmediato**.
  - **En táctil (`touch`, sin hover):** el **1.er toque** preselecciona el objetivo mostrando su silueta fantasma 3D y una píldora flotante en la parte inferior con el costo (`"Toca de nuevo para confirmar · 🏠 Poblado"`), y el **2.º toque** sobre el mismo objetivo construye (tocar el mar/vacío cancela la preselección), evitando toques accidentales en celular.

### 4.4 Visibilidad de Inventario de Piezas (`static/js/ui/HudUI.js`, `styles.css`)
- En el muelle inferior (dentro o inmediatamente junto a la mano privada del jugador), añadir una franja compacta **Reserva de Piezas** con los límites oficiales `15 / 5 / 4`:
  - `🛣️ Caminos`: muestra `colocados/15` + subtítulo `X disp.` (ej. `2/15 · 13 disp.`).
  - `🏠 Poblados`: `colocados/5` + `X disp.`
  - `🏰 Ciudades`: `colocados/4` + `X disp.`
  - Si alguna pieza llega a `0 disp.`, su tarjeta cambia a estilo atenuado/rojo indicando límite alcanzado.
- En el marcador superior de todos los jugadores, el tooltip de cada ficha incluye también sus piezas colocadas (`Poblados`, `Ciudades`, `Caminos`).

### 4.5 Panel de Estadísticas de Dados (`server/engine/game.py`, `models.py`, `HudUI.js`, `styles.css`)
- **Backend (`game.py` & `models.py`):**
  - `CatanGame` mantiene `self.dice_counts: dict[int, int] = {n: 0 for n in range(2, 13)}` y `self.total_rolls: int = 0`, actualizados en `roll_dice()`.
  - `serialize_player_view()` incluye `"dice_stats": {"counts": {str(n): c ...}, "total_rolls": self.total_rolls}`. Se reinicia automáticamente al hacer `rematch` y persiste fielmente tras reconexiones.
- **Frontend (`HudUI.js` & `styles.css`):**
  - Reorganizar la columna lateral izquierda en un contenedor vertical `.hud-left-rail` que aloja ambos paneles desplegables sin que jamás se encimen:
    1. `📜 Historial ▸/▾`
    2. `📊 Dados (N) ▸/▾`
  - El panel **Estadísticas de Dados** muestra:
    - Histograma limpio de las 11 sumas (`2` a `12`), barras proporcionales a la frecuencia actual, colores distintivos (`6` y `8` en carmesí, `7` en violeta, resto en dorado), indicador del último número lanzado, conteo exacto y porcentaje (`%`), más una marca sutil de la probabilidad teórica 2d6 (`2.8% .. 16.7%`).
    - Resumen inferior: total de tiradas y número más frecuente.

### 4.6 Salto Gráfico Realista de los 6 Terrenos 3D (`static/js/scene/TerrainMaterials.js`, `HexBuilder.js`, `CatanScene.js`)
- **Iluminación IBL física (`CatanScene.js`):**
  - Generar al inicializar un mapa de entorno HDRI procedural de hora dorada usando `THREE.PMREMGenerator` sobre una mini-escena de cielo cálido/crepúsculo y asignarlo a `this.scene.environment` (`environmentIntensity = 0.72`). Mejorar exposición y balance de luces para máximo volumen realista en sombras y materiales PBR.
- **Síntesis de Texturas PBR Procedurales (`static/js/scene/TerrainMaterials.js`):**
  - Caché singleton de materiales PBR por calidad (`512×512` en `epic`, `256×256` en `balanced`), generando `map` (albedo con variación orgánica multi-escala), `bumpMap` (micro-relieve de alta frecuencia) y `roughnessMap` para:
    - Los 6 suelos (`forest`, `hills`, `pasture`, `fields`, `mountains`, `desert`),
    - Acantilado costero estratificado (basalto/arenisca) para la falda del hexágono,
    - Corteza de árbol, madera tallada, mampostería de piedra y tejas para los props.
- **Geometría Esculpida con Relieve Real (*Heightfield Hex Mesh* en `HexBuilder.js`):**
  - Reemplazar las tapas planas `ExtrudeGeometry` por una malla hexagonal radial subdividida (`rings = 7` en `epic`, `4` en `balanced`) cuyos bordes exteriores encajan con precisión en la rejilla hexagonal (costura biselada artesanal limpia), mientras el interior adopta relieve orgánico específico por terreno + **colores por vértice** mezclando altitud y pendiente (ej. roca gris en pendientes fuertes, nieve en cimas, arena cálida en crestas, humus oscuro en valles), conservando una pequeña planicie/cuenca central (`r <= 0.62`) para que la **ficha numérica elevada** siga 100% despejada y legible.
- **Props Realistas de Alto Detalle por Terreno:**
  - **Bosque (Madera):** 16–20 árboles mixtos realistas (pinos alpinos multicapa asimétricos + robles frondosos con tronco nudoso, ramas y racimos de copa en 4 tonos naturales) balanceándose con el viento, peñascos con musgo, troncos apilados y un arroyo brillante serpentino.
  - **Colinas (Ladrillo):** acantilados escalonados de arcilla estratificada con textura PBR, fosa de cantera con andamio de madera, pilas ordenadas de ladrillos cocidos y un horno de mampostería con arco, brasa cálida emisiva y volutas de humo translúcido ascendiendo suavemente.
  - **Pastos (Lana):** pradera ondulada texturizada, muros bajos de piedra seca + cerca de madera, pequeño granero/refugio pastoral con techo de madera, flores silvestres/arbustos y ovejas detalladas (vellón multicapa, cabeza, orejas y patas oscuras) pastando con movimiento suave.
  - **Campos (Trigo):** parcelas aradas con surcos oscuros texturizados, ~160 espigas de trigo instanciadas ondeando en olas orgánicas de viento, pacas de heno y un molino de viento realista (torre cónica de piedra con puerta, balcón de madera y aspas con entramado de tela girando suavemente).
  - **Montañas (Mineral):** macizo rocoso escarpado emergiendo directamente del relieve del terreno (picos irregulares facetados con pedregal en la base, nieve acumulada en laderas altas, vetas cristalinas metálicas brillando con IBL + *bloom*, y volutas suaves de niebla alpina con degradado alfa sin bordes duros).
  - **Desierto:** dunas sinuosas esculpidas directamente en la malla con textura de ondas eólicas, afloramiento rocoso + ruinas antiguas (columnas estriadas fracturadas y dintel caído), un pequeño **oasis turquesa** con palmeras curvadas y frondas ondeando, y polvo dorado en suspensión.

### 4.7 Copiado en HTTP/LAN e Invitación Directa por Enlace (`server/main.py`, `static/js/ui/LobbyUI.js`, `static/js/main.js`)
- **Diagnóstico resuelto:** `navigator.clipboard` es `undefined` en contextos HTTP sobre IP LAN (`http://192.168.x.x:8000`), por lo que `Copiar Código` y `Copiar Enlace` fallaban silenciosamente dejando en el portapapeles lo que el usuario había copiado antes (p. ej. solo la IP).
- **Helper `copyToClipboard(text) -> Promise<boolean>`:** usa `navigator.clipboard.writeText(text)` si `window.isSecureContext && navigator.clipboard?.writeText`, y de lo contrario usa un `<textarea>` temporal con `select()` + `document.execCommand('copy')` (compatible con HTTP LAN en escritorio y móvil). Solo muestra toast de éxito si devolvió `true`; si el navegador bloquea ambos, muestra aviso con el texto seleccionado.
- **URL de invitación siempre lista para amigos (`GET /api/server-info` o campo `lan_host`):** el servidor expone `lan_ip` (usando el mismo helper de `run.py`). Cuando el anfitrión está en `localhost` o `127.0.0.1`, `Copiar Enlace` construye `http://<lan_ip>:<port>/?room=ISLA-XXXX` (si entra por IP LAN o dominio/túnel HTTPS, usa `window.location.origin + '/?room=' + code`). También muestra una vista previa visible del enlace debajo del código en sala de espera.
- **Vista dedicada de invitación al abrir `/?room=ISLA-XXXX`:** si un amigo abre el enlace de invitación, el cliente consulta `GET /api/rooms/{code}` y muestra una tarjeta enfocada **"Invitación a la sala `ISLA-XXXX`"** listando los asientos actuales, mapa configurado, campo de nombre y botón principal **"⚔️ Unirme a la Sala"** (más botón secundario *"Ir al menú principal"*). Si la sala ya inició o expiró, informa claramente y ofrece volver al menú principal.

---

## 5. Estrategia de Pruebas y Verificación

- **Pruebas backend (`pytest`):**
  - `leave_room` en sala de espera libera asiento, transfiere anfitrión si era host, borra sala vacía y rechaza `leave_room` si la partida ya inició; parada automática del bot runner si una sala solo queda sin sockets humanos.
  - `dice_stats` cuenta exactamente cada tirada `2–12`, persiste al reconectar y se reinicia a 0 en `rematch`.
- **Pruebas en navegador real (`tests/test_e2e_browser.py` + inspección visual de capturas):**
  - Botones `Cerrar`, `Cancelar`, `Entendido` y tecla `Escape` cierran modales correctamente; `Escape` NO cierra modales obligatorios (`discard`/`steal`).
  - Comercio con banca arranca con ambos botones sin seleccionar y deshabilitado hasta elegir ambos recursos.
  - En `MAIN`, ausencia de botones `#btn-build-road`/`settlement`/`city`, iluminación simultánea de estructuras asequibles, prioridad de vértice sobre arista, tooltip de costo y construcción en 1 clic directo.
  - Inventario visible de piezas (`15 / 5 / 4`) actualizándose al construir.
  - Panel desplegable `📊 Dados` mostrando conteos tras tirar dados.
  - Flujos de salida/regreso (`🚪 Salir` en espera liberando asiento, confirmación en partida, y `popstate` Atrás).
  - Capturas en alta resolución de la isla y acercamiento (*close-up*) a los 6 nuevos terrenos PBR realistas inspeccionadas visualmente con cero errores de consola.

---

## 6. Decisiones por Defecto y Qué Queda al Implementador

- **Propuestas por defecto:**
  - En el inventario de piezas mostramos ambos datos en formato compacto (`colocados/máx` + `disp.`, ej. `🏠 2/5 · 3 disp.`) para lectura inmediata.
  - El botón `👁️ Guías` en la barra inferior arranca siempre activado (guías visibles automáticamente en tu fase `MAIN`) y permite ocultarlas momentáneamente si solo quieres admirar el mapa 3D.
  - En partidas activas multijugador, confirmar `"Salir al Lobby"` es una salida definitiva para tu navegador (borra `localStorage` y cierra el socket), conservando el asiento en el servidor únicamente para no romper la mesa y permitir relevo temporal por bot; mientras tanto, recargar la página o perder Wi-Fi brevemente sigue reconectando automáticamente.
- **A criterio del implementador:** semillas exactas de ruido procedural, calibración fina de `bumpScale`/`roughness`/`environmentIntensity`, curvas de altura de los heightfields y disposición precisa de props dentro de cada hexágono manteniendo siempre libre la cuenca central de la ficha numérica.
