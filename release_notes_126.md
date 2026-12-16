## ConsolaOBS v1.2.6

### 🐛 Bugs corregidos

**1. Auto-update en bucle (updater.py reescrito)**
- El updater ahora **espera correctamente** el cierre del programa en Windows (usa `tasklist` en vez de `os.kill(pid,0)`)
- **Reemplaza los .exe aunque estén en uso**: renombra el viejo (`.old`), copia el nuevo, reintenta hasta 10 veces
- **Valida el .exe instalado** (FileVersion via `wmic`) además de `version.py`: si no coincide, **rollback automático**
- **updater.exe también se actualiza** (antes siempre se salteaba)
- Si algo falla, **avisa en vez de decir que salió bien**

**2. Detección automática carpeta OBS (v1.2.5)**
- Reintento automático mientras no haya ruta válida
- Sync robusto: un error en un archivo no impide adoptar la ruta
- Campo "Carpeta OBS" se sincroniza al aprender la ruta
- Logging de motivos de rechazo

### 📦 Contenido de la release
- **ConsolaOBS-Consola.zip** (1.48 GB): Programa completo para PC del sonidista
- **ConsolaOBS-OBS.zip** (1.40 GB): Solo assets de audio + sync_server_mini.py para PC del OBS

### ⚠️ Nota importante
**La PRIMERA vez que actualices a 1.2.6, copiá también `updater.exe` a mano** (el updater viejo no sabe actualizarse a sí mismo). Después, las siguientes actualizaciones serán completas.

Si tras instalar 1.2.6 sigue pidiendo actualizar:
1. Verificá que `ConsolaOBS.exe` y `updater.exe` tengan FileVersion 1.2.6 (Propiedades → Detalles)
2. Pasame las líneas `UPDATE` de `config/conexion.log`