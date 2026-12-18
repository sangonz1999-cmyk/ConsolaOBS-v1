# MAPA.md — PACK_CLAUDE

Paquete autocontenido para que otra IA pueda trabajar las Tareas 1–3 sin salir de esta carpeta.
Es un **snapshot del árbol de trabajo actual** del repo (`D:\Documentos\ConsolaOBS-v1`): el código está copiado tal cual; los archivos de `config/` y los logs están **sanitizados** (password / api_key / claves → `XXX`).

Para ejecutar: `cd PACK_CLAUDE` y `python -m pytest tests` (necesita `obsws-python`, `Pillow` y, en Windows, pywin32 para DPAPI; las pruebas usan temporales y no tocan la config real).

---

## 1. Problema 1 — "Escenas permitidas" no se autodetecta

| Archivo | Qué hace / funciones que tocan el tema |
|---|---|
| `consola_obs/estado.py` | `escenas_permitidas` (dict `{colección: set(escenas)}`) y `_permitidas_legacy`. Estado global que leen todos. |
| `consola_obs/app.py` | Al iniciar, convierte el formato viejo (lista plana) a dict por colección (líneas ~187–199). Punto donde se puede disparar la autodetección al conectar. |
| `consola_obs/constantes.py` | `NOMBRE_FUENTE_EFECTOS = "Soundboard_Efectos"`, `NOMBRE_FUENTE_MUSICA = "Musica"`; son los nombres a buscar en las escenas. |
| `consola_obs/obs/cliente.py` | Capa obs-websocket. Helpers ya existentes: `_lista_de`, `_nombres_escenas_conocidas`, `_es_item_grupo`, `_es_item_escena`, `_listar_items_contenedor`, y **`expandir_escena_a_fuentes`** (recorre escenas anidadas y grupos devolviendo `activos, orden`). Lógica actual: `_permitidas_actuales`, `es_escena_permitida`, `asegurar_todo_en_escena`, `asegurar_principales_en_permitidas`. |
| `consola_obs/ui/tarjeta_fuente.py` | Dueño de la UI y la persistencia: `_guardar_permitidas`, `_migrar_permitidas_legacy`, `_abrir_permitidas`, `_cargar_permitidas_en_hilo`, `_alternar_permitida`, `_mostrar_dialogo_permitidas`. Ahí va el botón de **re-detectar**. |
| `consola_obs/audio/musica.py` | Lee `_es_escena_permitida` antes de inyectar música (avisa "no se inyecta en escena no permitida"). |
| `consola_obs/audio/reproduccion.py` | Dispara efectos; respeta la lista blanca al decidir en qué escenas suena el pad. |
| `consola_obs/configuracion.py` | `guardar_config_interfaz` / `cargar_config_interfaz`: persistencia de `escenas_permitidas`. |
| `consola_obs/obs/eventos.py` | `_valor`: tolera respuestas dict/objeto y los dos nombres de campo de obs-websocket (`sceneName`/`scene_name`, `sourceName`/`source_name`). |
| `tests/test_cliente_obs.py`, `tests/test_modelo.py` | Pruebas del wrapper OBS y de la capa pura; se amplían con la detección. |

**Causa a confirmar:** no existe ninguna función que recorra las escenas buscando esos nombres de fuente; la lista sólo se inicializa desde config y se tilda a mano. La detección debe **agregar** (nunca quitar lo marcado por el usuario), ignorar mayúsculas/espacios/acentos y mirar escenas anidadas/grupos con `expandir_escena_a_fuentes`.

---

## 2. Problema 2 — la ruta autodetectada al vincular no es la real

| Archivo | Qué hace / funciones que tocan el tema |
|---|---|
| `consola_obs/audio/rutas_obs.py` | **Centro del problema.** `base_obs`, `obs_en_otra_pc`, `_es_ruta_absoluta_obs`, `_base_valida_para_obs`, `_leer_archivo_actual` (lee `local_file` real del input de OBS), `_aprender_base_de`, `intentar_aprender_base`, `_canonica_base`, `_igual_base`, **`adoptar_base_desde_sync`** (adopta `root` de `/info`), `resolver_para_obs`, `ruta_para_enviar`, `reintentar_si_no_arranca`. |
| `consola_obs/sync/motor.py` | `Cliente.info()` trae `/info`; `planificar()` guarda `raiz_remota` en `ctx`; `ejecutar()` llama a `adoptar_base_desde_sync`. Aquí se agrega la verificación con un archivo de `/files` y el diagnóstico. |
| `consola_obs/sync/configuracion.py` | Config de sync (IP, puerto, clave, carpeta local). La clave está cifrada en la config real (`XXX` en el paquete). |
| `consola_obs/sync/servidor.py` | Servidor embebido viejo (protocolo compatible con `/info`); se mantiene por compatibilidad. **No es el que corre en el OBS.** |
| `consola_obs/sync/descubrir.py` | `buscar_pcs` (DISCOVER/HELLO por UDP 4457, multi-NIC) y `_pares_broadcast`. |
| `consola_obs/sync/ui.py` | Botones de BUSCAR PCS / VINCULAR / SINCRONIZAR; al terminar refleja la Carpeta OBS detectada. |
| `obs_sync_panel.lua` | Lua de OBS. `resolver_assets()` prueba `assets`, `..\assets`, `..\..\assets` y propiedad manual; decide el `--dir` con el que se lanza el servidor. |
| `sync_server_mini.py` | Servidor real del OBS. `/info` devuelve `root = abspath(estado.raiz)`; `/files` devuelve la lista con `name/size/mtime/sha256`. Aquí se puede sumar un campo con un archivo de ejemplo y su ruta absoluta. |
| `panel.html` | Panel aprobado (idéntico al `PANEL_HTML` embebido en `sync_server_mini.py`). Para el problema 3. |
| `consola_obs/ui/cabecera.py` | `_fila_menu`, `_entrada_menu`, `_ayuda_menu`: construyen el campo "Carpeta OBS" en Ajustes → Conexión. |
| `consola_obs/ui/propiedades.py` | Ventana de Propiedades de la fuente de OBS (donde se ve el `local_file` que la consola mandó). |
| `consola_obs/rutas.py` | `CARPETA_ASSETS`, `CARPETA_MUSICA`, `CARPETA_SONDIDOS`, `CARPETA_IMAGENES`: relativización local. |
| `consola_obs/red.py` | `log_conexion`, `obtener_todas_ips_locales`, mensajes de ayuda de red; escribe `config/conexion.log`. |
| `config/config_interfaz_real.json` | **Ejemplo real** de la PC de pruebas: `"carpeta_base_obs": "C:/Users/ST3/Downloads/OBS/assets"` (ruta mala adoptada). Contraseñas/claves en `XXX`. |
| `config/conexion.log` | Log real con la evidencia: `Sync: raíz remota C:\Users\ST3\Downloads\OBS\assets` y `BASE_OBS detectada sola por sync`. |
| `config/sync_server.log` | Log del mini servidor (arranque, `--dir`, panel, discovery). |

**Causa a confirmar:** `/info` reportó la raíz de una copia vieja de OBS (`C:\Users\ST3\Downloads\OBS\assets`) y `adoptar_base_desde_sync` la guardó sin verificar que existiera ahí un archivo conocido ni compararla con el `local_file` real que ya tenía la fuente de OBS. El diagnóstico debe mostrar, para UN sonido: (a) `resolver_para_obs(ruta_local)`, (b) `root` de `/info`, (c) ruta real (de `local_file` o del archivo de ejemplo del servidor), en `config/diagnostico_rutas.txt`.

---

## 3. Problema 3 — el panel web muestra estados no verdaderos

| Archivo | Qué hace / funciones que tocan el tema |
|---|---|
| `sync_server_mini.py` | `Estado` (`vinculada`, `ultimo_peer`, `peer_ip`, `ventana_restante`, `sincronizado`, `estado_vinculo`, `instantanea`), `ACTIVIDAD_SEG = 600`, `_autorizado` (marca actividad con cualquier pedido con clave), `_intentar_vinculo`, `iniciar_discovery`, handlers `do_GET` (`/panel`, `/api/state`, `/info`) y `do_POST` (`/api/ui/sync`, `/api/ui/pair`, `/api/ui/stop`), `PANEL_HTML`, `server_version = "ConsolaOBS-SyncMini/2.0"`. |
| `panel.html` | Fuente del HTML aprobado; los 3 botones y el JS `tick()` que hoy decide `Sincronizado ✓` / `Vinculado ✓`. |
| `obs_sync_panel.lua` | Lanza el mini servidor y escribe `sync.stop` / `sync.pair`; show window, puerto, `--dir`. |
| `consola_obs/sync/servidor.py` | Servidor embebido viejo, **no usar**: otro protocolo. Sirve para comparar la firma `Server`. |
| `consola_obs/sync/ui.py` | Lado Consola: el "Sincronizar" real ocurre acá, no en el panel. |
| `config/sync_server.log` | Para confirmar qué servidor corrió y con qué `--dir`. |

**Causa a confirmar:** `estado_vinculo()` devuelve `paired` si hubo PAIR en la sesión **o** si `sincronizado()` (actividad de API en los últimos 10 min) es true; y `do_POST /api/ui/sync` sólo recuenta archivos pero el JS lo pinta como "Sincronizado ✓". El servidor es pasivo: nunca sincroniza solo. Hay que separar *ventana abierta*, *vinculado con IP y última actividad real*, y *sincronización real* (sólo la que termina bien, reportada por la Consola).

---

## Resto del árbol (dependencias y soporte)

| Archivo | Rol |
|---|---|
| `main.py`, `requirements.txt` | Entrada de la app y dependencias. |
| `consola_obs/__init__.py`, `__main__.py` | Paquete y ejecución `python -m consola_obs`. |
| `consola_obs/compat.py`, `plataforma.py`, `instancia.py`, `registro.py`, `utilidades.py`, `secretos.py` | Compatibilidad, detección de plataforma, instancia única, logging, DPAPI. |
| `consola_obs/audio/estado_audio_local.py`, `motor_local.py`, `motor_mci.py`, `nivelacion.py`, `prueba_local.py`, `rampa_ganancia.py`, `volumen_salida.py` | Motor de audio local, nivelación y volumen; `reproduccion.py`/`musica.py` son los que hablan con OBS. |
| `consola_obs/nucleo/avisos.py`, `hilo_ui.py`, `modelo.py`, `reconexion.py`, `servicio_obs.py` | Cola de pedidos a OBS, awaits de UI, política de reconexión. |
| `consola_obs/ui/agregar_fuente.py`, `ajustes_audio.py`, `aviso.py`, `dibujo.py`, `filtros.py`, `medidores.py`, `menu_moderno.py`, `musica.py`, `pintura.py`, `soundboard.py`, `suscripciones.py`, `ventana.py` | Interfaz (Ajustes, fuentes, soundboard, dibujo). `cabecera.py` y `tarjeta_fuente.py` son los principales para estas tareas. |
| `consola_obs/update/checker.py`, `ui.py`, `version.py`, `__init__.py` | Actualizador (no se usa en estas tareas). |
| `config/config_conexion.json`, `config_interfaz.json`, `config_soundboard.json`, `config_musica.json`, `sync_config.json` | Ejemplos reales de configuración, sin secretos. |
| `tests/test_configuracion.py`, `test_inactivas.py`, `test_servicio_obs.py` | Pruebas de config, fuentes inactivas y cola de pedidos. |

**Recordatorio:** el servidor viejo `sync_server_embedded.py` NO debe usarse; verificar siempre la firma `ConsolaOBS-SyncMini/2.0` en `Server` y el puerto 4456/4457 antes de diagnosticar.
