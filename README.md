# CHINT NB2 para Home Assistant

Integración local para los interruptores inteligentes CHINT NB2 y NB2LE-ZT conectados a un gateway **SMG-WSR**, **SMG-ESR** o **SMG-WL1SR Open Protocol**. Funciona por MQTT con tu propio broker, sin nube.

> **Versión beta, sin probar con equipos reales.** Está hecha a partir de la documentación oficial y probada con un gateway simulado. Antes de confiar en ella, revisa la [lista de comprobación](#comprobación-con-equipos-reales).
>
> No es un producto oficial de CHINT ni sustituye a las protecciones o a los procedimientos de seguridad eléctrica.

## Equipos compatibles

| Equipo | Compatible |
|---|---|
| SMG-WSR, SMG-ESR y SMG-WL1SR *Open Protocol* ("open prot" u "OP" en la referencia) | Sí |
| NB2-40ZT, NB2-80ZT, NB2LE-40ZT, NB2LE-80ZT | Sí, a través del gateway |
| SMG que no son *Open Protocol*, gateways Connecta | No |
| Conexión Modbus directa, sin gateway | No |

## Instalación

**¿Es tu primera vez con MQTT? Sigue la [guía paso a paso](https://github.com/andresruizs/chint-nb2-hass/blob/main/docs/GUIA.md).**

Requisitos: Home Assistant 2026.10 o posterior (recomendado, 2026.12), la integración MQTT configurada y un broker, como Mosquitto.

1. **Instala la integración** con el Marketplace, que viene con Home Assistant desde la versión 2026.11, y reinicia Home Assistant:

   [![Abrir en el Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=andresruizs&repository=chint-nb2-hass&category=integration)

   Si el botón no funciona, ve a **Ajustes > Marketplace > Añadir desde enlace** y pega `https://github.com/andresruizs/chint-nb2-hass`. La primera vez tendrás que aceptar un aviso y conectar tu cuenta de GitHub.

   En Home Assistant 2026.10 usa [HACS](https://hacs.xyz): añade la misma dirección como repositorio personalizado de tipo *Integración*. También puedes copiar `custom_components/chint_nb2` en la carpeta `custom_components` de tu configuración, pero tendrás que actualizarla a mano.
2. **Añade el gateway.** El asistente te dice qué escribir en él y lo añade cuando se conecta:

   [![Añadir CHINT NB2](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=chint_nb2)

   Los pasos del asistente son los del SMG-WSR y el SMG-ESR. El SMG-WL1SR se configura de otra forma: conéctalo a tu broker según su manual y elige **Buscar un gateway ya preparado**.

   Si el gateway ya está conectado a tu broker, aparece solo en **Ajustes > Dispositivos y servicios**, normalmente en menos de 5 minutos.

Para quitarla, elimina la entrada en **Dispositivos y servicios** y después desinstálala en el Marketplace. El gateway seguirá enviando datos al broker hasta que cambies su configuración.

### Actualizaciones

Las nuevas versiones aparecen en **Ajustes > Actualizaciones**. Para recibir también las betas, activa **Incluir versiones preliminares** en el menú de CHINT NB2 dentro del Marketplace.

## Qué ofrece

Por cada interruptor:

- **Interruptor** para abrir y cerrar.
- **Bloqueo de mantenimiento**, que lo mantiene abierto.
- **Medidas**: tensión, corriente, potencia, energía (válida para el panel de Energía), frecuencia y factor de potencia. En los trifásicos, tensión y corriente de cada fase.
- **Evento de disparo** con su causa, para automatizaciones.
- **Rearme automático**, opcional y desactivado por defecto. [Cómo funciona](#rearme-automático).
- **Diagnóstico**: fallo activo, modo manual, bloqueo por tensión, último evento, última maniobra, número de maniobras y temperatura.
- **Botones** para identificarlo (parpadea su LED) y sincronizar su reloj.

Del gateway: reiniciar y cambiar cada cuánto envía medidas (se aplica al reiniciarlo).

Vienen desactivadas la corriente de fuga y los disparos por fuga, porque el gateway no indica qué modelos tienen diferencial y los demás siempre marcan cero. **Actívalas en los NB2LE.** También la potencia reactiva y aparente, y la potencia y el factor de potencia por fase.

Los disparos y los cambios de estado llegan al momento. Las medidas se leen cada 30 segundos; puedes cambiarlo en las opciones de la integración.

### Rearme automático

Si lo activas en un interruptor, la integración vuelve a cerrarlo después de algunos disparos:

- **Tres intentos como máximo**, a los 30 segundos, 1 minuto y 3 minutos de cada disparo. Si sigue disparando, se queda abierto y aparece un aviso en **Ajustes > Reparaciones**.
- **La cuenta empieza de cero** tras 10 minutos cerrado sin disparar, o cuando lo cierras desde Home Assistant.
- **Solo rearma** tras sobretensión, subtensión, sobrecarga, sobretemperatura, fallo de fase o frecuencia fuera de rango.
- **Nunca rearma** tras una fuga, un cortocircuito, un test, una apertura voluntaria o una causa desconocida, ni si está bloqueado o en modo manual.
- **Tampoco rearma** si ya estaba abierto cuando arrancó Home Assistant.

Solo aparece en los interruptores que registran la causa de su última maniobra, porque en los demás un cortocircuito podría pasar inadvertido. Necesita que Home Assistant y el broker estén funcionando.

> Actívalo solo donde un cierre inesperado no sea peligroso. No lo uses en circuitos con máquinas, ni en ninguno en el que alguien pueda estar trabajando.

### Ejemplo: aviso de disparo

```yaml
triggers:
  - trigger: state
    entity_id: event.nb2_000009_disparo
    not_from: unavailable
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.state not in ['unknown', 'unavailable'] }}"
actions:
  - action: notify.notify
    data:
      message: "Ha saltado un interruptor: {{ trigger.to_state.attributes.event_type }}"
```

## Seguridad

- **Nunca desbloquea un interruptor por su cuenta.** Si está bloqueado, o no se puede leer el bloqueo, la orden de cerrar falla. Hay que desbloquearlo expresamente.
- **Solo bloquea un interruptor ya abierto**, para que bloquear no corte la corriente.
- **Lee el estado antes de cada maniobra** y espera a que el interruptor confirme el cambio. Si no lo confirma, la acción da error.
- **No cierra nada por su cuenta**, salvo que actives el [rearme automático](#rearme-automático).
- El bloqueo remoto **no sustituye** a un bloqueo físico para trabajar en un circuito.
- **Usa un usuario MQTT exclusivo** para el gateway, con permisos solo sobre `dev/gw/<número de serie>/#`. Quien pueda escribir ahí puede maniobrar los interruptores y leer la contraseña del wifi. La documentación del gateway no menciona cifrado TLS, así que no expongas el broker a internet.

## Limitaciones

- Un gateway solo admite un broker. Para usarlo también con otra plataforma necesitas un puente entre brokers.
- No se pueden ver ni cambiar los umbrales de protección, ni lanzar el test de fuga: no están entre los datos que publica el gateway.
- El calibre del interruptor no se muestra, porque el gateway solo da un código de modelo.
- Hasta 16 interruptores por gateway, según el manual.

## Problemas frecuentes

| Síntoma | Qué revisar |
|---|---|
| El gateway no aparece o no responde | Que use el mismo broker que Home Assistant. Su LED IoT parpadea despacio cuando está conectado |
| "No tiene interruptores" | El cable de comunicación, y vuelve a pulsar **Auto Net** |
| "Está en modo manual" | El selector MAN/AUTO del interruptor |
| Tensión, corriente o potencia desconocidas | Algún interruptor tiene que tener tensión para saber en qué unidad envía los valores el gateway |
| Horas de los eventos desconocidas o desplazadas | La zona horaria del gateway; después, pulsa **Sincronizar reloj** |

Para informar de un error, adjunta los diagnósticos de la integración. No incluyen números de serie ni contraseñas.

## Comprobación con equipos reales

La documentación de CHINT es ambigua en estos puntos. Compruébalos primero **con un circuito sin cargas críticas**:

- [ ] La tensión, la corriente y la potencia coinciden con las de un medidor. La integración detecta si el gateway envía los valores en bruto o ya convertidos, pero conviene confirmarlo.
- [ ] Abrir y cerrar funciona sin desbloquear antes.
- [ ] Al bloquear, el estado pasa a bloqueado y el interruptor no se puede cerrar.
- [ ] Al pulsar el botón de test de un NB2LE se genera el evento de disparo.
- [ ] Tras un disparo, **Fallo activo** y **Última maniobra** muestran la misma causa. El rearme automático depende de las dos.
- [ ] En circuitos con solar, la potencia exportada sale negativa.

## Desarrollo

Las pruebas necesitan Linux (o WSL/Docker) y Python 3.14:

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check . && mypy && pytest
```

El protocolo está en `custom_components/chint_nb2/gateway`, que no depende de Home Assistant. Las decisiones de diseño y las fuentes están en [PROPUESTA.md](PROPUESTA.md).

## Licencia

El código tiene licencia [MIT](LICENSE). La marca y el logotipo de CHINT pertenecen a su titular, se usan con su permiso y no están incluidos en esa licencia.
