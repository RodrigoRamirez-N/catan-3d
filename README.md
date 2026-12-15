# Mesa de Juegos — Plataforma Multijugador

Plataforma web multijugador en tiempo real construida con **FastAPI**, **WebSockets**, **SQLite** y una SPA en JavaScript modular (`ES Modules`). Aloja múltiples juegos de mesa bajo una arquitectura desacoplada por plugins (*backend*) y adaptadores (*frontend*), con cuentas persistentes, salas públicas en vivo, partidas Solo vs IA, clasificación **ELO independiente por juego** y recuperación de partidas por *Event Sourcing*.

---

## Juegos incluidos y catálogo

- **Catán 3D (`catan`)**: Edición base oficial para **3–4 jugadores** sobre un diorama 3D interactivo en WebGL (`Three.js`).
  - Isla de 19 hexágonos (tablero clásico o aleatorio equilibrado sin `6` y `8` adyacentes), 54 vértices, 72 aristas y 9 puertos (`4 × 3:1` y `5 × 2:1`).
  - Despliegue inicial ida y vuelta, banca con regla oficial de escasez, regla del `7` (descarte y Ladrón), 25 cartas de desarrollo, comercio marítimo y P2P con contraoferta de 1 paso, Ruta Comercial más Larga, Gran Ejército de Caballería y victoria a 10 PV.
  - Terrenos 3D animados, shader GLSL de océano, dados 3D físicos, postprocesado `UnrealBloomPass` y audio procedural (Web Audio).
- **Conecta 4 (`connect4`)**: Duelo táctico por turnos para **2 jugadores** en tablero clásico (`7×6`) o amplio (`9×6`), con selección de primer turno (`random` o `host`), detección de 4 en línea (horizontal, vertical y diagonal), rendición y bot IA (`Casual` / `Táctico`) con búsqueda alfa-beta.
- **Próximamente en el catálogo**: Tarjetas informativas configurables (`Ajedrez` y `Carcassonne`) registradas con estado `coming_soon`.

---

## Características principales de la plataforma

- **Cuentas de usuario y sesiones persistentes (`server/core/auth.py`, `server/core/db.py`)**:
  - Registro e inicio de sesión con contraseñas cifradas mediante `scrypt` y cookie `HttpOnly` (`bg_session`, vigencia de 30 días, token almacenado como hash SHA-256).
  - Perfil público/propio (`/profile`) con estadísticas ELO por juego e historial reciente unificado.
- **Salas públicas en vivo, privadas y Solo vs IA (`server/core/rooms.py`, `static/platform/ui/`)**:
  - **Lobby en vivo (`/ws/lobby`)**: las salas públicas abiertas se actualizan en tiempo real sin recargar la página.
  - **Invitaciones por enlace/código**: las salas privadas y públicas generan un código con prefijo de juego (p. ej. `ISLA-XXXX`, `C4-XXXX`) y URL directa `/?room=CODE` usando la IP de red local detectada en `/api/server-info` (con redirección automática a la sala de espera tras registrarse o iniciar sesión).
  - **Regla de 1 partida activa por usuario (`ACTIVE_MATCH_IN_PROGRESS`)**: un jugador en partida activa puede **salir temporalmente** al Hub/Catálogo y retomarla desde el banner superior, pero no puede crear ni unirse a otra sala hasta retomarla o abandonarla/cancelarla.
- **Sistema ELO independiente por juego (`server/core/elo.py`)**:
  - Ranking aislado por `(user_id, game_id)` con puntuación inicial `1000.0`, mínimo `100.0` y cálculo *pairwise* generalizado para `2..N` jugadores (`K = 32` en las primeras `< 30` partidas Ranked y `K = 20` a partir de `30`).
  - Solo las partidas **Ranked multijugador entre humanos (sin bots permanentes ni relevo temporal por bot)** modifican el ELO y aparecen en el **Leaderboard**.
  - Las partidas Ranked en curso solo pueden cancelarse por votación unánime de los jugadores humanos (`vote_abort`); las partidas Casual o Solo permiten abandono directo (`abandon_match`).
- **Event Sourcing y recuperación ante reinicios (`RoomManager.restore_active_matches`)**:
  - Cada partida persiste en SQLite (`matches`, `match_players`, `match_actions`) su semilla `seed`, configuración y cada acción ejecutada en orden secuencial `seq`.
  - Al reiniciar el servidor, las partidas inactivas más allá de `inactivity_ttl_sec` (30 minutos por defecto) se marcan como abandonadas y las partidas activas restantes se reconstruyen exactamente reproduciendo sus acciones con el mismo `seed`.

---

## Cómo ejecutar

Desde la raíz del proyecto (`d:\dev_work\catan-3d`):

```powershell
.\.venv\Scripts\python.exe run.py
```

El lanzador imprimirá las direcciones disponibles:
- **Local:** `http://localhost:8000`
- **Red Wi-Fi (LAN):** `http://<TU_IP_LOCAL>:8000`

### Variables de entorno y base de datos

- `PLATFORM_HOST` (respaldo: `CATAN_HOST`): interfaz de escucha (por defecto `0.0.0.0`).
- `PLATFORM_PORT` (respaldo: `CATAN_PORT`): puerto HTTP/WebSocket (por defecto `8000`).
- **Base de datos SQLite**: por defecto `create_app()` utiliza `data/platform.db` (relativa a la raíz del repositorio; se crea automáticamente junto con sus tablas al arrancar).

---

## Ejecutar pruebas

Para correr toda la suite (reglas de juego, contrato de plugins, Auth/DB, ELO, Event Sourcing, WebSockets, shell estático y E2E en navegador real con Playwright):

```powershell
.\.venv\Scripts\pytest.exe tests/ -v
```

Para ejecutar únicamente las pruebas E2E de navegador (Playwright + WebGL):

```powershell
.\.venv\Scripts\pytest.exe tests/test_e2e_browser.py -v
```

---

## Arquitectura del proyecto

```text
catan-3d/
├── run.py                          # Lanzador único (localhost + URL LAN Wi-Fi)
├── server/
│   ├── main.py                     # Ensamblado FastAPI, registro de plugins y rutas SPA
│   ├── core/
│   │   ├── models.py               # ActionError, ConfigField, GameMetadata, PlayerRanking, ScheduledTimeout
│   │   ├── plugin.py               # Contrato abstracto GamePlugin, GameRegistry y validador de config
│   │   ├── db.py                   # Capa SQLite (users, sessions, ratings, matches, match_players, match_actions)
│   │   ├── auth.py                 # Hashing scrypt y cookies HttpOnly (bg_session)
│   │   ├── elo.py                  # Motor ELO pairwise 2..N jugadores
│   │   ├── rooms.py                # RoomManager (salas, bots, timers, reconexión, Event Sourcing)
│   │   └── routes.py               # Endpoints REST (/api/...) y WebSockets (/ws/lobby, /ws/rooms/{code})
│   └── games/
│       ├── catan/                  # Plugin oficial de Catán 3D (engine/ + ai/ + plugin.py)
│       └── connect4/               # Plugin de referencia Conecta 4 (engine.py, bot.py, plugin.py)
├── static/
│   ├── index.html                  # Shell HTML único (#platform-root, #game-mount, #toast-root)
│   ├── css/                        # styles.css (tema/Catán) y platform.css (shell plataforma)
│   ├── platform/
│   │   ├── app.js                  # PlatformApp: router SPA, WebSockets y ciclo mount/onState/unmount
│   │   ├── api.js                  # Cliente REST
│   │   ├── registry.js             # FRONTEND_GAMES + loadGameAdapter(gameId)
│   │   ├── roomClient.js           # LobbyClient y RoomClient
│   │   └── ui/                     # AuthUI, CatalogUI, GameHubUI, WaitingRoomUI, ProfileUI, shared
│   └── games/
│       ├── catan/                  # Adaptador WebGL Three.js, HUD y modales de Catán 3D
│       └── connect4/               # Adaptador 2D de referencia (adapter.js + connect4.css)
└── tests/                          # Suite completa pytest + Playwright E2E
```

---

## Cómo añadir un nuevo juego a la plataforma

El diseño desacoplado permite agregar un juego nuevo sin tocar `server/core/` ni los componentes UI de `static/platform/ui/`. Toma `server/games/connect4/` y `static/games/connect4/` como plantilla de referencia mínima.

### Paso 1: Crear el motor de reglas en `server/games/<id>/engine.py`

Implementa la máquina de estados del juego como una clase autocontenida (por ejemplo `MiJuegoGame`) siguiendo estas reglas estrictas:

1. **Determinismo al 100 % para Event Sourcing**:
   - Recibe `seed: int | None` en el constructor y crea una instancia local `self.rng = random.Random(seed)`.
   - **Nunca** uses las funciones globales de `random` (`random.choice`, `random.shuffle`, etc.), **ni** `time.time()`, `datetime.now()` o `uuid.uuid4()` para decidir tiradas, orden de turnos, cartas o desempates. Toda fuente de aleatoriedad debe derivar exclusivamente de `self.rng` o de los datos explícitos de la acción.
   - Durante la recuperación tras un reinicio (`RoomManager.restore_active_matches`), la plataforma vuelve a llamar a `create_game(players, config, seed=seed)` y re-ejecuta una por una todas las acciones almacenadas en `match_actions`. Si existe cualquier fuente no determinista, el estado recuperado divergerá.
2. **Validación con `ActionError`**:
   - Ante jugadas ilegales, turno incorrecto o parámetros inválidos, lanza `ActionError(code, message, extra=...)` de `server/core/models.py`. `RoomManager` no registrará la acción fallida en SQLite y enviará el error únicamente al socket infractor.
3. **Emisión secuencial de eventos**:
   - Registra eventos de dominio con `seq` incremental (`pop_events_since(0)` para eventos iniciales; `execute_action(...)` devuelve la lista de eventos generados por esa acción).
4. **Redacción estricta de estado privado (`get_player_view(viewer_id)`)**:
   - `RoomManager._send_snapshot()` invoca `plugin.get_player_view(room.game, player_id)` de forma individual para cada jugador conectado.
   - Todo lo que vaya en campos públicos (`players`, `board`, etc.) es visible para todos. Cualquier información secreta (mano de cartas, cartas ocultas, jugadas legales calculadas para ese jugador) debe incluirse **únicamente** dentro de `private_self` cuando `viewer_id` coincide con ese jugador (y `private_self: None` cuando `viewer_id is None`).
   - `get_player_view` no debe mutar el estado ni avanzar el RNG.

### Paso 2: Implementar IA y despachador en `server/games/<id>/bot.py`

1. Expón una función `execute_action(game, player_id, action) -> list[dict[str, Any]]` que valide `action["type"]` y delegue en los métodos del motor.
2. Implementa una clase bot (p. ej. `MiJuegoBot(seed=seed)`) con su propio `random.Random(seed)` para desempatar jugadas y respetar las dificultades declaradas en `GameMetadata.bot_difficulties`.

### Paso 3: Implementar `GamePlugin` en `server/games/<id>/plugin.py`

Crea una subclase de `GamePlugin` (`server/core/plugin.py`) e implementa todos los métodos requeridos y los opcionales que necesites:

```python
from server.core.models import (
    ActionError,
    ConfigField,
    ConfigOption,
    GameMetadata,
    PlayerRanking,
    ScheduledTimeout,
)
from server.core.plugin import GamePlugin, validate_config_against_schema
```

#### Métodos obligatorios (`@abstractmethod`)

1. **`metadata(self) -> GameMetadata`**:
   - Define `id` (slug en minúsculas, debe coincidir con `static/games/<id>/`), `name`, `tagline`, `description`, `icon`, `accent_color`, `min_players`, `max_players`, `default_players`, `status="available"`, `bot_difficulties` (lista de pares `(valor, etiqueta)`), `config_schema` (lista de `ConfigField` de tipo `"select"` o `"boolean"`) y `code_prefix` (prefijo de código de sala, p. ej. `"C4"`).
   - `GameHubUI` y `WaitingRoomUI` renderizan automáticamente los controles de configuración a partir de `config_schema`.
2. **`validate_config(self, config: dict[str, Any], max_players: int) -> dict[str, Any]`**:
   - Valida que `max_players` cumpla las restricciones específicas del juego (p. ej. `not isinstance(max_players, bool)` y rango permitido) y normaliza `config` llamando a `validate_config_against_schema(self._metadata.config_schema, config)`.
3. **`create_game(self, players: list[dict[str, Any]], config: dict[str, Any], seed: int | None = None) -> Any`**:
   - Construye e inicializa el estado determinista usando `players`, `config` normalizado y `seed`. Cada elemento de `players` incluye `id`, `name`, `is_bot`, `bot_difficulty`, `connected`, `temp_bot_takeover` y `seat_index`.
4. **`execute_action(self, game: Any, player_id: str, action: dict[str, Any]) -> list[dict[str, Any]]`**:
   - Ejecuta la acción de `player_id` y retorna la lista de diccionarios de eventos producidos.
5. **`get_player_view(self, game: Any, viewer_id: str | None) -> dict[str, Any]`**:
   - Retorna el snapshot JSON serializable y estrictamente redactado para `viewer_id`.
6. **`get_initial_events(self, game: Any) -> list[dict[str, Any]]`**:
   - Retorna los eventos iniciales generados durante `create_game` (p. ej. `game.pop_events_since(0)`).
7. **`sync_player_flags(self, game: Any, seats: list[Any]) -> None`**:
   - Copia `connected` y `temp_bot_takeover` desde los asientos de `Room` hacia los jugadores del motor cuando alguien se conecta, desconecta o entra en relevo temporal por bot (recuerda tratar a los bots permanentes `is_bot=True` siempre como `connected=True`, como en `Connect4Plugin.sync_player_flags`).
8. **`is_game_over(self, game: Any) -> bool`**:
   - Devuelve `True` cuando la partida alcanzó un estado terminal.
9. **`get_rankings(self, game: Any) -> list[PlayerRanking]`**:
   - Devuelve una lista de `PlayerRanking(player_id=..., rank=..., score=...)` para todos los jugadores.
   - **Reglas de desempate y ELO**: `rank` empieza en `1`. Si dos o más jugadores empatan en todos los criterios de desempate, **deben compartir exactamente el mismo `rank`** (en empate a 2 jugadores ambos tienen `rank=1, score=0.5`; en juegos de `N` jugadores, el siguiente jugador no empatado salta al puesto `1 + índice`, p. ej. `1, 2, 2, 4`, tal como hace `CatanPlugin.get_rankings`). `compute_elo_updates()` usa el orden relativo de `rank` por pares para calcular los deltas.
10. **`get_pending_bot_action(self, game: Any, is_ai_controlled: Callable[[str], tuple[bool, str]], bot_context: Any) -> tuple[str, dict[str, Any]] | None`**:
    - Consulta `is_ai_controlled(player_id) -> (es_ia, dificultad)` para decidir qué jugador controlado por IA (sea un bot permanente `is_bot` o un humano con relevo temporal `temp_bot_takeover`) debe actuar ahora, y devuelve `(player_id, action)` o `None`.
    - **Importante sobre `temp_bot_takeover` y Ranked/Casual**: si el anfitrión activa el relevo temporal por IA para un jugador desconectado (>60 s por defecto), el motor de bots controla su asiento vía `is_ai_controlled`. En partidas **Casual**, esto permite continuar sin bloquear la mesa hasta que el humano vuelva; en partidas **Ranked**, activar `temp_bot_takeover` desactiva automáticamente la actualización de ELO al terminar (`effective_ranked = False` en `RoomManager._finalize_game_if_needed`).

#### Métodos opcionales (sobreescribir según necesidad)

- **`get_fallback_bot_action(self, game: Any, player_id: str) -> dict[str, Any] | None`**:
  - Acción segura de emergencia si la acción devuelta por `get_pending_bot_action` lanza `ActionError` (p. ej. `{"type": "end_turn"}` en fase `MAIN` o soltar en la primera columna legal).
- **`get_scheduled_timeout(self, game: Any) -> ScheduledTimeout | None`**:
  - Útil para estados con tiempo límite gestionados en servidor (como el cierre automático de ofertas de intercambio de bots en Catán). Si la partida espera un temporizador en el estado actual, devuelve `ScheduledTimeout(timer_key=..., delay_sec=..., acting_player_id=..., action=...)`.
  - `RoomManager` programa la tarea asíncrona evitando duplicados por `timer_key`, la congela automáticamente en `pause_room`, la reanuda con el tiempo restante en `resume_room` y persiste la acción resultante en `match_actions` para mantener intacto el *Event Sourcing*.
- **`create_bot_context(self, seed: int | None = None) -> Any`**:
  - Crea una instancia de bot por sala inicializada con `seed`.

### Paso 4: Registrar el plugin en `server/main.py`

Dentro de `create_app(...)` en `server/main.py`:

```python
from server.games.<id>.plugin import MiJuegoPlugin
...
registry.register(MiJuegoPlugin())
```

> **Nota:** Si el juego estaba incluido previamente en `_coming_soon_entries()`, elimínalo de esa tupla para evitar colisiones de `id` en `GameRegistry`.

### Paso 5: Crear el adaptador *frontend* en `static/games/<id>/adapter.js`

1. **Registrar el módulo en `static/platform/registry.js`**:
   Añade la entrada explícita en `FRONTEND_GAMES`:
   ```js
   export const FRONTEND_GAMES = {
     catan: () => import('/static/games/catan/adapter.js'),
     connect4: () => import('/static/games/connect4/adapter.js'),
     <id>: () => import('/static/games/<id>/adapter.js'),
   };
   ```
   Si utilizas una hoja de estilos propia (`static/games/<id>/<id>.css`), enlázala en `static/index.html` o cárgala de forma idempotente en `mount()` (véase `ensureStylesheetLoaded()` en `static/games/connect4/adapter.js`).

2. **Implementar el contrato de adaptador (`createGameAdapter`)**:
   Tu módulo `static/games/<id>/adapter.js` debe exportar `export function createGameAdapter()`, devolviendo un objeto con tres métodos:
   - **`mount(containerEl, context)`**: inicializa el DOM dentro de `containerEl` (`#game-mount`). El parámetro `context` expone:
     - `gameId`, `roomCode`, `playerId`, `currentUser`
     - `sendAction(actionObj)`: envía acciones del juego al plugin
     - `sendRoomControl(controlObj)`: envía controles de sala (`pause_room`, `resume_room`, `set_temp_bot`, `rematch`, `leave_room`, `abandon_match`, `vote_abort`)
     - `leaveMatch()`: abandona la vista temporalmente conservando la partida activa para retomarla después
     - `toast(message, isError)`
   - **`onState(room, gameState, events, eloSummary)`**: sincroniza UI/canvas en cada `state_snapshot`. Debe contemplar:
     - Reinicio limpio si llega un evento `game_started` o cambia de `GAME_OVER` a un nuevo inicio (`rematch` en modo Solo).
     - Estado `room.paused` y `room.abort_votes` (para partidas Ranked multijugador).
     - Pantalla final cuando `gameState.phase === 'GAME_OVER'` (o equivalente) mostrando `eloSummary` si `eloSummary?.is_ranked` es `true`, más los botones `Volver al Hub` (`sendRoomControl({ type: 'leave_room' })`) y `Revancha` (`sendRoomControl({ type: 'rematch' })` solo para `room.host_id === playerId`).
   - **`unmount()`**: limpieza obligatoria e idempotente al salir de la partida o cambiar de juego:
     - Cancelar `requestAnimationFrame`, `setTimeout` y `setInterval`.
     - Eliminar **todos** los listeners globales en `window` o `document` (teclado, `resize`, etc.).
     - Si el juego crea un contexto WebGL / `Three.js`, liberar explícitamente `EffectComposer`, `OrbitControls`, geometrías, materiales, texturas y llamar a `renderer.dispose()` (véase `static/games/catan/scene/CatanScene.js`).
     - Vaciar `containerEl.innerHTML = ''` y soltar referencias internas.

3. **Seguridad y desacoplamiento del shell**:
   - **Prevención de XSS**: escapa siempre nombres de jugadores, códigos y cualquier texto dinámico con una función `esc(...)` antes de insertarlo en `innerHTML` (y valida colores hexadecimales con `safeColor(...)`), o usa `textContent`.
   - **Shell agnóstico**: no añadas lógica condicional específica del juego (`if (gameId === ...)`) en `static/platform/` ni en `server/core/`. La suite `tests/test_static_shell.py` verifica que el shell permanezca libre de referencias a juegos concretos.

### Paso 6: Lista de verificación de pruebas

Antes de dar por integrado el nuevo juego, añade y ejecuta pruebas que cubran:

- [ ] **Motor y contrato (`tests/test_<id>.py`)**: acciones legales e ilegales (`ActionError`), victoria/empate/rendición, `validate_config`, `is_game_over` y `get_rankings` (incluyendo empates con el mismo `rank`).
- [ ] **Privacidad (`get_player_view`)**: comprobar que `viewer_id` solo ve su propia información privada en `private_self`, sin filtraciones hacia rivales ni hacia espectadores (`viewer_id=None`).
- [ ] **Determinismo y recuperación (*Event Sourcing*)**: ejecutar una partida parcial, reiniciar `RoomManager` sobre la misma BD SQLite, invocar `restore_active_matches()` y verificar que `get_player_view` es idéntico antes y después del reinicio.
- [ ] **Bots, Ranked, ELO y `vote_abort`**: validar partida Solo completa con bots, partida Ranked multijugador hasta actualizar ELO, efecto de `temp_bot_takeover` en Ranked vs Casual y cancelación unánime con `vote_abort`.
- [ ] **Shell estático (`tests/test_static_shell.py`)**: confirmar que todos los assets del nuevo juego responden `200 OK`, que `adapter.js` exporta `createGameAdapter` con `mount`/`onState`/`unmount` y que `static/platform/` no contiene ramas específicas.
- [ ] **E2E en navegador (`tests/test_e2e_browser.py`)**: probar el flujo completo (registro/lobby, partida, `unmount()` y cambio de juego ida y vuelta con `console_errors == []` y `page_errors == []`).
