# Plataforma Multi-Juego de Mesa (Core + GamePlugin) — Documento de Diseño

**Fecha:** 2026-12-14  
**Ubicación del proyecto:** `d:\dev_work\catan-3d`  
**Tamaño del trabajo:** Proyecto completo (arquitectura monolítica `Core + GamePlugin`, base de datos SQLite con cuentas/ELO/leaderboard/event sourcing ligero, refactor de Catán 3D como primer plugin, juego de referencia Conecta 4, frontend Platform Shell SPA sin build y guía para desarrolladores en `README.md`).

---

## 1. Intención y Porqué

Evolucionar el proyecto actual **Catán 3D** hacia una **plataforma web monolítica multi-juego de mesa** donde los usuarios inicien sesión con su cuenta, naveguen un catálogo de juegos y compartan una experiencia unificada para **salas públicas y privadas, partidas contra bots, sistema de ELO, leaderboards e historial**.

El objetivo arquitectónico central es aislar todo lo transversal en un **Core reutilizable** y definir un contrato limpio **`GamePlugin`** (tanto en backend como en frontend) para que añadir futuros juegos de mesa requiera implementar únicamente las reglas, la IA opcional y la vista específica del juego, heredando automáticamente autenticación, lobbies, WebSockets, reconexión, pausa, persistencia determinista, ELO y rankings.

Para demostrar de forma real que el contrato no está acoplado a Catán 3D, esta primera versión incluye **dos juegos completos y muy distintos** sobre el mismo Core:
1. **Catán 3D** (3–4 jugadores, tablero hexagonal 3D en Three.js, manos privadas, descartes simultáneos, comercio con ofertas con expiración, bots estratégicos).
2. **Conecta 4** (2 jugadores, tablero 2D, partidas rápidas con empate posible y bot IA) como plugin de referencia liviano.

---

## 2. Objetivos, No-Objetivos y Anti-Objetivos

### Objetivos
1. **Autenticación y base de datos de usuarios:** registro e inicio de sesión simple (usuario + contraseña) persistido en SQLite local (`data/platform.db`), con sesiones seguras por cookie `HttpOnly` y retorno automático al abrir enlaces directos a salas (`/?room=...` o `/rooms/...`).
2. **Core compartido de plataforma:**
   - Catálogo de juegos alimentado por un registro de plugins (`GameRegistry`), mostrando juegos jugables y tarjetas de *"Próximamente"*.
   - Lobbies compartidos por juego con **listado en vivo de salas públicas**, **salas privadas por código/enlace** y **modo Solo contra bots**.
   - Gestión común de salas: asientos vinculados a `user_id`, configuración dinámica generada desde el esquema de cada plugin, badge automático **Ranked / Casual**, pausa/reanudación, desconexión con failover de anfitrión y relevo temporal por bot.
   - **ELO independiente por juego** calculado únicamente en partidas **100 % humanas**, más **Leaderboard** y **Perfil/Historial** con variación de ELO (`±Δ`).
   - **Event Sourcing ligero** en SQLite (`seed` + `config_json` + log de acciones en `match_actions`) para que las partidas iniciadas sobrevivan reinicios del servidor y ningún juego futuro acumule deuda técnica de serialización.
3. **Refactor de Catán 3D sin regresiones:** adaptar `CatanGame` y `CatanBot` al contrato `GamePlugin` y el cliente 3D/HUD al contrato de adaptador frontend, manteniendo intactas las 100 % reglas oficiales, el diorama Three.js, las animaciones, el audio y las pruebas existentes.
4. **Conecta 4 como juego de referencia real:** implementar Conecta 4 (1v1 con bot `casual`/`tactical` y soporte de empate) usando exactamente las mismas APIs, lobby, ELO y leaderboard que Catán.
5. **Guía de extensibilidad en `README.md`:** documentación paso a paso clara y accionable para añadir un nuevo juego a la plataforma y las consideraciones clave (determinismo, vistas privadas, rankings, timers, ciclo de vida frontend y pruebas).

### No-Objetivos (fuera de alcance en esta versión)
- Migración a `boardgame.io` o introducción de Node.js/bundlers/React (descartado por consenso tras evaluar documentación y entorno).
- Recuperación de contraseña por correo, OAuth externo (Google/Discord), verificación por email, roles de moderador o panel administrativo.
- Chat de voz, lista de amigos, invitaciones push, torneos automatizados o espectadores externos.
- Visor interactivo de *replays* paso a paso en la UI (aunque el log `match_actions` deja la base de datos lista para construirlo después).
- Otros juegos jugables aparte de Catán 3D y Conecta 4 (solo tarjetas de *"Próximamente"* en el catálogo).

### Anti-Objetivos (qué haría fallar el proyecto aunque técnicamente compile)
- **Acoplamiento oculto de Catán en el Core:** que `server/core/rooms.py` o el Lobby frontend tengan condicionales `if game_id == "catan"` para reglas, opciones, bots o timers.
- **Regresiones visuales o de memoria en Catán 3D:** degradar el diorama 3D, romper las animaciones o dejar fugas de contexto WebGL/`requestAnimationFrame` al entrar y salir entre Catán, el catálogo y Conecta 4.
- **Inflación o corrupción del ELO:** permitir que partidas con bots, partidas con relevo temporal de bot, partidas abortadas o dobles envíos de finalización modifiquen el ELO.
- **Filtración de estado privado:** que el Core o algún plugin envíe manos ocultas o información privada de un jugador a otro en los snapshots WebSocket.

---

## 3. Restricciones del Entorno

- **Ubicación del repositorio:** `d:\dev_work\catan-3d`.
- **Runtime disponible:** Python 3.12.10 (`.venv` con `fastapi`, `uvicorn`, `pydantic`, `pytest`, `httpx`, `playwright`). **No hay Node.js ni npm instalados.**
- **Arranque monolítico en 1 comando:** `.\.venv\Scripts\python.exe run.py` debe levantar toda la plataforma (BD SQLite auto-inicializada, REST, WebSockets y frontend) en un solo puerto utilizable en `localhost` y red Wi-Fi local.
- **Cero dependencias externas de CDN en ejecución:** todos los assets y librerías (incluido Three.js en `static/vendor/`) se sirven localmente.
- **Dependencias Python:** preferir librería estándar de Python (`sqlite3`, `hashlib.scrypt`, `hmac`, `secrets`) y las librerías ya instaladas en `requirements.txt` para evitar instalar dependencias nativas innecesarias.

---

## 4. Enfoques Considerados y Elección

Primero se evaluó adaptar el proyecto a **`boardgame.io`** (Node.js/Koa/Socket.IO). Se descartó porque: (a) exige instalar Node.js y reescribir todo el motor y bots de Catán desde Python a JS/TS; (b) no ofrece bots nativos en servidor para multijugador online ni pausa/relevo; (c) tampoco resuelve cuentas de usuario, ELO ni leaderboard; y (d) el framework mantiene actividad mínima en `v0.50.x`.

Sobre el monolito Python existente se evaluaron tres enfoques:

1. **Enfoque 1 — Monolito Modular (`Core + GamePlugin`) + Shell SPA ligero en ES Modules + Event Sourcing ligero *(Elegido por el usuario)***
   - Backend dividido en `server/core/` (BD, auth, ELO, registro de plugins, gestor genérico de salas/WS/bots y log determinista de acciones) y `server/games/<game_id>/` (plugins enchufables).
   - Frontend SPA ligero en Vanilla ES Modules (`static/platform/` + `static/games/<game_id>/`) con ciclo de vida explícito `mount / onState / unmount`.
   - *Por qué se eligió:* mantiene arranque en 1 comando sin Node.js, reutiliza casi todo Catán 3D y sus tests, ofrece navegación fluida sin recargas completas entre catálogo/salas/juegos y evita deuda técnica futura de persistencia gracias al log determinista (`seed` + `match_actions`) sin obligar a serializar snapshots manuales complejos.
2. **Enfoque 2 — Mismo Core Python + Páginas Multi-Página (MPA con Jinja2)**
   - Cada vista (`/login`, `/`, `/games/{id}`, `/play/{code}`) renderizada como página HTML independiente.
   - *Trade-off descartado:* simplificaba la limpieza de WebGL al recargar el documento, pero empeoraba la fluidez de navegación y lobbies en vivo e introducía plantillas Jinja2 innecesarias.
3. **Enfoque 3 — Enfoque 1 con snapshots completos `to_snapshot/from_snapshot` en cada jugada**
   - Serialización completa del estado interno `G` de cada juego en SQLite tras cada turno.
   - *Trade-off descartado:* sobreingeniería para `CatanGame` hoy; el Event Sourcing ligero del enfoque elegido cubre recuperación tras reinicios y futuros *replays* aprovechando que `CatanGame` ya es 100 % determinista con `random.Random(seed)`.

---

## 5. Decisiones Acordadas vs. Decisiones del Diseñador

### Decidido explícitamente por el usuario
- Arquitectura monolítica Python **Core + `GamePlugin`** (sin `boardgame.io`).
- **ELO independiente por juego**, aplicable **solo en partidas 100 % humanas**.
- **Lobbies compartidos con 3 modos:** listado en vivo de salas públicas + salas privadas por código/enlace + modo Solo contra bots.
- **Event Sourcing ligero** (semilla + configuración + log de acciones) en el Core para persistencia de partidas sin deuda técnica futura.
- **Catán 3D** refactorizado como primer juego + **Conecta 4** como mini-juego 1v1 de referencia + tarjetas *"Próximamente"* en el catálogo.
- **Guía paso a paso en `README.md`** para añadir nuevos juegos y sus consideraciones.

### Decisiones y propuestas del diseñador *(marcadas para verificación en la revisión)*
- **Base de datos SQLite local (`data/platform.db`):** auto-creada al arrancar con modo `WAL` y `FOREIGN KEYS = ON`, encapsulada en un módulo repositorio (`server/core/db.py`) para permitir migrar a PostgreSQL en el futuro sin tocar reglas ni rutas. *(Añadir `data/` a `.gitignore`).*
- **Autenticación simple con cookies `HttpOnly`:** `username` (3–20 caracteres `[a-zA-Z0-9_-]`, único sin distinguir mayúsculas/minúsculas), `password` (mínimo 6 caracteres, hash `hashlib.scrypt` con sal aleatoria por usuario) y `display_name` opcional (por defecto igual a `username`). Sesiones en tabla `sessions` con token opaco hasheado (SHA-256) y expiración de 30 días en cookie `bg_session` (`HttpOnly`, `SameSite=Lax`, `Path=/`).
- **Acceso por enlace de invitación sin sesión:** si un usuario no autenticado abre `/?room=CODE` (o `/rooms/CODE`), la pantalla de Login/Registro le indica a qué sala va a entrar y, al autenticarse o registrarse, lo redirige automáticamente a esa sala.
- **Regla de Ranked vs. Casual y relevo temporal por bot *(decidido por el usuario)*:** una sala inicia como **Ranked** si y solo si todos los asientos ocupados son humanos distintos (`0` bots) y el anfitrión no activó el toggle opcional de Casual en sala de espera. Activar el **relevo temporal por bot (`temp_bot_takeover`)** para un jugador desconectado **no convierte la partida en Casual de forma permanente**: si ese humano regresa y retoma el control antes del final, la partida conserva su estatus Ranked; únicamente si al momento de llegar a `GAME_OVER` algún humano sigue relevado por bot (nunca regresó), la partida se finaliza como **Casual** (`is_ranked = 0`, sin modificar el ELO).
- **Cierre y abandono de partidas en curso (`in_progress` → `abandoned`) *(decidido por el usuario)*:**
  - **Partidas Solo o Casual:** al salir de una partida activa se ofrecen dos acciones: **"Salir temporalmente"** (desconecta el socket y deja la partida retomable) o **"Abandonar partida"** (`abandon_match`), que marca la partida como `abandoned` en SQLite sin afectar ELO y libera la sala. En Casual multijugador el anfitrión puede cerrar la sala con `abandon_match`.
  - **Partidas Ranked multijugador:** nadie puede abortar unilateralmente (evita evadir pérdida de ELO). Una partida Ranked solo pasa a `abandoned` sin ELO por **acuerdo unánime de todos los humanos** (flujo de votación `vote_abort` en WS) o por **limpieza automática tras 30 minutos con todos los humanos desconectados** (reaper periódico en `RoomManager` + chequeo al arrancar). *(En juegos que soportan rendición explícita como Conecta 4, `resign` finaliza la partida normalmente como `finished` y sí aplica ELO).*
- **Máximo 1 sala/partida activa por usuario *(decidido por el usuario)*:** cada usuario solo puede ocupar un asiento en la plataforma a la vez. Si está en una **sala de espera** sin iniciar y crea o se une a otra sala, el Core lo saca automáticamente de la sala de espera anterior. Si tiene una **partida `in_progress`**, `create_room` y `join_room` devuelven `409 ACTIVE_MATCH_IN_PROGRESS` (con el `room_code` activo) y el Inicio muestra el banner **"Tienes una partida en curso — Volver a la sala"** para retomarla o abandonarla antes de abrir otra.
- **Comportamiento tras `GAME_OVER` y `rematch` *(decisión del diseñador)*:** cuando una partida termina (`GAME_OVER`), `leave_room` sí está permitido y libera el asiento del jugador (destruyendo la sala si ya no quedan humanos). Al pulsar `rematch` el anfitrión: en **Solo** inicia una nueva partida de inmediato con los mismos bots/ajustes; en **Multijugador** devuelve la sala a la **Sala de Espera compartida** (`room.game = None`, conservando los asientos restantes) para que nadie quede atrapado en una nueva partida Ranked sin consentimiento y el anfitrión pueda ajustar o pulsar Iniciar de nuevo.
- **Fórmula ELO unificada (2 a N jugadores):**
  - Rating inicial por `(user_id, game_id)`: `1000.0` (mostrado redondeado al entero; piso mínimo `100.0`).
  - Factor $K = 32$ si el jugador tiene $< 30$ partidas Ranked en ese juego; $K = 20$ si tiene $\ge 30$.
  - Cada plugin entrega `list[PlayerRanking(player_id, rank, score)]` al terminar la partida (`rank = 1` ganador; empates comparten el mismo `rank`).
  - Para cada jugador $i$ frente a los demás $N - 1$ rivales $j$:
    - $S_{ij} = 1.0$ si $\text{rank}_i < \text{rank}_j$, $0.5$ si empatan, $0.0$ si $\text{rank}_i > \text{rank}_j$.
    - $E_{ij} = \frac{1}{1 + 10^{(R_j - R_i)/400}}$.
    - $\Delta R_i = \frac{K_i}{N - 1} \sum_{j \neq i} (S_{ij} - E_{ij})$.
  - En juegos 1v1 como Conecta 4 ($N = 2$), esta fórmula se reduce exactamente al ELO clásico (incluyendo empates con $S = 0.5$).
- **Historial del juego en el Hub *(decisión del diseñador)*:** la pestaña **"Mi historial"** dentro del Hub de cada juego muestra las últimas 20 partidas finalizadas/abandonadas **del usuario autenticado para ese juego específico** (tanto Ranked con `±Δ` de ELO como Casual/Solo con etiqueta clara *"Casual"*).
- **Escena 3D de Catán solo dentro de Catán:** el Catálogo, el Hub de juegos, el Leaderboard y la Sala de Espera usan la estética oscura/dorada artesanal en HTML/CSS sin inicializar WebGL en segundo plano (carga instantánea y cero consumo de GPU en Conecta 4 o el Home). El diorama 3D de Catán se monta al entrar a una partida de Catán y libera todos sus recursos (`renderer`, `composer`, `controls`, listeners y `requestAnimationFrame`) en `unmount()`.
- **Salas públicas en vivo:** un WebSocket ligero de lobby (`/ws/lobby`) notifica a los usuarios en el Hub del juego cada vez que una sala pública se crea, cambia de asientos/estado, inicia o desaparece (con carga inicial vía REST `GET /api/games/{game_id}/rooms`).
- **Partidas en progreso tras reinicio del servidor:** al arrancar el servidor, las partidas `in_progress` cuya última actividad tenga más de 30 minutos se marcan automáticamente como `abandoned`. Las restantes se rehidratan en memoria (marcando los asientos humanos como desconectados para permitir reconexión inmediata y pausando bots hasta que se reconecte un humano). Las salas en espera no iniciadas son efímeras y no se persisten.

---

## 6. Arquitectura del Sistema

### 6.1 Estructura de Directorios Propuesta

```text
catan-3d/
├── run.py
├── requirements.txt
├── README.md                              # Incluye guía paso a paso para añadir nuevos juegos
├── data/                                  # Ignorado por git; contiene platform.db
├── server/
│   ├── main.py                            # Ensambla FastAPI, inicializa DB, registra plugins y monta routers
│   ├── core/
│   │   ├── models.py                      # ActionError, ConfigField, GameMetadata, PlayerRanking, etc.
│   │   ├── plugin.py                      # Interfaz GamePlugin + GameRegistry
│   │   ├── db.py                          # SQLite WAL, esquema, repositorios (users, sessions, ratings, matches, actions)
│   │   ├── auth.py                        # Hashing scrypt, cookies HttpOnly, dependencias FastAPI (get_current_user)
│   │   ├── elo.py                         # Cálculo ELO 2..N jugadores
│   │   ├── rooms.py                       # RoomManager genérico, salas públicas/privadas/solo, WS, timers, bots, rehidratación
│   │   └── routes.py                      # REST API (/api/auth/*, /api/games/*, /api/rooms/*, /api/users/*) + WS (/ws/lobby, /ws/rooms/{code})
│   └── games/
│       ├── catan/
│       │   ├── plugin.py                  # CatanPlugin implementando GamePlugin
│       │   ├── engine/                    # board.py, constants.py, game.py, longest_road.py, models.py
│       │   └── ai/                        # bot.py (CatanBot + execute_action)
│       └── connect4/
│           ├── plugin.py                  # Connect4Plugin implementando GamePlugin
│           ├── engine.py                  # Connect4Game (determinista, 7x6 / 9x6, empate, rendición)
│           └── bot.py                     # Connect4Bot (casual + tactical alpha-beta minimax)
├── static/
│   ├── index.html                         # Platform Shell SPA + importmap Three.js
│   ├── vendor/                            # Three.js y addons locales (sin cambios)
│   ├── css/
│   │   ├── platform.css                   # Estilos del Shell (Login, Catálogo, Hub, Lobby, Leaderboard, Perfil)
│   │   └── styles.css                     # Estilos de Catán 3D (encapsulados bajo .catan-view o preservados)
│   ├── platform/
│   │   ├── app.js                         # Bootstrap SPA, router (/ , /games/:id, /rooms/:code, /profile), sesión y montado de juegos
│   │   ├── api.js                         # Cliente HTTP + manejo de 401/errores
│   │   ├── registry.js                    # Registro frontend de plugins (import dinámico de adaptadores)
│   │   ├── roomClient.js                  # Cliente WebSocket genérico de sala + reconexión automática
│   │   └── ui/
│   │       ├── AuthUI.js                  # Login y Registro
│   │       ├── CatalogUI.js               # Inicio con catálogo de juegos, banner de reconexión y "Próximamente"
│   │       ├── GameHubUI.js               # Hub compartido: salas públicas en vivo, crear/unirse/solo, Leaderboard e Historial
│   │       ├── WaitingRoomUI.js           # Sala de espera genérica (asientos, bots, opciones dinámicas del plugin, Ranked/Casual)
│   │       └── ProfileUI.js               # Perfil del usuario (ELO por juego, estadísticas, historial)
│   └── games/
│       ├── catan/
│       │   ├── adapter.js                 # Implementa mount / onState / unmount conectando RoomClient con Catán 3D
│       │   ├── audio.js                   # SoundFX actual
│       │   ├── scene/                     # CatanScene (+ dispose()), HexBuilder, PiecesBuilder, Dice3D, Animations, OceanAndSky, TerrainMaterials
│       │   └── ui/                        # HudUI.js, ModalsUI.js (actualizados para mostrar ΔELO en victoria y salir al Hub)
│       └── connect4/
│           ├── adapter.js                 # Implementa mount / onState / unmount para Conecta 4
│           └── connect4.css               # Estilos del tablero 2D y animaciones de caída de fichas
└── tests/
    ├── test_board_topology.py             # Existentes de Catán (imports actualizados)
    ├── test_longest_road.py
    ├── test_rules_core.py
    ├── test_robber_and_dev.py
    ├── test_trading_and_win.py
    ├── test_bot_simulation.py
    ├── test_auth_and_db.py                # Nuevos: auth, sesiones, SQLite
    ├── test_elo.py                        # Nuevos: ELO 1v1, empates, 3-4 jugadores, K-factor, floor
    ├── test_connect4.py                   # Nuevos: reglas de Conecta 4, empate, bot, determinismo
    ├── test_event_sourcing.py             # Nuevos: log de acciones y rehidratación tras reinicio para Catán y Conecta 4
    ├── test_multiplayer_ws.py             # Actualizado: flujo autenticado, salas públicas/privadas, Ranked/Casual, failover, ELO
    └── test_e2e_browser.py                # Actualizado: Playwright Login → Catálogo → Catán 3D → Salir/Unmount → Conecta 4 → Leaderboard
```

---

## 7. Contrato `GamePlugin` (Backend y Frontend)

### 7.1 Contrato Backend (`server/core/plugin.py`)

Todo juego registrado en `GameRegistry` implementa `GamePlugin` (clase abstracta / Protocol):

- **`metadata() -> GameMetadata`**:
  - `id: str` (ej. `"catan"`, `"connect4"`)
  - `name: str` (ej. `"Catán 3D"`, `"Conecta 4"`)
  - `tagline: str`, `description: str`, `icon: str`, `accent_color: str`
  - `min_players: int`, `max_players: int`, `default_players: int`
  - `status: Literal["available", "coming_soon"]`
  - `bot_difficulties: list[tuple[str, str]]` (ej. `[("casual", "Casual"), ("tactical", "Táctico")]`)
  - `config_schema: list[ConfigField]` — lista declarativa de opciones configurables en sala de espera (`key`, `label`, `type="select"|"boolean"`, `options`, `default`). El Core valida automáticamente estas opciones y la UI `WaitingRoomUI` las renderiza dinámicamente sin código específico por juego.
- **`validate_config(config: dict[str, Any], max_players: int) -> dict[str, Any]`**: normaliza y valida la configuración específica del juego (lanza `ActionError` si es inválida).
- **`create_game(players: list[dict[str, Any]], config: dict[str, Any], seed: int) -> Any`**: instancia una partida **100 % determinista** a partir de `players` (`id`, `name`, `is_bot`, `bot_difficulty`, `connected`, `temp_bot_takeover`, `seat_index`), `config` y `seed`.
- **`execute_action(game: Any, player_id: str, action: dict[str, Any]) -> list[dict[str, Any]]`**: valida y aplica la acción de juego, devolviendo los eventos emitidos para animación/log. Lanza `ActionError` ante jugadas ilegales.
- **`get_player_view(game: Any, viewer_id: str | None) -> dict[str, Any]`**: serializa el estado **estrictamente filtrado** para `viewer_id` (sin revelar manos/secretos ajenos).
- **`get_initial_events(game: Any) -> list[dict[str, Any]]`**: eventos iniciales emitidos al crear la partida (`seq > 0`).
- **`sync_player_flags(game: Any, seats: list[dict[str, Any]]) -> None`**: sincroniza estados de conexión y relevo temporal de bot desde el Core hacia la instancia del juego.
- **`is_game_over(game: Any) -> bool`**: indica si la partida alcanzó estado terminal.
- **`get_rankings(game: Any) -> list[PlayerRanking]`**: llamado por el Core exactamente una vez cuando `is_game_over(game)` pasa a `True`. Devuelve para cada `player_id` su `rank` (1 = ganador; empates comparten `rank`) y `score` numérico informativo (ej. PV en Catán; `1`/`0`/`0.5` en Conecta 4).
- **`get_pending_bot_action(game: Any, is_ai_controlled: Callable[[str], tuple[bool, str]], bot_context: Any) -> tuple[str, dict[str, Any]] | None`**: determina si algún jugador controlado por IA (activo, descarte simultáneo o respuesta a oferta) debe actuar ahora y devuelve `(player_id, action_dict)`.
- **`get_fallback_bot_action(game: Any, player_id: str) -> dict[str, Any] | None`**: acción segura de respaldo si una acción de bot falla por cambio concurrente de estado (por defecto `None`; en Catán devuelve `{"type": "end_turn"}` en fase `MAIN`).
- **`get_scheduled_timeout(game: Any) -> ScheduledTimeout | None`** *(hook opcional, por defecto `None`)*: permite a un plugin declarar un temporizador automático vinculado al estado actual (por ejemplo, la expiración de 12 s de una oferta de comercio hecha por un bot en Catán), devolviendo `(timer_key, delay_sec, acting_player_id, action_dict)`. El Core gestiona la tarea `asyncio`, la pausa/reanuda al pausar la sala y registra su acción en `match_actions` si expira.
- **`create_bot_context(seed: int) -> Any`** *(opcional)*: crea un estado de bot por sala (ej. `CatanBot(seed=seed)` o `Connect4Bot(seed=seed)`).

### 7.2 Contrato Frontend (`static/platform/registry.js`)

Cada juego jugable registra una entrada en `FRONTEND_GAMES[gameId]` con un cargador dinámico (`() => import('/static/games/<game_id>/adapter.js')`) cuyo módulo exporta `createGameAdapter()`:

- **`mount(containerEl, context)`**: crea el DOM/Canvas del juego dentro de `containerEl`. `context` provee:
  - `gameId`, `roomCode`, `playerId`, `currentUser`
  - `sendAction(actionObj)` — envía acciones del juego al WS de la sala
  - `sendRoomControl(controlObj)` — controles del Core (`pause_room`, `resume_room`, `set_temp_bot`, `abandon_match`, `vote_abort`, `leave_room`, `rematch`)
  - `leaveMatch()` — abre confirmación con **"Salir temporalmente"** (mantiene la partida en curso y vuelve al Hub) y, si aplica (Solo/Casual o `GAME_OVER`), **"Abandonar partida"** / salir liberando asiento
  - `toast(message, isError)` — notificaciones globales del Shell
- **`onState(room, game, events, eloSummary)`**: recibe cada `state_snapshot` del Core. `eloSummary` (presente al finalizar una partida) contiene el cambio de ELO por jugador (`before`, `delta`, `after`, `is_ranked`) para que la pantalla de fin de partida del juego muestre los puntos ganados/perdidos.
- **`unmount()`**: detiene animaciones/`requestAnimationFrame`, elimina listeners globales (`window`/`document`), libera recursos GPU/WebGL (en Catán: `CatanScene.dispose()`) y vacía `containerEl`.

---

## 8. Esquema de Base de Datos SQLite (`data/platform.db`)

```sql
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    avatar_color TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE ratings (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id TEXT NOT NULL,
    elo REAL NOT NULL DEFAULT 1000.0,
    games_played INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    draws INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    peak_elo REAL NOT NULL DEFAULT 1000.0,
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, game_id)
);

CREATE TABLE matches (
    id TEXT PRIMARY KEY,                   -- UUID de la partida
    room_code TEXT NOT NULL,
    game_id TEXT NOT NULL,
    status TEXT NOT NULL,                  -- 'in_progress' | 'finished' | 'abandoned'
    is_ranked INTEGER NOT NULL,            -- 1 si 100% humana y ranked; 0 si casual/bots/relevo
    seed INTEGER NOT NULL,
    config_json TEXT NOT NULL,             -- Opciones validadas del plugin + max_players + default_bot_difficulty
    host_user_id INTEGER REFERENCES users(id),
    started_at REAL NOT NULL,
    last_activity_at REAL NOT NULL,
    finished_at REAL
);

CREATE TABLE match_players (
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    seat_index INTEGER NOT NULL,
    player_id TEXT NOT NULL,               -- 'p1', 'p2', ...
    user_id INTEGER REFERENCES users(id),  -- NULL si es bot permanente
    player_name TEXT NOT NULL,
    is_bot INTEGER NOT NULL DEFAULT 0,
    bot_difficulty TEXT NOT NULL DEFAULT 'tactical',
    temp_bot_active INTEGER NOT NULL DEFAULT 0,
    final_rank INTEGER,                    -- 1 = ganador, NULL hasta terminar
    final_score REAL,
    elo_before REAL,
    elo_after REAL,
    elo_delta REAL,
    PRIMARY KEY (match_id, seat_index)
);

CREATE TABLE match_actions (
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,                  -- 1, 2, 3...
    player_id TEXT NOT NULL,
    action_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (match_id, seq)
);
```

**Reglas de integridad y persistencia:**
- Al iniciar una partida (`start_game` o `mode="solo"` o `rematch`), el Core inserta en `matches` y `match_players` en una transacción antes de emitir el primer snapshot.
- Cada acción válida ejecutada por humano, bot o temporizador del plugin se inserta en `match_actions` y actualiza `matches.last_activity_at` dentro de la misma sección crítica de la sala (`room.lock`) inmediatamente tras validarla.
- Cuando se habilita o deshabilita `temp_bot_takeover` en un asiento (ya sea por `set_temp_bot` o por reconexión automática del humano), el Core actualiza `match_players.temp_bot_active` (`1` o `0`) en SQLite sin degradar todavía `matches.is_ranked`.
- Al detectarse `plugin.is_game_over(game)` por primera vez (`match.status == 'in_progress'`), una transacción atómica en SQLite evalúa `effective_ranked = (match.is_ranked == 1) and not any(seat.temp_bot_takeover for seat in human_seats)`: si algún humano nunca regresó y seguía relevado por bot al terminar, guarda `is_ranked = 0` y no toca el ELO; si `effective_ranked` es verdadero, calcula y guarda el nuevo ELO en `ratings` y `match_players`. En ambos casos marca `status = 'finished'` y guarda `final_rank`/`final_score` (la condición `status == 'in_progress'` garantiza idempotencia).
- Al ejecutarse `abandon_match` (en Solo/Casual), completarse unanimidad en `vote_abort` (en Ranked) o cumplirse el TTL de 30 minutos con todos los humanos desconectados (reaper en segundo plano o arranque tras reinicio), el Core marca `matches.status = 'abandoned'` con `finished_at` sin modificar `ratings` y libera la sala.
- Al reiniciar el servidor, `RoomManager.restore_active_matches()` marca primero como `abandoned` cualquier partida `in_progress` cuya `last_activity_at` supere el TTL de 30 min; luego carga las restantes, recrea la sala y la instancia `plugin.create_game(..., seed=match.seed)`, re-ejecuta en orden todas las filas de `match_actions` sin volver a escribir en BD, restaura `temp_bot_active` por asiento y deja los asientos humanos en `connected = False` esperando reconexión (y si un usuario entra al Home, el banner *"Partida en curso"* lo reconecta directamente).

---

## 9. Superficie de API REST y WebSockets del Core

### Autenticación y Usuario
- `POST /api/auth/register` — `{ username, password, display_name? }` → crea usuario, setea cookie `bg_session`, devuelve perfil.
- `POST /api/auth/login` — `{ username, password }` → valida credenciales, setea cookie `bg_session`, devuelve perfil.
- `POST /api/auth/logout` — revoca sesión en BD y borra cookie.
- `GET /api/auth/me` — devuelve usuario actual, sus ratings por juego y `active_room` (si tiene sala/partida activa).
- `GET /api/users/{username}/profile` — perfil público con ratings por juego y últimas 20 partidas finalizadas (incluyendo `elo_delta`).

### Catálogo, Salas y Leaderboard
- `GET /api/games` — lista de juegos registrados (metadatos, `config_schema`, `status`, conteo de salas públicas abiertas y jugadores activos; incluye tarjetas `"coming_soon"` declaradas en el registro).
- `GET /api/games/{game_id}/rooms` — lista de salas públicas abiertas (`visibility == "public"` y no iniciadas) con código, anfitrión, asientos ocupados/máximos, opciones del juego y badge Ranked/Casual.
- `GET /api/games/{game_id}/leaderboard?limit=50&offset=0` — ranking ordenado por `elo DESC, wins DESC, games_played DESC` (solo usuarios con al menos 1 partida Ranked en ese juego, además de la posición actual del usuario logueado).
- `GET /api/games/{game_id}/my-matches?limit=20&offset=0` — historial de partidas finalizadas o abandonadas del usuario autenticado para ese juego (incluyendo tanto Ranked con `elo_before`/`elo_delta`/`elo_after` como Casual/Solo con su etiqueta).
- `POST /api/games/{game_id}/rooms` — crea una sala autenticada (`mode`: `"solo"|"multiplayer"`, `visibility`: `"public"|"private"`, `ranked`: `bool`, `max_players`, `bot_difficulty`, `config`: `{...}`). Si el usuario está en una sala de espera sin iniciar, sale automáticamente de ella; si tiene una partida `in_progress`, responde `409 ACTIVE_MATCH_IN_PROGRESS`.
- `GET /api/rooms/{code}` — resumen público de la sala (usado también para enlaces directos de invitación).
- `POST /api/rooms/{code}/join` — une al usuario autenticado a un asiento libre (o devuelve su asiento existente si ya pertenece a la sala — reconexión multi-dispositivo). Aplica la misma regla de 1 sala activa por usuario (`409 ACTIVE_MATCH_IN_PROGRESS` si ya está en otra partida en curso).
- `GET /api/server-info` — devuelve `lan_ip` para construir enlaces compartibles en Wi-Fi local.

### WebSockets
- `WS /ws/lobby` (autenticado vía cookie `bg_session`): emite `{ type: "lobby_rooms", game_id, rooms }` cuando cambian salas públicas.
- `WS /ws/rooms/{code}` (autenticado vía cookie `bg_session`; verifica que `current_user.id` ocupe un asiento de esa sala):
  - Mensajes de control del Core: `configure_room`, `set_seat_bot`, `leave_room` (permitido en sala de espera y en `GAME_OVER`), `start_game`, `rematch` (reinicio inmediato en Solo; retorno a sala de espera en Multijugador), `pause_room`, `resume_room`, `set_temp_bot`, `abandon_match` (Solo o anfitrión en Casual), `vote_abort` (votación unánime de cancelación en Ranked).
  - Cualquier otro mensaje se enruta a `plugin.execute_action(game, player_id, data)`.
  - Respuestas del Core: `state_snapshot` (`{ type, game_id, room, game, events, elo_summary }`, donde `room` incluye `abort_votes` cuando aplica) y `error` (`{ type, code, message }`).

---

## 10. Detalles Específicos de los Dos Juegos

### 10.1 Adaptación de Catán 3D (`server/games/catan/` + `static/games/catan/`)
- **Backend (`CatanPlugin`):**
  - `id = "catan"`, `min_players = 3`, `max_players = 4`, `default_players = 4`.
  - `config_schema`: `board_mode` (`classic` / `random`) y `harbor_mode` (`classic` / `random`).
  - `get_rankings(game)`: el `winner_id` recibe `rank = 1`; los demás jugadores se ordenan por `(total_vp DESC, edificios_en_tablero DESC, total_recursos DESC)` compartiendo `rank` ante empate exacto; `score = total_vp`.
  - `get_scheduled_timeout(game)`: si `active_trade_offer` es una oferta de bot vigente, devuelve temporizador de `12s` apuntando a `{"type": "cancel_trade", "reason": "timeout"}`.
  - `get_pending_bot_action(...)`: encapsula las 3 prioridades exactas actuales (descarte simultáneo por 7 → respuesta a oferta de comercio humana → acción del jugador activo con fallback `end_turn`).
  - **Nota de compatibilidad:** se conserva `GET /api/games/catan/preview-board` por si se desea previsualizar un tablero clásico, y todos los tests unitarios de reglas de Catán se mantienen intactos.
- **Frontend (`static/games/catan/adapter.js`):**
  - Monta el árbol HTML de Catán (`#canvas-wrap`, `#hud-root`, `#modal-root`) dentro del contenedor del Shell.
  - Añade `CatanScene.dispose()` para detener el loop `requestAnimationFrame`, desregistrar listeners `resize`/`pointer*`, desmontar `OrbitControls`, `EffectComposer`, `WebGLRenderer`, geometrías y materiales sin dejar fugas de memoria.
  - En `ModalsUI.openVictory(...)`, si viene `eloSummary`, muestra la tabla de cambios de ELO (`1000 → 1018 (+18)`) o el indicador *"Partida Casual (sin cambio de ELO)"*.

### 10.2 Juego de Referencia: Conecta 4 (`server/games/connect4/` + `static/games/connect4/`)
- **Backend (`Connect4Plugin`):**
  - `id = "connect4"`, `min_players = 2`, `max_players = 2`, `default_players = 2`.
  - `config_schema`: `board_size` (`"classic"` 7×6 / `"wide"` 9×6) y `first_player` (`"random"` / `"host"`).
  - Reglas deterministas: acciones `drop_disc(column)` y `resign()`. Detecta 4 en línea (horizontal, vertical, ambas diagonales) devolviendo `winning_cells` para resaltado visual, y empate cuando el tablero se llena sin ganador (`rank = 1` para ambos jugadores, `score = 0.5`).
  - Bot IA (`Connect4Bot`):
    - `casual`: gana en 1 si puede, bloquea amenaza inmediata con probabilidad moderada y elige columnas válidas con sesgo al centro usando `random.Random(seed)`.
    - `tactical`: minimax con poda alfa-beta (profundidad 5 en 7×6, profundidad 4 en 9×6) priorizando columna central y líneas abiertas de 2 y 3 fichas.
- **Frontend (`static/games/connect4/adapter.js`):**
  - Tablero interactivo limpio en HTML/CSS con estilo artesanal oscuro/dorado coherente con la plataforma (fichas carmesí y ámbar/oro, vista previa en columna al pasar el ratón/tocar, animación de caída, resaltado de las 4 fichas ganadoras, indicador de turno, botón Rendirse, controles de pausa/relevo del anfitrión y resumen final con ΔELO y botón Revancha / Volver al Hub).

---

## 11. Guía de Extensibilidad en `README.md`

El `README.md` incluirá una sección dedicada **"Cómo añadir un nuevo juego a la plataforma"** con pasos concretos y lista de verificación:
1. Crear `server/games/<nuevo_juego>/` implementando `GamePlugin` (reglas deterministas con `seed`, `config_schema`, `get_player_view` sin filtrar secretos, `get_rankings`, bot opcional y `get_scheduled_timeout` si aplica).
2. Registrar la instancia del plugin en `server/main.py` (`registry.register(...)`).
3. Crear `static/games/<nuevo_juego>/adapter.js` implementando `mount / onState / unmount` y registrarlo en `static/platform/registry.js`.
4. Añadir pruebas unitarias de reglas, determinismo (replay con `seed` + acciones), vistas privadas y bot.
5. **Consideraciones obligatorias:** prohibición de `random` global o `time.time()` dentro del motor para preservar Event Sourcing, manejo de empates en `get_rankings`, limpieza en `unmount()`, y degradación automática a Casual si participan bots.

---

## 12. Qué Queda a Criterio del Implementador

- Detalles exactos de estilos CSS (espaciados, tipografías, paleta exacta de badges Ranked/Casual y tarjetas de *"Próximamente"* — manteniendo la coherencia visual oscura/dorada existente).
- Organización interna de los helpers de repositorio SQLite y la estructura exacta de respuestas JSON de error (manteniendo el patrón `{ detail: { code, message } }` en REST y `{ type: "error", code, message }` en WS).
- Generación de códigos de sala por juego (por ejemplo prefijo corto por juego o código general tipo `MESA-XXXX` siempre único en el `RoomManager`).
- Estrategia exacta de ordenación/filtrado visual en el listado de salas públicas y paginación del leaderboard.
- Detalles internos de la función de evaluación heurística del bot táctico de Conecta 4 siempre que responda en `< 100 ms` por jugada y juegue de forma competitiva.
