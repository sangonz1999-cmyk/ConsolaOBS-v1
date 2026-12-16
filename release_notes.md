## ConsolaOBS v1.2.5

### 🐛 Bugs corregidos

**1. Falso aviso de "nueva versión disponible"**
- `VERSION` actualizado a 1.2.5 en `consola_obs/update/version.py`, `version_info.txt` y `updater_version.txt`
- El .exe compilado ahora reporta la versión correcta y no avisa update falso

**2. Vinculación automática de carpeta de sonidos (PC del OBS)**
- **Reintento automático**: la detección de `carpeta_base_obs` ya no se intenta una sola vez por sesión; reintenta mientras no haya ruta válida
- **Sync robusto**: un error en un archivo del sync ya no impide adoptar la ruta que ya informó la otra PC
- **Campo UI sincronizado**: la ruta aprendida se escribe en el campo "Carpeta OBS", evitando que un valor viejo la pise
- **Logging mejorado**: se loguean los motivos de rechazo (plataforma, formato, sufijo "assets") para diagnosticar fallos

### 📦 Contenido de la release
- **ConsolaOBS-Consola.zip** (1.48 GB): Programa completo para PC del sonidista (exe + código + assets + scripts)
- **ConsolaOBS-OBS.zip** (1.40 GB): Solo assets de audio + sync_server_mini.py para PC del OBS

### ⚠️ Nota de instalación
Al instalar 1.2.5 por primera vez, el auto-update **sí avisará correctamente** que hay versión nueva (porque la instalada será 1.2.3/1.2.4 y la remota 1.2.5). Es el comportamiento esperado.

Si tras instalar 1.2.5 sigue sin vincular la carpeta OBS:
1. Ejecutar **Sincronizar** una vez
2. Pasar las líneas `BASE_OBS` y `SYNC` de `config/conexion.log`