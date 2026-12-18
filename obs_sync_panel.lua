-- obs_sync_panel.lua - ConsolaOBS Sync para OBS Studio
--
-- Arranca sync_server_mini.py (Python, solo libreria estandar) en segundo plano,
-- SIN ventana y SIN pedir permisos: usa ShellExecute con pythonw.exe, igual que
-- el Lua del Reloj. No usa .exe propio, .vbs, .bat ni taskkill.
--
-- Poner en la MISMA carpeta: obs_sync_panel.lua + sync_server_mini.py
-- (la carpeta "assets" puede estar al lado, en la carpeta de arriba, o elegirla
-- en las propiedades del script). Todo es relativo a este .lua: portable.
--
-- Parar el servidor: el Lua crea "sync.stop" al lado del script y el servidor se
-- cierra solo (lo mira cada 0.5 s). Vincular: crea "sync.pair" (abre 120 s).
-- Registro del servidor: sync_server.log (misma carpeta).

obs = obslua

local assets_path = ""
local python_path = ""
local port = 4456
local auto_start = true
local cerrar_al_salir = true

local SCRIPT_DIR = ""
local ESPERA_ARRANQUE_MS = 3000   -- da tiempo a que un servidor viejo suelte el puerto

--------------------------------------------------------------------------
-- API de Windows (LuaJIT, lo que trae OBS en Windows)
local hay_ffi, ffi = pcall(require, "ffi")
local shell32, kernel32

if hay_ffi then
    pcall(ffi.cdef, [[
        int MultiByteToWideChar(unsigned int cp, unsigned long flags,
                                const char *s, int n, wchar_t *out, int outn);
        unsigned long GetFileAttributesW(const wchar_t *path);
        void *ShellExecuteW(void *hwnd, const wchar_t *op, const wchar_t *file,
                            const wchar_t *params, const wchar_t *dir, int show);
    ]])
    local ok1, s = pcall(ffi.load, "shell32")
    local ok2, k = pcall(ffi.load, "kernel32")
    if ok1 and ok2 then
        shell32, kernel32 = s, k
    else
        hay_ffi = false
    end
end

-- UTF-8 (OBS) -> UTF-16 (Windows): rutas con tildes, espacios, etc.
local function ancho(s)
    if s == nil then return nil end
    local n = kernel32.MultiByteToWideChar(65001, 0, s, -1, nil, 0)
    local buf = ffi.new("wchar_t[?]", n)
    kernel32.MultiByteToWideChar(65001, 0, s, -1, buf, n)
    return buf
end

local function log(nivel, msg)
    obs.script_log(nivel, "[ConsolaOBS Sync] " .. msg)
end

local function carpeta_del_script()
    if type(script_path) == "function" then
        local p = script_path()
        if type(p) == "string" and p ~= "" then
            p = p:gsub("/", "\\")
            if p:sub(-1) ~= "\\" then p = p .. "\\" end
            return p
        end
    end
    for nivel = 1, 12 do
        local info = debug.getinfo(nivel, "S")
        if not info then break end
        local origen = info.source or ""
        local ruta
        if origen:sub(1, 1) == "@" then
            ruta = origen:sub(2)
        elseif origen:sub(-4) == ".lua" then
            ruta = origen
        end
        if ruta then
            local completa = ruta:gsub("/", "\\")
            local c = completa:match([[^(.*)\[^\\]*$]])
            if c then return c .. "\\" end
        end
    end
    return ""
end

local function limpiar_ruta(ruta)
    if type(ruta) ~= "string" then return "" end
    local r = ruta:match("^%s*(.-)%s*$") or ""
    r = r:match('^"(.*)"$') or r:match("^'(.*)'$") or r
    r = r:match("^%s*(.-)%s*$") or ""
    r = r:gsub("/", "\\")
    -- sin "\" al final: dentro de comillas "C:\dir\" escaparia la comilla
    r = r:gsub("\\+$", "")
    return r
end

local function existe(ruta)
    if ruta == nil or ruta == "" then return false end
    if hay_ffi then
        return kernel32.GetFileAttributesW(ancho(ruta)) ~= 0xFFFFFFFF
    end
    local f = io.open(ruta, "rb")
    if f then f:close() return true end
    return false
end

local function escribir_marca(nombre)
    local f = io.open(SCRIPT_DIR .. nombre, "w")
    if f then
        f:write("1")
        f:close()
        return true
    end
    return false
end

local function una_vez(ms, f)
    local function envoltorio()
        obs.timer_remove(envoltorio)
        f()
    end
    obs.timer_add(envoltorio, ms)
end

--------------------------------------------------------------------------
local function resolver_assets()
    local candidatas = {}
    local elegida = limpiar_ruta(assets_path)
    if elegida ~= "" then candidatas[#candidatas + 1] = elegida end
    candidatas[#candidatas + 1] = limpiar_ruta(SCRIPT_DIR .. "assets")
    candidatas[#candidatas + 1] = limpiar_ruta(SCRIPT_DIR .. "..\\assets")
    candidatas[#candidatas + 1] = limpiar_ruta(SCRIPT_DIR .. "..\\..\\assets")
    for i = 1, #candidatas do
        if existe(candidatas[i]) then return candidatas[i] end
    end
    return "", candidatas
end

local function iniciar()
    if not hay_ffi then
        log(obs.LOG_ERROR, "Hace falta LuaJIT/ffi (OBS en Windows lo trae).")
        return false
    end
    local script_py = SCRIPT_DIR .. "sync_server_mini.py"
    if not existe(script_py) then
        log(obs.LOG_ERROR, "No esta sync_server_mini.py junto al .lua: " .. script_py)
        return false
    end
    local assets, probadas = resolver_assets()
    if assets == "" then
        log(obs.LOG_ERROR, "No encuentro la carpeta de assets. Elegila en las propiedades. Probe:")
        for i = 1, #probadas do log(obs.LOG_ERROR, "   " .. probadas[i]) end
        return false
    end

    local params = '"' .. script_py .. '" --dir "' .. assets .. '" --port ' .. tostring(port)
    local candidatos = {}
    local propio = limpiar_ruta(python_path)
    if propio ~= "" then candidatos[#candidatos + 1] = propio end
    candidatos[#candidatos + 1] = "pythonw.exe"
    candidatos[#candidatos + 1] = "pyw.exe"

    for i = 1, #candidatos do
        -- show = 0 (SW_HIDE). "open" sobre un .exe normal no pide UAC.
        local r = shell32.ShellExecuteW(nil, ancho("open"), ancho(candidatos[i]),
            ancho(params), ancho(SCRIPT_DIR), 0)
        local codigo = tonumber(ffi.cast("intptr_t", r))
        if codigo > 32 then
            log(obs.LOG_INFO, "Servidor lanzado (" .. candidatos[i] .. ") assets=" .. assets ..
                " puerto=" .. tostring(port) .. ". Panel: http://127.0.0.1:" .. tostring(port) .. "/panel")
            return true
        end
    end
    log(obs.LOG_ERROR, "No pude lanzar Python (probe pythonw.exe y pyw.exe). " ..
        "Instala Python 3 (python.org, tildar 'Add to PATH') o elegi pythonw.exe en las propiedades.")
    return false
end

local function detener()
    -- Pide el cierre por archivo: sin taskkill, sin tocar otros procesos.
    escribir_marca("sync.stop")
    log(obs.LOG_INFO, "Pedido de cierre enviado (sync.stop).")
end

local function reiniciar()
    detener()
    una_vez(ESPERA_ARRANQUE_MS, iniciar)
end

local function abrir_panel()
    local url = "http://127.0.0.1:" .. tostring(port) .. "/panel"
    if hay_ffi then
        shell32.ShellExecuteW(nil, ancho("open"), ancho(url), nil, nil, 1)
    else
        os.execute('start "" "' .. url .. '"')
    end
end

--------------------------------------------------------------------------
local function al_evento(evento)
    if evento == obs.OBS_FRONTEND_EVENT_EXIT and cerrar_al_salir then
        detener()
    end
end

function script_description()
    return [[
<h2>ConsolaOBS Sync</h2>
Servidor de assets + vinculacion para ConsolaOBS (Python, sin .exe, sin permisos).
<ul>
<li>Pone el servidor en marcha al cargar el script y lo cierra al salir / descargar el script</li>
<li>Panel: <code>http://127.0.0.1:4456/panel</code> (View &gt; Docks &gt; Custom Browser Docks)</li>
<li>VINCULAR abre 120 s para que la Consola se vincule (BUSCAR PCS &gt; VINCULAR)</li>
<li>Requiere Python 3 instalado, y <b>sync_server_mini.py</b> junto a este script</li>
<li>Registro: <b>sync_server.log</b> junto a este script</li>
</ul>
]]
end

function script_properties()
    local props = obs.obs_properties_create()
    obs.obs_properties_add_path(props, "assets_path", "Carpeta assets (vacio = automatica)",
        obs.OBS_PATH_DIRECTORY, "", nil)
    obs.obs_properties_add_int(props, "port", "Puerto", 1024, 65535, 1)
    obs.obs_properties_add_path(props, "python_path", "pythonw.exe (vacio = automatico)",
        obs.OBS_PATH_FILE, "Programa (*.exe)", nil)
    obs.obs_properties_add_bool(props, "auto_start", "Iniciar con OBS")
    obs.obs_properties_add_bool(props, "cerrar_al_salir", "Cerrar al salir de OBS")
    obs.obs_properties_add_button(props, "btn_start", "Iniciar / Reiniciar servidor",
        function() reiniciar() return false end)
    obs.obs_properties_add_button(props, "btn_stop", "Detener servidor",
        function() detener() return false end)
    obs.obs_properties_add_button(props, "btn_pair", "VINCULAR (120 s)",
        function()
            escribir_marca("sync.pair")
            log(obs.LOG_INFO, "Ventana de vinculacion pedida (120 s): en la Consola, VINCULAR.")
            return false
        end)
    obs.obs_properties_add_button(props, "btn_panel", "Abrir panel en el navegador",
        function() abrir_panel() return false end)
    return props
end

function script_defaults(settings)
    obs.obs_data_set_default_int(settings, "port", 4456)
    obs.obs_data_set_default_bool(settings, "auto_start", true)
    obs.obs_data_set_default_bool(settings, "cerrar_al_salir", true)
end

function script_update(settings)
    assets_path = obs.obs_data_get_string(settings, "assets_path")
    python_path = obs.obs_data_get_string(settings, "python_path")
    port = obs.obs_data_get_int(settings, "port")
    if port == nil or port < 1024 then port = 4456 end
    auto_start = obs.obs_data_get_bool(settings, "auto_start")
    cerrar_al_salir = obs.obs_data_get_bool(settings, "cerrar_al_salir")
end

function script_load(settings)
    SCRIPT_DIR = carpeta_del_script()
    if SCRIPT_DIR == "" then
        log(obs.LOG_ERROR, "No pude saber la carpeta del script. Volve a agregarlo desde su ubicacion.")
        return
    end
    script_update(settings)
    log(obs.LOG_INFO, "Carpeta del script: " .. SCRIPT_DIR .. " (ffi=" .. tostring(hay_ffi) .. ")")
    obs.obs_frontend_add_event_callback(al_evento)
    if auto_start then
        -- espera un poco: si es un cambio de coleccion, el servidor viejo se esta cerrando
        una_vez(ESPERA_ARRANQUE_MS, iniciar)
    else
        log(obs.LOG_INFO, "Inicio automatico desactivado: usa 'Iniciar' en Herramientas > Scripts.")
    end
end

function script_unload()
    obs.obs_frontend_remove_event_callback(al_evento)
    if cerrar_al_salir and SCRIPT_DIR ~= "" then
        detener()
    end
end
