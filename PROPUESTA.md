# Integración local de Chint NB2 para Home Assistant: propuesta

Fecha: 2026-12-30. Basada solo en documentación: nada se ha probado todavía con hardware.

**Estado:** fases 1 y 2 implementadas y probadas con un gateway simulado. La fase 0 sigue pendiente.

## 1. Alcance

Una integración personalizada (`chint_nb2`, distribuida por el Marketplace de Home Assistant, antes HACS) para los gateways **SMG-WSR**, **SMG-ESR** y **SMG-WL1SR Open Protocol** y los NB2/NB2LE-ZT conectados a ellos. Todo va por MQTT, a través del broker que ya use Home Assistant.

Fuera de alcance:

- Gateways Connecta y variantes SMG que no son Open Protocol (protocolo privado de Chint).
- Conexión Modbus directa, y también las tramas Modbus en bruto que el gateway permite enviar por MQTT (`rs485/set`).
- Otros equipos Modbus que se conecten al gateway.

Descartado: YAML o MQTT Discovery (el gateway no publica ese formato) y un add-on puente (otro servicio que mantener).

## 2. Protocolo del gateway

El gateway es cliente de un broker MQTT 3.1.1 o superior y publica JSON en `dev/gw/{did}/…`:

| Tema | Uso en la integración |
|---|---|
| `point/report` | Cambios de estado y medidas (push) |
| `point/get` → `getack` | Lectura a demanda |
| `point/set` → `setack` | Órdenes |
| `list/get` → `getack` | Inventario de interruptores |

Órdenes disponibles (`Ctrl`): 1 abrir, 2 cerrar, 3 desbloquear, 4 parpadear LED, 5 bloquear en abierto.

Límites que impone:

- **Un gateway solo admite un broker.** Para usar a la vez HA y otra plataforma hará falta un puente entre brokers (Mosquitto lo permite).
- **Máximo 16 equipos por bus RS-485**, según el manual.
- **Sin umbrales de protección ni test de fuga**: no están en la tabla de puntos del gateway.
- **El calibre y el número de polos no se publican.** Solo llega un código de modelo (por ejemplo, `01040333`) cuya equivalencia no está documentada.

## 3. Arquitectura

```
NB2 ──RS-485── SMG-WSR/ESR ──MQTT── broker ── integración mqtt de HA ── chint_nb2 ── entidades
```

- **Conexión**: `dependencies: ["mqtt"]`. No se abre conexión propia ni se piden credenciales del broker.
- **Código del protocolo**: módulo separado dentro de la integración, sin importar nada de HA. Si algún día se propone para el core, se extrae a PyPI, que allí es obligatorio.
- **Entradas de configuración**: una por gateway, identificada por su número de serie.
- **Alta**: automática al recibir `dev/gw/+/point/report`, o manual con el número de serie. Antes de crearla se comprueba que el gateway responde a `list/get`.
- **Dispositivos**: el gateway y, colgando de él, cada interruptor. Los nuevos aparecen solos. Los que se quitan quedan no disponibles y el usuario puede borrarlos: no se borran solos porque el gateway vacía su lista mientras busca interruptores.
- **Actualización**: push, más `point/get` periódico configurable (30 s por defecto) para las medidas, que el gateway solo envía cada 1-60 minutos.
- **Versión mínima**: HA 2026.10, comprobada en 2026.10.4 y 2026.12.4. La CI usa la 2026.12.

### Entidades por interruptor

| Plataforma | Entidades |
|---|---|
| `switch` | Abrir/cerrar |
| `lock` | Bloqueo en abierto (mantenimiento) |
| `sensor` | Tensión, corriente, potencia activa, energía (panel de Energía), frecuencia, factor de potencia, fuga, temperatura, causa y fecha del último disparo, maniobras |
| `binary_sensor` | Fallo activo, modo MANUAL, bloqueo por tensión |
| `event` | Disparo, con su causa |
| `button` | Identificar (LED), sincronizar hora |

Fases B y C solo en trifásicos. Reactiva, aparente, fuga, y potencia y factor de potencia por fase, desactivados por defecto. En el gateway: versión, reinicio e intervalo de lectura.

### Reglas de seguridad

1. **Nunca se desbloquea de forma implícita.** Los ejemplos de Chint envían "desbloquear" (`Ctrl 3`) antes de cada maniobra. Copiarlo permitiría que una automatización cerrara un circuito bloqueado por mantenimiento. Si está bloqueado, la orden falla con un mensaje claro.
2. **Estado confirmado, no optimista**: el interruptor cambia en HA cuando el equipo lo confirma.
3. **Solo se bloquea un interruptor ya abierto**, para que bloquear no corte la corriente.
4. **Rearme automático solo si el usuario lo activa** en cada interruptor: tres intentos, y nunca tras fuga, cortocircuito, test, apertura voluntaria o causa desconocida.
5. **En modo MANUAL** el equipo anula el control remoto: la orden se rechaza y se explica por qué.
6. **Credenciales**: el protocolo permite leer por MQTT la contraseña del Wi-Fi y la del broker. No se piden nunca, se ocultan en los diagnósticos y se recomienda un usuario MQTT propio por gateway con permisos solo sobre `dev/gw/{did}/#`. La documentación no menciona TLS.

## 4. Dudas que resolver con un equipo real

| Tema | Qué dice la documentación | Plan |
|---|---|---|
| Raíz JSON de `point/report` | `point` en la tabla V1.9, `report` en una captura real | Aceptar ambas |
| Escala de los valores | No está claro si llegan en bruto o convertidos (la integración lo detecta), y la potencia aparece como 0,1 W y como 0,01 W | Comparar con una carga conocida |
| Signo de la potencia total | Sin signo en el gateway, con signo en el NB2 | Reinterpretarlo: afecta a circuitos con solar |
| Ciclo de medidas | 1 min o 5 min según el documento | Leer `general_cycle` |
| `RemoteLock` | El documento del NB2 marca ese bit como reservado | Resuelto: el gateway siempre envía 0. Se lee el bit 5 del registro 0x0020 por RS-485 |
| Códigos de modelo | Sin tabla publicada | Pedirla a Chint o detectar fases por las tensiones |
| Códigos de fallo | Falta la pérdida de tensión | Tratar los desconocidos sin romper |
| Reloj | Las capturas muestran eventos del año 2000 | Sincronizar la hora al dar de alta. De fábrica usa la hora de China; se convierte con `time_zone` |

## 5. Calidad

Objetivo: cumplir las reglas **Gold** de la escala de calidad de HA (descubrimiento, diagnósticos, reconfiguración, traducciones, avisos de reparación, altas y bajas dinámicas) y tipado estricto. Las integraciones personalizadas no reciben nivel oficial, pero facilita pasar al core.

- Pruebas con JSON reales grabados en la fase 0, más los ejemplos de Chint.
- CI con `hassfest`, validación de HACS, `ruff`, `mypy` y `pytest`.
- Textos en español e inglés.

## 6. Fases

| Fase | Contenido | Terminada cuando |
|---|---|---|
| 0. Validación | Script que graba el tráfico MQTT y resuelve la sección 4 | Cada fila tiene respuesta |
| 1. Núcleo | Protocolo, alta, `switch`, `lock`, sensores | Un WSR o ESR funciona de principio a fin |
| 2. Completar | Eventos, botones, diagnósticos, reparaciones, altas y bajas dinámicas | Reglas Gold cubiertas |
| 3. Publicación | Documentación y Marketplace | Instalable desde el Marketplace |

## Fuentes

- Chint: [soporte NB2/NB2LE](https://www.chint.eu/es/serie-nb2-nb2le/soporte/) (documento de comunicación y manual WSR/ESR) y [SMG-WSR](https://www.chintglobal.com/global/en/products/low-voltage/iec/final-power-distribution/smg-wsr.html) (tabla MQTT V1.9, guía 2507, "How to configure" V2)
- Home Assistant: [manifiesto y MQTT](https://developers.home-assistant.io/docs/creating_integration_manifest), [registro de dispositivos](https://developers.home-assistant.io/blog/2026/07/21/device-registry-single-config-entry), [escala de calidad](https://developers.home-assistant.io/docs/core/integration-quality-scale)
- [Requisitos de HACS](https://hacs.xyz/docs/publish/integration)
