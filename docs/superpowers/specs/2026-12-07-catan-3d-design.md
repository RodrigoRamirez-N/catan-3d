# Catán 3D — Documento de Diseño

**Fecha:** 2026-12-07  
**Ubicación del proyecto:** `d:\dev_work\catan-3d`  
**Tamaño del trabajo:** Proyecto completo (motor oficial de reglas + IA, servidor multijugador en tiempo real, motor visual 3D cinematográfico y HUD interactivo).

---

## 1. Intención y Porqué

Construir una versión web jugable de **Catán (juego base oficial)** para disfrutar tanto **en solitario contra bots inteligentes** como **con amigos cada uno desde su propio dispositivo** (PC o celular).  
La prioridad número uno del proyecto es el **impacto visual y la calidad de las animaciones**: cada hexágono de terreno debe sentirse como una pieza 3D viva con volumen, luz y atmósfera, y cada acción importante (tirar dados, cobrar recursos, construir, mover el ladrón, ganar premios) debe recompensar al jugador con animaciones memorables sin perder legibilidad táctica.

---

## 2. Objetivos, No-Objetivos y Anti-Objetivos

### Objetivos
1. **Fidelidad completa a las reglas oficiales de Catán (versión base, 3–4 jugadores):** isla de 19 hexágonos, 9 puertos, despliegue inicial ida y vuelta, producción por 2d6, regla del 7 (descarte >7, movimiento obligatorio del ladrón, robo), 5 recursos con límite de banca de 19 por tipo, mazo completo de 25 cartas de desarrollo con todas sus restricciones, comercio marítimo/banca y entre jugadores, Ruta Comercial más Larga (con detección exacta de cortes por poblados rivales), Gran Ejército de Caballería y victoria exacta a 10 puntos en tu propio turno.
2. **Visualización 3D sobresaliente (Diorama artesanal de lujo + Fantasía épica cinematográfica):** hexágonos 3D esculpidos y animados, mar con shader de oleaje y espuma costera, barcos en puertos, iluminación de hora dorada con sombras y *bloom* selectivo, y animaciones fluidas de dados 3D, haces/orbes de recursos, construcciones y ladrón.
3. **Multijugador multi-dispositivo fluido + Solitario en 1 clic:** salas con código corto donde cada jugador ve solo su mano privada, reconexión automática tras recargar o perder señal, y bots IA capaces de rellenar cualquier asiento libre o jugar partidas completas en solitario.
4. **Arranque sin fricción en el entorno actual:** corre nativamente sobre Python 3.12 (sin requerir Node.js) y sirve todo desde un único puerto HTTP/WebSocket utilizable en `localhost`, red Wi-Fi local o despliegue en la nube.

### No-Objetivos (fuera de alcance en esta versión)
- Expansiones de Catán (5–6 jugadores, Navegantes, Ciudades y Caballeros, Mercaderes y Bárbaros).
- Cuentas de usuario persistentes, ranking global, base de datos externa o sistema de amigos/chat de voz.
- Descarga de modelos `.glb` pesados de terceros o texturas fotográficas externas con licencia incierta (todo el 3D y las texturas/shaders se construyen de forma procedural/modular para carga instantánea y coherencia estética total).

### Anti-Objetivos (qué haría fallar el proyecto aunque "funcione")
- **Tablero visualmente saturado o ilegible:** montañas, árboles o efectos de luz que tapen las fichas numéricas, los puertos o los vértices donde construir.
- **Animaciones lentas o bloqueantes que hagan tediosa la partida:** si cobrar recursos o ver el turno de un bot se siente lento o trabado, se rompe el ritmo de Catán.
- **Reglas aproximadas o con huecos:** permitir construir sin distancia mínima, olvidar la restricción de no jugar cartas de desarrollo el mismo turno de compra, permitir 6 y 8 adyacentes en tableros aleatorios, o calcular mal la Ruta Comercial más Larga cuando un rival corta un camino.
- **Desincronización entre dispositivos o filtración de cartas privadas:** nunca debe enviarse la mano real o las cartas de desarrollo ocultas de un jugador a otro cliente.

---

## 3. Restricciones del Entorno

- **Ubicación confirmada por el usuario:** `d:\dev_work\catan-3d` (carpeta nueva e independiente en `d:\dev_work`).
- **Herramientas instaladas en el equipo:** Python 3.12.10, `pip`, `git`. **No hay Node.js/npm instalado.**
- **Dependencias frontend sin internet en LAN:** las librerías JS del cliente (Three.js y sus addons oficiales `OrbitControls`, `EffectComposer`, `RenderPass`, `UnrealBloomPass`, `OutputPass`) se guardarán **localmente** dentro de `static/vendor/` para que las partidas en Wi-Fi local carguen al instante y nunca fallen por un CDN externo.
- **Compatibilidad de dispositivos:** navegadores modernos de escritorio y móviles (WebGL2), con soporte táctil para cámara y selección de vértices/aristas, más un ajuste de calidad gráfica (`Épico` / `Equilibrado`) para mantener fluidez en celulares.

---

## 4. Enfoques Considerados y Elección

Se evaluaron tres arquitecturas antes de diseñar en detalle:

1. **Enfoque 1 — Python (FastAPI + WebSockets) + Three.js puro en ES Modules nativos *(Elegido por el usuario)***
   - Un solo servidor Python aloja el motor oficial de reglas, la IA de bots, el gestor de salas WebSocket y sirve los archivos estáticos del cliente. El frontend usa Three.js puro + shaders GLSL + postprocesado + HUD modular en HTML/CSS/JS + Web Audio API.
   - *Ventajas:* cero dependencia de Node.js/bundlers; máximo control y rendimiento 3D a 60 fps; motor de reglas autoritativo y 100% testeable con `pytest`; arranque con un solo comando (`python run.py`) listo para Wi-Fi local o nube.
   - *Trade-off:* los paneles del HUD se construyen en JS modular sin React/TypeScript, lo que exige mantener módulos claros y bien separados.
2. **Enfoque 2 — Python (FastAPI + WebSockets) + React Three Fiber (Vite + TypeScript)**
   - Mismo backend autoritativo en Python, con cliente en React + TypeScript + R3F.
   - *Trade-off:* mejor ergonomía de componentes UI y tipado estático, pero exige instalar Node.js, mantener dos toolchains/compilación y añade una capa de abstracción sobre las animaciones finas de Three.js.
3. **Enfoque 3 — Todo en TypeScript (Node.js + Socket.IO + Three.js/Vite)**
   - Backend y frontend en un solo lenguaje con tipos compartidos.
   - *Trade-off:* exige instalar Node.js y configurar build desde cero, desaprovechando Python 3.12 ya instalado.

---

## 5. Decisiones Acordadas vs. Decisiones por Defecto

### Decidido explícitamente por el usuario
- Proyecto nuevo en `d:\dev_work\catan-3d`.
- Catán versión base con todas las reglas y jugabilidad originales.
- Modos de juego: **solitario (con bots)** y **multijugador con amigos en distintos dispositivos (salas con código)**.
- Prioridad máxima: **aspecto visual 3D y animaciones impresionantes**.
- Dirección artística: **mezcla de diorama artesanal de mesa de lujo + fantasía épica cinematográfica**.
- Arquitectura técnica: **Enfoque 1** (FastAPI + WebSockets + Three.js puro).

### Propuestas del diseñador (marcadas para revisión del usuario)
- **Asientos híbridos en sala:** cualquier sala de 3 o 4 jugadores permite mezclar humanos y bots IA libremente; el modo "Jugar Solo" crea en 1 clic una sala privada con 1 humano y 2 o 3 bots.
- **Tablero clásico y aleatorio:** el anfitrión puede elegir entre el mapa oficial principiante de Catán o un tablero aleatorio equilibrado (respetando la prohibición de 6 y 8 adyacentes) y puertos clásicos o aleatorios.
- **Idioma de la interfaz:** español por defecto (términos oficiales de Catán en español: Madera, Ladrillo, Lana, Trigo, Mineral; Poblado, Ciudad, Camino; Caballero, Monopolio, Año de Abundancia, Construcción de Carreteras, Punto de Victoria).
- **Audio procedural (Web Audio API):** efectos sintetizados ligeros (dados, construcción, cobro de recursos, ladrón, comercio, victoria) con botón de silencio inmediato en el HUD.
- **Persistencia en memoria, reconexión y desconexiones *(decisión por defecto)*:** las salas viven en memoria del servidor y cada jugador guarda un token en `localStorage` para reconectarse automáticamente a su asiento. Si un jugador se desconecta `> 60s`, el anfitrión puede **pausar la sala** (congelando todas las acciones de juego, descartes por 7, ofertas y ticks de bots hasta reanudar) o activar un **relevo temporal por bot** (`temp_bot_takeover`, distinto de un bot permanente) manteniendo válido el `player_token` del humano; al reconectarse, el humano **recupera el control automáticamente de inmediato** (tras completar la micro-acción atómica en curso si la hubiera). Si quien se desconecta `> 60s` es el propio **anfitrión** (en lobby o en partida), el rol de anfitrión se transfiere automáticamente al siguiente humano conectado para evitar cualquier bloqueo permanente.
- **Descarte simultáneo al sacar 7:** cuando varios jugadores tienen >7 cartas, todos descartan en paralelo en vez de esperar en fila, manteniendo el ritmo ágil.
- **Sin reloj rígido de turno para humanos (y expiración suave de ofertas de bots) *(decisión por defecto)*:** los turnos humanos no tienen límite de tiempo obligatorio; únicamente las **ofertas de comercio iniciadas por un bot** hacia humanos caducan automáticamente a los **12 segundos** si nadie responde, para que un jugador distraído nunca congele el turno de la IA.

---

## 6. Especificación del Motor de Reglas de Catán (Autoritativo en Servidor)

Toda validación y mutación de estado ocurre exclusivamente en `server/engine/` (Python puro, sin dependencias de red ni UI, determinista mediante `random.Random(seed)` para pruebas reproducibles).

### 6.1 Topología del Tablero
- Rejilla hexagonal pointy-top de radio 2 en coordenadas axiales `(q, r)` con `max(|q|, |r|, |q + r|) <= 2` → **19 hexágonos terrestres**.
- **54 vértices** (intersecciones) y **72 aristas** (caminos) generados analíticamente desde los 19 hexágonos y deduplicados con precisión geométrica determinista (IDs estables `v0..v53`, `e0..e71`, `h0..h18`).
- **Distribución de terrenos (19):** 4 Bosques (`wood`), 4 Pastos (`sheep`), 4 Campos (`wheat`), 3 Colinas (`brick`), 3 Montañas (`ore`), 1 Desierto (`desert`).
- **Fichas de número (18):** `{2:1, 3:2, 4:2, 5:2, 6:2, 8:2, 9:2, 10:2, 11:2, 12:1}`. El Desierto no recibe número e inicia con el Ladrón encima.
  - *Modo Clásico:* disposición oficial exacta del manual base de Catán (terrenos, números y puertos).
  - *Modo Aleatorio Equilibrado:* terrenos barajados aleatoriamente; asignación de números en espiral oficial A–R saltando el desierto y verificando estrictamente que **ningún 6 sea adyacente a otro 6 u 8, ni ningún 8 adyacente a otro 8** (si la posición del desierto rompe el espaciado espiral, se rota el punto de inicio o se reubican pares conflictivos preservando el equilibrio).
- **9 Puertos costeros** (4 genéricos `3:1`, 5 especializados `2:1` uno por recurso), anclados cada uno a una arista costera específica (otorgando el beneficio a ambos vértices de esa arista).

### 6.2 Inventarios, Costos y Límites
- **Piezas por jugador:** máximo **5 Poblados**, **4 Ciudades** y **15 Caminos**. Al mejorar un Poblado a Ciudad, el Poblado regresa inmediatamente a la reserva del jugador.
- **Colores de jugador:** Rojo Carmesí, Azul Zafiro, Marfil/Perla, Ámbar/Naranja (paleta de alto contraste sobre los terrenos 3D).
- **Banca de recursos:** exactamente **19 cartas** de cada uno de los 5 recursos (95 en total).
  - *Regla oficial de escasez de banca:* si al resolver una tirada la banca no tiene suficientes cartas de un recurso para pagar a todos los jugadores que deberían cobrarlo, **ningún jugador recibe ese recurso** en esa tirada, **salvo** si solo un único jugador debía recibir ese recurso, en cuyo caso recibe todas las cartas restantes de la banca.
- **Costos de construcción:**
  - Camino: `1 Madera + 1 Ladrillo`
  - Poblado: `1 Madera + 1 Ladrillo + 1 Lana + 1 Trigo`
  - Ciudad: `2 Trigo + 3 Mineral`
  - Carta de Desarrollo: `1 Lana + 1 Trigo + 1 Mineral`
- **Mazo de Cartas de Desarrollo (25 cartas, barajado al inicio):**
  - 14 Caballero (`knight`)
  - 5 Punto de Victoria (`victory_point`: Biblioteca, Mercado, Gran Salón, Capilla, Universidad)
  - 2 Construcción de Carreteras (`road_building`)
  - 2 Año de Abundancia (`year_of_plenty`)
  - 2 Monopolio (`monopoly`)

### 6.3 Máquina de Estados y Flujo de Partida
1. **`LOBBY`:** configuración de asientos (3–4), modo de tablero/puertos, dificultad de bots y botón de inicio del anfitrión.
2. **`SETUP_ROUND_1` (orden 1 → N) y `SETUP_ROUND_2` (orden N → 1):**
   - Cada jugador coloca 1 Poblado gratis respetando la **Regla de Distancia** (ningún vértice adyacente ocupado) y luego 1 Camino gratis conectado exactamente a **ese** Poblado recién colocado.
   - Al completar el 2.º Poblado (en `SETUP_ROUND_2`), el jugador recibe inmediatamente 1 carta de recurso por cada hexágono terrestre (no desierto) adyacente a ese 2.º Poblado.
3. **`PRE_ROLL` (inicio de turno regular):**
   - El jugador activo puede tirar los dados (`roll_dice`) **o** jugar 1 carta de desarrollo elegible antes de tirar (ej. Caballero para despejar un hexágono bloqueado antes de lanzar).
4. **Resolución de tirada (2d6):**
   - **2–6, 8–12:** todos los hexágonos con ese número que **no** tienen al Ladrón producen (1 por Poblado, 2 por Ciudad, respetando la regla de escasez de banca) → pasa a `MAIN`.
   - **7:**
     - **`DISCARD`:** si uno o más jugadores tienen `> 7` cartas de recurso, deben descartar exactamente `floor(total / 2)` cartas (todos los afectados en paralelo).
     - **`MOVE_ROBBER`:** el jugador activo debe mover el Ladrón a un hexágono **distinto** al actual.
     - **`STEAL`:** si hay al menos 1 rival con Poblado/Ciudad adyacente al nuevo hexágono del Ladrón y al menos 1 carta en mano, el jugador activo elige a qué rival robarle 1 carta al azar (si solo hay 1 víctima elegible, puede confirmarla o seleccionarla directamente en un clic; si no hay víctimas elegibles, pasa directo a `MAIN`).
5. **`MAIN` (Comercio y Construcción intercalados libremente):**
   - **Comercio con banca/puertos:** `4:1` base, `3:1` si controla un puerto genérico, `2:1` si controla el puerto del recurso entregado.
   - **Comercio entre jugadores *(protocolo detallado — decisión por defecto)*:** puede existir como máximo **1 oferta activa a la vez** (`active_trade_offer`). El jugador activo envía una oferta (`give` no vacío, `want` no vacío, sin pedir el mismo recurso que entrega, y validando que posee las cartas ofrecidas) a todos o a jugadores específicos. Mientras la oferta está abierta puede seguir construyendo o comerciando con la banca; si gasta cartas necesarias para cumplir su oferta, el servidor la **cancela automáticamente** (`trade_cancelled`). Los destinatarios pueden **Aceptar**, **Rechazar** o enviar una **Contraoferta de un solo paso** adjunta a la oferta activa (sin revelar al destinatario si el jugador activo posee las cartas pedidas; la disponibilidad se valida solo en la vista/confirmación del jugador activo). Cuando uno o más aceptan o envían contraoferta asequible, el jugador activo confirma en 1 clic con quién cierra el trato.
   - **Construcción:**
     - *Camino:* arista libre conectada a un camino, poblado o ciudad propia, sin atravesar un poblado/ciudad rival.
     - *Poblado:* vértice libre cumpliendo Regla de Distancia y conectado a al menos un camino propio.
     - *Ciudad:* reemplaza un poblado propio existente.
     - *Comprar carta de desarrollo:* roba del mazo si quedan cartas.
   - **Jugar carta de desarrollo:** máximo **1 carta no-PV por turno** y **nunca comprada en el mismo turno**.
     - *Caballero:* incrementa contador de caballeros jugados, recalcula Gran Ejército y entra en `MOVE_ROBBER` → `STEAL` (regresando a `PRE_ROLL` o `MAIN` según cuándo se jugó).
     - *Construcción de Carreteras:* entra en subfase `ROAD_BUILDING` para colocar hasta 2 caminos gratuitos válidos (o 1 si solo le queda 1 pieza o 1 arista legal; 0 si no hay aristas legales).
     - *Año de Abundancia:* el jugador elige 2 recursos cualesquiera disponibles en la banca (pueden ser iguales o distintos).
     - *Monopolio:* el jugador elige 1 tipo de recurso y todos los demás jugadores le entregan todas las cartas que tengan de ese recurso.
   - **Terminar turno (`end_turn`):** limpia ofertas de comercio abiertas, desbloquea cartas de desarrollo compradas en este turno para turnos futuros y pasa el turno al siguiente jugador en `PRE_ROLL`.
6. **Premios Especiales y Victoria:**
   - **Ruta Comercial más Larga (+2 PV):** cálculo exacto mediante búsqueda DFS con backtracking de la trayectoria simple más larga (sin repetir aristas) en el grafo de caminos del jugador, **prohibiendo atravesar vértices ocupados por poblados o ciudades rivales**. Se otorga al alcanzar longitud `>= 5` y solo cambia cuando otro jugador supera estrictamente al poseedor actual. Si un poblado rival parte la ruta del poseedor actual: si otro jugador queda estrictamente líder (`>= 5`), la recibe; si hay empate entre otros o nadie llega a 5, vuelve a la banca; si el poseedor actual sigue empatado en la cabeza (`>= 5`), la conserva.
   - **Gran Ejército de Caballería (+2 PV):** al jugar `>= 3` Caballeros; cambia cuando otro jugador supera estrictamente al poseedor actual.
   - **Victoria (`GAME_OVER`):** se evalúa tras cada acción del jugador activo. Si `PV_visibles + cartas_PV_ocultas >= 10` durante **su propio turno**, se revelan automáticamente las cartas de PV ocultas y gana la partida. (Si un jugador llegara a 10 PV durante el turno de otro por corte de Ruta Comercial, gana automáticamente al comenzar su propio turno).

---

## 7. Arquitectura de Red, Salas y Bots IA

### 7.1 Backend (`server/`)
- **Stack:** `FastAPI` + `uvicorn[standard]` (WebSockets nativos) + `pydantic` v2.
- **Un solo puerto (ej. `8000`):**
  - `GET /` y `/static/*`: sirve la aplicación web 3D.
  - `POST /api/rooms`: crea una sala (multijugador o partida rápida solo contra bots) y devuelve `room_code` + `player_token` del anfitrión.
  - `POST /api/rooms/{code}/join`: valida código y disponibilidad, devuelve `player_token` del asiento.
  - `GET /api/rooms/{code}`: estado público resumido del lobby antes de conectar.
  - `WS /ws/{code}?token=...`: canal bidireccional de acciones del jugador y difusión de estado + eventos de animación.
- **Redacción estricta de privacidad:** cada cliente recibe su propia vista serializada (`PublicGameState` + `private_self`: sus cartas de recurso exactas, sus cartas de desarrollo sin jugar y sus banderas de elegibilidad). Los demás jugadores solo ven `resource_count` y `dev_card_count` de sus rivales.
- **Cola de eventos de animación (`events`):** cada transición del motor emite eventos estructurados con `seq` monotónico (`dice_rolled`, `resources_produced`, `robber_discarded`, `robber_moved`, `resource_stolen`, `road_built`, `settlement_built`, `city_built`, `dev_card_bought`, `dev_card_played`, `trade_proposed`, `trade_completed`, `award_changed`, `game_won`) para que todos los clientes reproduzcan exactamente la misma coreografía 3D en orden.
- **Reconexión, pausa y failover de anfitrión *(decisión por defecto)*:** al volver a abrir la URL o recargar, el cliente lee `room_code` + `player_token` de `localStorage`, reconecta el WebSocket y recibe una instantánea completa del tablero y su mano sin reproducir eventos viejos. El gestor de salas (`server/rooms.py`) mantiene el estado `paused` (bloqueo global de acciones de juego y ticks de bots), distingue asientos `permanent_bot` vs `temp_bot_takeover` (restaurando control inmediato al reconectarse el humano dueño del token), y ejecuta transferencia automática de anfitrión al siguiente humano conectado si el anfitrión permanece desconectado `> 60s`.

### 7.2 Inteligencia Artificial de Bots (`server/ai/`)
- **Ejecución asíncrona con ritmo natural:** el controlador de bots observa el estado de la sala y ejecuta una acción cada `700–1100 ms` (configurable más rápido o normal) para que los jugadores humanos disfruten viendo rodar los dados del bot, volar sus recursos y construirse sus poblados en 3D.
- **Dos perfiles seleccionables (`Casual` y `Táctico`):**
  - **Despliegue inicial:** puntúa todos los vértices legales combinando pips esperados (`6/8=5 ... 2/12=1`), diversidad de recursos (evitar depender de un solo recurso, priorizar Madera+Ladrillo en ronda 1 y completar Trigo+Mineral en ronda 2) y acceso a puertos. Coloca el camino apuntando al mejor vértice futuro libre.
  - **Pre-tirada:** si el Ladrón bloquea un hexágono propio de alto valor (`>= 3` pips) y tiene un Caballero jugable (o está a 1 Caballero del Gran Ejército / victoria), juega el Caballero antes de tirar.
  - **Construcción y comercio:** prioriza acciones que acerquen a 10 PV (`Ciudad > Poblado en buen vértice > Camino hacia expansión o Ruta más Larga > Carta de Desarrollo`), usa comercio `4:1`/`3:1`/`2:1` inteligentemente para completar construcciones o reducir riesgo de descarte >7, y **evalúa ofertas de comercio humano** aceptando intercambios beneficiosos (rechazando si el humano está a 8–9 PV y le regalaría la victoria) y ocasionalmente proponiendo intercambios al humano. Cuando un bot propone un comercio a humanos, espera respuestas hasta un **límite de 12 segundos** (mostrando barra de cuenta regresiva en la tarjeta flotante); si recibe una contraoferta de un paso, la evalúa inmediatamente (acepta o rechaza sin bucles), y si expira o todos rechazan, retira la oferta (`trade_cancelled`) y prosigue su turno.
  - **Ladrón y descarte:** mueve el Ladrón al hexágono de mayor producción del rival líder (evitando bloquearse a sí mismo), roba al rival con más PV de ese hexágono y al descartar en 7 conserva las cartas más útiles para su siguiente construcción.

---

## 8. Dirección Visual 3D y Sistema de Animaciones (`static/js/scene/`)

### 8.1 Estética: Diorama Artesanal de Lujo + Fantasía Épica Cinematográfica
- **Escena y Postprocesado:** `THREE.WebGLRenderer` (antialias, `ACESFilmicToneMapping`, sombras `PCFSoftShadowMap`) + `EffectComposer` con `RenderPass` → `UnrealBloomPass` (umbral alto y suave para que solo brillen luces cálidas, halos de recursos, ventanas de poblados/ciudades, vetas de mineral y destellos de construcción) → `OutputPass`.
- **Iluminación cinematográfica:**
  - Sol cálido de hora dorada (`DirectionalLight` ámbar dorado) proyectando sombras suaves definidas sobre el relieve de los hexágonos.
  - Luz hemisférica cielo crepuscular / rebote cálido (`HemisphereLight`) para evitar sombras negras muertas.
  - Luz de contorno épica (`Rim Light` fría azulada-violácea desde el horizonte opuesto) que recorta siluetas de montañas, bosques y castillos.
  - Luces puntuales dinámicas temporales en eventos (destello dorado al construir/producir, aura violeta oscura bajo el Ladrón).
- **Los 6 Terrenos 3D Esculpidos (cada hexágono sobre un zócalo biselado artesanal):**
  1. **Bosque (Madera):** base musgosa esculpida + 10–14 pinos y robles multicapa en geometría estilizada de detalle con balanceo suave por viento en shader/animación + rocas y tocón de leñador.
  2. **Colinas (Ladrillo):** terrazas escalonadas de arcilla terracota y ocre, bloque de cantera, horno de ladrillos artesanal con brasa cálida emisiva y sendero de tierra.
  3. **Pastos (Lana):** colinas verde esmeralda suaves, cerca de madera artesanal, flores diminutas y rebaño de 3–5 ovejas 3D estilizadas que rotan y pastan suavemente.
  4. **Campos (Trigo):** parcelas doradas onduladas con haces densos de espigas de trigo instanciadas que se mecen en olas de viento + un pequeño molino de viento 3D con aspas giratorias.
  5. **Montañas (Mineral):** picos rocosos escarpados de pizarra oscura con cumbres nevadas, vetas metálicas brillantes (plata/oro con `emissive` sutil que responde al *bloom*) y anillos de niebla alpina semitransparente girando lento alrededor de las cimas.
  6. **Desierto:** dunas doradas esculpidas con ondas de arena, ruina de piedra erosionada y partículas tenues de polvo flotando al sol.
- **Océano, Costas y Puertos:**
  - Shader GLSL personalizado de agua: gradiente de turquesa translúcido en aguas someras cerca de la isla hacia azul zafiro profundo en mar abierto, olas compuestas animadas, **espuma blanca animada** rodeando el perímetro costero de los 19 hexágonos y reflejos dorados especulares del sol.
  - Marco artesanal opcional sutil o acantilados costeros naturales sumergiéndose en el mar, con **9 muelles de madera** conectando cada par de vértices portuarios a **barcos veleros 3D** que flotan con balanceo realista sobre las olas y lucen su vela con emblema claro (`3:1` o `2:1` + icono del recurso).
- **Legibilidad táctica impecable:**
  - **Fichas de número:** medallones 3D en marfil tallado y aro de latón dorado suspendidos ligeramente por encima del relieve central de cada hexágono para que nunca queden tapados por árboles o montañas; tipografía nítida con puntos de probabilidad (`•` a `•••••`) y rojo carmesí vibrante en `6` y `8`.
  - **Cámara inteligente:** `OrbitControls` con amortiguación sedosa (`damping`), ángulos polar/zoom restringidos para no perder la isla, más botones rápidos de vista (`Isométrica`, `Cenital táctica`, `Centrar`) y encuadre suave opcional en eventos épicos sin secuestrar el control del jugador.

### 8.2 Catálogo de Animaciones Protagonistas (`AnimationQueue`)
Las animaciones de red se reproducen mediante una cola secuencial ágil (con posibilidad de acelerar/saltar sutilmente si se acumulan turnos de bots):
1. **Lanzamiento de Dados 3D:** dos dados tallados en marfil y oro con caras numeradas reales se lanzan desde el borde superior sobre el centro de la isla, giran y rebotan físicamente con gravedad/restitución hasta posarse exactamente en las caras `(d1, d2)` enviadas por el servidor, con un pulso dorado (o onda carmesí sombría al sacar `7`) antes de desaparecer suavemente.
2. **Obtención de Recursos (Coreografía Estelar):**
   - Cada hexágono que coincide con la tirada **se eleva suavemente** unos milímetros mientras un **anillo y haz de luz dorada** emerge de su perímetro y su ficha numérica brilla intensamente.
   - Desde cada hexágono activado brotan **orbes/emblemas 3D luminosos** (color y símbolo del recurso: tronco verde/ámbar, bloque terracota, vellón blanco perla, espiga dorada, cristal mineral azul-plata) con estela de partículas.
   - Los orbes trazan una curva parabólica épica primero hacia los poblados/ciudades productores adyacentes (1 por poblado, 2 por ciudad), hacen un destello de impacto con etiquetas flotantes `+1 Madera` / `+2 Mineral`, y luego fluyen hacia la barra de recursos del jugador correspondiente provocando un pulso luminoso en sus cartas.
3. **Construcciones:**
   - *Camino:* la calzada de madera/piedra se despliega y asienta con impacto firme, nube radial de polvo cálido y destello dorado en sus bordes.
   - *Poblado:* desciende desde el aire con rebote elástico (*overshoot* sutil), levanta un anillo de polvo/partículas al tocar tierra y enciende las ventanas cálidas de la casita.
   - *Ciudad:* sobre el poblado existente aparece un círculo rúnico dorado en el suelo, sube un haz de luz cálida mientras las torres de la fortaleza crecen y sustituyen la cabaña con chispas doradas ascendentes y estandarte ondeando.
4. **Ladrón:** el centinela de obsidiana se envuelve en un vórtice oscuro, se eleva y planea en arco amenazador sobre la isla hasta descender con golpe seco sobre el hexágono objetivo, generando una onda oscura que atenúa el brillo de la ficha numérica bloqueada; si roba una carta, un destello sombrío viaja de la víctima al ladrón.
5. **Interacción de Colocación:** al entrar en modo construir (o en despliegue inicial / mover ladrón), todos los vértices, aristas o hexágonos válidos pulsan con aros dorados luminosos; al pasar el cursor (o tocar en móvil) aparece una **previsualización fantasma 3D translúcida** de la pieza real; clic/toque confirma.
6. **Premios Especiales y Victoria:** cuando alguien obtiene Ruta Comercial más Larga o Gran Ejército, se enciende una estela dorada recorriendo sus caminos o un aura sobre sus piezas con un estandarte animado; al alcanzar 10 PV, la cámara hace una órbita celebratoria suave con lluvia de chispas doradas y revela el resumen final completo (incluyendo cartas de PV ocultas).

---

## 9. Interfaz de Usuario (HUD) y Flujo de Pantallas

- **Paleta y estilo HUD:** paneles translúcidos oscuros en nogal/pizarra con bordes finos en oro envejecido, tipografía serif elegante para títulos (`Cinzel` / fallback Georgia) y sans-serif limpia para cifras y acciones (`Inter` / sistema), ocupando el mínimo espacio posible sobre el lienzo 3D a pantalla completa.
- **Pantalla de Inicio / Lobby:**
  - Dos entradas claras: **"Jugar Solo (1 clic)"** (selector rápido de 3/4 jugadores, mapa clásico/aleatorio, dificultad de bots) y **"Jugar con Amigos"** (Crear sala / Unirse con código + nombre).
  - En sala de espera: código grande copiable + URL directa lista para compartir por WhatsApp/Wi-Fi, lista de 3–4 asientos donde el anfitrión puede alternar asientos vacíos a Bot (`Casual` / `Táctico`), cambiar mapa/puertos e iniciar partida.
- **HUD en Partida:**
  - **Barra superior:** indicador de turno y fase actual, insignia del jugador activo, tabla compacta de jugadores (color, PV visibles, # recursos, # cartas desarrollo, # caballeros, longitud de ruta, iconos de Ruta más Larga / Gran Ejército) y botones de cámara, calidad gráfica (`Épico`/`Equilibrado`), sonido y ayuda rápida de costos.
  - **Muelle inferior:** mano privada de cartas de recurso ilustradas con contador claro + pestaña/bandeja de cartas de desarrollo propias (distinguiendo visualmente cuáles pueden jugarse este turno y cuáles están recién compradas) + botonera de acción contextual (`Tirar Dados`, `Camino`, `Poblado`, `Ciudad`, `Carta Desarrollo`, `Comerciar`, `Terminar Turno`), deshabilitando con tooltip claro lo que no se puede hacer en cada fase.
  - **Panel lateral colapsable + tarjetas flotantes de comercio:** historial de eventos con iconos en el panel colapsable; las ofertas de comercio entrantes (de humanos o bots, con barra de 12s si proviene de un bot) se muestran siempre como **tarjetas flotantes destacadas** en la esquina superior-derecha aunque el historial esté cerrado, permitiendo Aceptar, Rechazar o Contraofertar al vuelo.
  - **Modales dedicados:** Descarte por 7 (con contador exacto `X / N` a descartar), Comercio (pestaña Banca/Puertos mostrando ratios activos reales `4:1`, `3:1`, `2:1` + pestaña Jugadores con selección de destinatarios y respuesta en vivo), Elección de víctima del Ladrón, y selectores de Año de Abundancia / Monopolio.

---

## 10. Estructura de Proyecto y Estrategia de Pruebas

```text
d:\dev_work\catan-3d\
├── run.py                        # Punto de entrada en 1 comando (imprime URL local y Wi-Fi LAN)
├── requirements.txt              # fastapi, uvicorn[standard], pydantic, pytest, httpx
├── docs/superpowers/specs/       # Este diseño
├── server/
│   ├── main.py                   # App FastAPI, endpoints REST, WebSocket y archivos estáticos
│   ├── rooms.py                  # Gestor de salas, tokens de reconexión y difusión redactada
│   ├── engine/
│   │   ├── constants.py          # Terrenos, costos, distribución clásica, mazo de desarrollo
│   │   ├── board.py              # Generador topológico (19 hex, 54 vértices, 72 aristas, 9 puertos, regla 6/8)
│   │   ├── longest_road.py       # Cálculo exacto de Ruta Comercial más Larga con cortes rivales
│   │   ├── models.py             # Estado del juego, jugadores, ofertas de comercio, eventos
│   │   └── game.py               # Máquina de estados completa y validaciones de reglas oficiales
│   └── ai/
│       └── bot.py                # Heurística de despliegue, construcción, comercio y ladrón + runner async
├── static/
│   ├── index.html
│   ├── vendor/                   # Three.js y addons ESM locales (sin dependencia de CDN)
│   ├── css/                      # Estilos de lobby, HUD, modales y responsive móvil
│   └── js/
│       ├── main.js               # Bootstrap, cliente WebSocket, reconexión y puente Estado→3D/HUD
│       ├── audio.js              # Sintetizador Web Audio procedural
│       ├── ui/                   # Lobby, HUD, modales de comercio/descarte/victoria
│       └── scene/
│           ├── CatanScene.js     # Renderer, cámara, luces cinematográficas, bloom, loop 60fps
│           ├── OceanAndSky.js    # Shader GLSL de mar/espuma, nubes, polvo ambiental, puertos/barcos
│           ├── HexBuilder.js     # Geometría 3D procedural de los 6 terrenos + fichas de número
│           ├── PiecesBuilder.js  # Caminos, poblados, ciudades, ladrón y ghosts interactivos
│           ├── Dice3D.js         # Dados 3D físicos animados
│           └── Animations.js     # Cola de animaciones (haces/orbes de recursos, construcción, ladrón, victoria)
└── tests/
    ├── test_board_topology.py    # 19 hex, 54 vértices, 72 aristas, 9 puertos, nunca 6/8 adyacentes
    ├── test_rules_core.py        # Setup ida/vuelta, escasez de banca, regla distancia, límites de piezas
    ├── test_robber_and_dev.py    # 7/descarte/robo, bloqueo mismo turno, 1 por turno, Monopolio/Abundancia/Caminos/PV
    ├── test_longest_road.py      # Ramas, ciclos, cortes por poblado rival, empates y devolución a banca
    ├── test_trading_and_win.py   # Puertos 2:1/3:1/4:1, comercio P2P, victoria solo en turno propio
    ├── test_bot_simulation.py    # Partidas completas simuladas bot vs bot hasta victoria sin estados bloqueados
    └── test_multiplayer_ws.py    # Salas, privacidad de manos redactadas, reconexión y sincronización WebSocket
```

### Verificación Integral
- **Pruebas unitarias y de integración (`pytest`):** cobertura exhaustiva de todas las reglas de Catán, casos borde del manual oficial, simulaciones de partidas completas con bots y pruebas WebSocket multi-cliente verificando privacidad de manos.
- **Verificación visual e interactiva en navegador real:** levantamiento del servidor local e inspección real en navegador (Playwright / navegador integrado) verificando renderizado WebGL sin errores de consola, estética de los 6 terrenos, animaciones de dados/recursos/construcciones y flujo completo de partida solo y multi-pestaña (dos jugadores conectados a la misma sala).

---

## 11. Qué Queda a Criterio del Implementador

- Detalles exactos de los parámetros de shaders GLSL (frecuencias de ola, curvas de easing, intensidad exacta de *bloom* y posiciones de luz), calibrados visualmente hasta lograr el máximo impacto estético sin afectar la legibilidad.
- Detalles de disposición responsiva fina en pantallas pequeñas (celulares en horizontal/vertical).
- Micro-pesos heurísticos internos de los bots `Casual` vs `Táctico` y selección de semillas de prueba.
- Optimización de instancias (`InstancedMesh`) para espigas de trigo, árboles y partículas para garantizar 60 fps fluidos.
