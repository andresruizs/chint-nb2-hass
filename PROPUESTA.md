# Integración local de Chint NB2 para Home Assistant: propuesta

Fecha: 2026-12-30 (actualizado 2027-01-01). Basada inicialmente en documentación y después comprobada con hardware real.

**Estado:** fases 1, 2 y 3 implementadas. Probadas con un gateway simulado y con un SMG-WL1SR y dos NB2LE-40ZT reales; las comprobaciones de campo principales están completas y las limitaciones conocidas están anotadas en el README.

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
- **El nombre comercial no se publica, solo un código de modelo.** En los códigos `010403XX` (y `010407XX`) se pueden deducir el producto, los polos y el calibre; la serie comercial (40ZT, 80ZT…) solo se conoce en los códigos verificados. `01040372` es NB2LE-40ZT C16 y `01040373`, C20.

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

Fases B y C solo en trifásicos. La corriente de fuga y los disparos por fuga se activan por defecto en los NB2LE reconocidos, no se crean en los NB2 sin diferencial y quedan desactivados en códigos de modelo desconocidos. Reactiva, aparente, potencia y factor de potencia por fase quedan desactivados por defecto. En el gateway: versión, IP, reinicio, búsqueda de interruptores, modo de red (SMG-WL1SR), intervalo de envío y horarios.

### Reglas de seguridad

1. **Nunca se desbloquea de forma implícita.** Los ejemplos de Chint envían "desbloquear" (`Ctrl 3`) antes de cada maniobra. Copiarlo permitiría que una automatización cerrara un circuito bloqueado por mantenimiento. Si está bloqueado, la orden falla con un mensaje claro.
2. **Estado confirmado, no optimista**: el interruptor cambia en HA cuando el equipo lo confirma.
3. **Solo se bloquea un interruptor ya abierto**, para que bloquear no corte la corriente.
4. **Rearme automático solo si el usuario lo activa** en cada interruptor: tres intentos, y nunca tras fuga, cortocircuito, test, apertura voluntaria o causa desconocida.
5. **En modo MANUAL** el equipo anula el control remoto: la orden se rechaza y se explica por qué.
6. **Credenciales**: el protocolo permite leer por MQTT la contraseña del Wi-Fi y la del broker. No se piden nunca, se ocultan en los diagnósticos y se recomienda un usuario MQTT propio por gateway con permisos solo sobre `dev/gw/{did}/#`. La documentación no menciona TLS.

## 4. Dudas y resultados con un equipo real

Comprobado el 1 de enero de 2027 con un SMG-WL1SR (firmware V1.5.3) y dos NB2LE-40ZT (C16 y C20, firmware V1.23). El detalle de las pruebas está en el README.

| Tema | Qué decía la documentación | Resultado |
|---|---|---|
| Raíz JSON de `point/report` | `point` en la tabla V1.9, `report` en una captura real | Resuelto: el gateway real envía `report`; se aceptan ambas raíces |
| Escala de los valores | No está claro si llegan en bruto o convertidos (la integración lo detecta), y la potencia aparece como 0,1 W y como 0,01 W | Resuelto: el gateway real envía los valores ya convertidos y coinciden con una bombilla de 12 W (12,0–12,5 W); no se comparó con un medidor externo |
| Signo de la potencia total | Sin signo en el gateway, con signo en el NB2 | Implementado y cubierto por tests; no se ha probado con exportación solar real |
| Ciclo de medidas | 1 min o 5 min según el documento | Resuelto: `general_cycle` está en minutos; se leyó 5 y se probó el cambio a 1 con reinicio |
| `RemoteLock` | El documento del NB2 marca ese bit como reservado | Resuelto: el gateway siempre envía 0. Se lee el bit 5 del registro 0x0020 por RS-485 |
| Códigos de modelo | Sin tabla publicada | Resuelto: `010403XX` indica producto y calibre; `72` es NB2LE-40ZT C16 y `73`, C20 |
| Códigos de fallo | Falta la pérdida de tensión | Parcial: la fuga del botón TEST llega como código 5 y se traduce a `leakage`; los códigos desconocidos no rompen. Faltan disparos reales de otros tipos |
| Reloj | Las capturas muestran eventos del año 2000 | Resuelto: se sincroniza al dar de alta; los eventos reales se convierten con `time_zone` (UTC+1 comprobado) |
| Horarios | El gateway no entiende días de la semana ni cambio de hora | Resuelto: se envían días concretos de cuatro semanas y el alta de reglas se acepta aunque la respuesta no incluya `did` (firmware V1.5.3) |
| Desconexión de un interruptor | No documentado | Resuelto: `online = 0` y entidades `unavailable`; se recupera solo al reconectar el RS-485 |

## 5. Calidad

Objetivo: cumplir las reglas **Gold** de la escala de calidad de HA (descubrimiento, diagnósticos, reconfiguración, traducciones, avisos de reparación, altas y bajas dinámicas) y tipado estricto. Las integraciones personalizadas no reciben nivel oficial, pero facilita pasar al core.

- Pruebas automáticas con un gateway simulado que reproduce el comportamiento real, incluidos los códigos y respuestas de los equipos reales, más los ejemplos de Chint.
- CI con `hassfest`, validación de HACS, `ruff`, `mypy` y `pytest`.
- Textos en español e inglés.

## 6. Fases

| Fase | Contenido | Terminada cuando | Estado |
|---|---|---|---|
| 0. Validación | Script que graba el tráfico MQTT y resuelve la sección 4 | Cada fila tiene respuesta | Parcial: quedan comprobaciones de campo en el README |
| 1. Núcleo | Protocolo, alta, `switch`, `lock`, sensores | Un WSR o ESR funciona de principio a fin | Terminada y probada con SMG-WL1SR y dos NB2LE-40ZT |
| 2. Completar | Eventos, botones, diagnósticos, reparaciones, altas y bajas dinámicas | Reglas Gold cubiertas | Terminada; sin certificación oficial por ser integración personalizada |
| 3. Publicación | Documentación y Marketplace | Instalable desde el Marketplace | Terminada; versión 1.0.0 estable publicada en GitHub |

## Fuentes

- Chint: [soporte NB2/NB2LE](https://www.chint.eu/es/serie-nb2-nb2le/soporte/) (documento de comunicación y manual WSR/ESR) y [SMG-WSR](https://www.chintglobal.com/global/en/products/low-voltage/iec/final-power-distribution/smg-wsr.html) (tabla MQTT V1.9, guía 2507, "How to configure" V2)
- Home Assistant: [manifiesto y MQTT](https://developers.home-assistant.io/docs/creating_integration_manifest), [registro de dispositivos](https://developers.home-assistant.io/blog/2026/07/21/device-registry-single-config-entry), [escala de calidad](https://developers.home-assistant.io/docs/core/integration-quality-scale)
- [Requisitos de HACS](https://hacs.xyz/docs/publish/integration)
