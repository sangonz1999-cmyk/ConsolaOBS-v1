## ConsolaOBS v1.2.7

### Arreglos
- **Detección de IP local más confiable**: al mostrar/elegir la IP LAN, ahora solo se consideran IPs privadas reales (`192.168.x.x`, `10.x.x.x`, `172.16-31.x.x`), evitando IPs de adaptadores virtuales (VPN/Docker/Hyper-V) que podían mostrarse como IP "rara".
- **Reconexión automática al iniciar**: corrección del arranque para usar la reconexión guardada (`_reconectar_con_lo_guardado`).

### Nota
Si no conecta a OBS, verificá en la PC del OBS: OBS abierto → Herramientas → Configuración del servidor WebSocket → "Habilitar servidor WebSocket" (puerto 4455). Si el puerto quedó tomado al iniciar OBS, desmarcar/aplicar y volver a marcar/aplicar. El Host en la consola debe ser la IP LAN de la PC del OBS (o `localhost` si corre en la misma PC).

Incluye `ConsolaOBS-Consola.zip` y `ConsolaOBS-OBS.zip`.
