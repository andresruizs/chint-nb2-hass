# CHINT NB2 para Home Assistant

Integración local para los interruptores inteligentes CHINT NB2 y NB2LE-ZT conectados a un gateway **SMG-WSR**, **SMG-ESR** o **SMG-WL1SR Open Protocol**. Funciona por MQTT con tu propio broker, sin nube.

> **Versión 1.0.0.** Probada con un SMG-WL1SR (firmware V1.5.3) y dos NB2LE-40ZT reales (C16 y C20, firmware V1.23), además de con el gateway simulado. Antes de confiar en ella, revisa la [lista de comprobación](#comprobación-con-equipos-reales).
>
> No es un producto oficial de CHINT ni sustituye a las protecciones o a los procedimientos de seguridad eléctrica.

## Equipos compatibles

| Equipo | Compatible |
|---|---|
| SMG-WSR, SMG-ESR y SMG-WL1SR *Open Protocol* ("open prot" u "OP" en la referencia) | Sí |
| NB2-40ZT, NB2-80ZT, NB2LE-40ZT, NB2LE-80ZT | Sí, a través del gateway |
| SMG que no son *Open Protocol*, gateways Connecta | No |
| Conexión Modbus directa, sin gateway | No |

La prueba con hardware real se ha hecho con un **SMG-WL1SR** y dos **NB2LE-40ZT**. Los SMG-WSR y SMG-ESR usan el mismo protocolo MQTT Open Protocol, pero no se han probado con unidades reales; el resto de modelos de la tabla tampoco.

## Instalación

**¿Es tu primera vez con MQTT? Sigue la [guía paso a paso](https://github.com/andresruizs/chint-nb2-hass/blob/main/docs/GUIA.md).**

Requisitos: Home Assistant 2026.10 o posterior (recomendado, 2026.12), la integración MQTT configurada y un broker, como Mosquitto.

1. **Instala la integración** con el Marketplace, que viene con Home Assistant desde la versión 2026.11, y reinicia Home Assistant:

   [![Abrir en el Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=andresruizs&repository=chint-nb2-hass&category=integration)

   Si el botón no funciona, ve a **Ajustes > Marketplace > Añadir desde enlace** y pega `https://github.com/andresruizs/chint-nb2-hass`. La primera vez tendrás que aceptar un aviso y conectar tu cuenta de GitHub.

   En Home Assistant 2026.10 usa [HACS](https://hacs.xyz): añade la misma dirección como repositorio personalizado de tipo *Integración*. También puedes copiar `custom_components/chint_nb2` en la carpeta `custom_components` de tu configuración, pero tendrás que actualizarla a mano.
2. **Añade el gateway.** El asistente te dice qué escribir en él y lo añade cuando se conecta:

   [![Añadir CHINT NB2](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=chint_nb2)

   Si el gateway ya está conectado a tu broker, aparece solo en **Ajustes > Dispositivos y servicios**, normalmente en menos de 5 minutos.

Para quitarla, elimina la entrada en **Dispositivos y servicios** y después desinstálala en el Marketplace. El gateway seguirá enviando datos al broker hasta que cambies su configuración.

### Actualizaciones

Las nuevas versiones aparecen en **Ajustes > Actualizaciones**. Para recibir también las betas, activa **Incluir versiones preliminares** en el menú de CHINT NB2 dentro del Marketplace.

## Qué ofrece

Por cada interruptor:

- **Interruptor** para abrir y cerrar.
- **Bloqueo de mantenimiento**, que lo mantiene abierto.
- **Medidas**: tensión, corriente, potencia, energía (válida para el panel de Energía), frecuencia y factor de potencia. En los trifásicos, tensión y corriente de cada fase.
- **Evento de disparo** con su causa y lo que envíe el gateway del momento del salto (tensión, corriente, fuga…), para automatizaciones.
- **Rearme automático**, opcional y desactivado por defecto. [Cómo funciona](#rearme-automático).
- **Diagnóstico**: fallo activo, modo manual, bloqueo por tensión, último evento, última maniobra, número de maniobras y temperatura.
- **Botones** para identificarlo (parpadea su LED) y sincronizar su reloj.

Del gateway: reiniciarlo, buscar interruptores nuevos, ver su IP y cambiar cada cuánto envía medidas (se aplica al reiniciarlo). También guarda [horarios](#horarios).

En el SMG-WL1SR, además, el **modo de red**: wifi con 4G de respaldo, solo wifi o solo 4G. Después de cambiarlo, reinicia el gateway. Con el broker en tu red local, el 4G no sirve de respaldo, porque el gateway no llega a él desde fuera. Por eso **Solo 4G** se rechaza en ese caso.

La integración deduce del código de modelo si el interruptor es NB2LE y su calibre: en los NB2LE activa por defecto la corriente de fuga y los disparos por fuga, y el dispositivo muestra su modelo (por ejemplo, **NB2LE-40ZT C16**). En los NB2 sin diferencial no aparecen. En códigos de modelo desconocidos aparecen desactivadas por si acaso; actívalas si tu interruptor tiene diferencial. Si ya tenías estas entidades creadas y desactivadas de una versión anterior, actívalas una vez a mano. También vienen desactivadas la potencia reactiva y aparente, y la potencia y el factor de potencia por fase.

Los disparos y los cambios de estado llegan al momento. Las medidas se leen cada 30 segundos; puedes cambiarlo en las opciones de la integración.

### Horarios

Para que un circuito se encienda o se apague a su hora **aunque Home Assistant esté apagado**. En **Ajustes > Dispositivos y servicios > CHINT NB2**, pulsa **Añadir horario**. Con Home Assistant siempre encendido, una automatización hace lo mismo y es más flexible.

- **Cuidado al encender.** Si el interruptor salta por una avería con Home Assistant apagado, el gateway lo volverá a encender a su hora. Con Home Assistant encendido, los horarios de encendido se retiran del gateway mientras el interruptor siga saltado o bloqueado.
- Un horario nunca desbloquea un interruptor.
- Admite hasta 10 horarios por interruptor. Sustituyen a los que ese interruptor ya tuviera en el gateway.
- El gateway no entiende de días de la semana ni de cambio de hora, así que la integración le envía los días concretos de las próximas cuatro semanas y los renueva. **Si Home Assistant pasa más tiempo apagado**, los horarios de días sueltos se ejecutarán en días equivocados.
- El gateway toma la hora de internet. Sin internet, puede perderla al apagarse.
- Al eliminar la integración se borran del gateway. Si en ese momento no está conectado, los conserva y hay que borrarlos restableciéndolo.

### Rearme automático

Si lo activas en un interruptor, la integración vuelve a cerrarlo después de algunos disparos:

- **Tres intentos como máximo**, a los 30 segundos, 1 minuto y 3 minutos de cada disparo. Si sigue disparando, se queda abierto y aparece un aviso en **Ajustes > Reparaciones**.
- **La cuenta empieza de cero** tras 10 minutos cerrado sin disparar, o cuando lo cierras desde Home Assistant.
- **Solo rearma** tras sobretensión, subtensión, sobrecarga, sobretemperatura, fallo de fase o frecuencia fuera de rango.
- **Nunca rearma** tras una fuga, un cortocircuito, un test, una apertura voluntaria o una causa desconocida, ni si está bloqueado o en modo manual.
- **Tampoco rearma** si ya estaba abierto cuando arrancó Home Assistant.

Solo aparece en los interruptores que registran la causa de su última maniobra, porque en los demás un cortocircuito podría pasar inadvertido. Los NB2LE-40ZT probados no publican `ChangeR`/`ChangeT`, así que no ofrecen esta entidad. Necesita que Home Assistant y el broker estén funcionando.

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
- **No cierra nada por su cuenta**, salvo que actives el [rearme automático](#rearme-automático) o crees [horarios](#horarios) de encendido.
- El bloqueo remoto **no sustituye** a un bloqueo físico para trabajar en un circuito.
- **Usa un usuario MQTT exclusivo** para el gateway, con permisos solo sobre `dev/gw/<número de serie>/#`. Quien pueda escribir ahí puede maniobrar los interruptores y leer la contraseña del wifi. La documentación del gateway no menciona cifrado TLS, así que no expongas el broker a internet.

## Limitaciones

- Un gateway solo admite un broker. Para usarlo también con otra plataforma necesitas un puente entre brokers.
- No se pueden ver ni cambiar los umbrales de protección, ni lanzar el test de fuga: no están entre los datos que publica el gateway.
- El modelo y el calibre se deducen del código de modelo. En los modelos verificados se muestra el nombre completo (por ejemplo, NB2LE-40ZT C16); en otros códigos se muestra el producto y el calibre si se reconocen, o solo NB2 si el código no está documentado.
- Los NB2LE-40ZT probados no publican `ChangeR`/`ChangeT`, así que no tienen entidad de última maniobra ni de rearme automático.
- En el disparo con el botón TEST de un NB2LE-40ZT, el gateway envía la corriente de fuga (unos 50 mA), pero la tensión, corriente y frecuencia del evento llegan a 0. Un disparo real por otro fallo no se ha podido provocar en las pruebas.
- La potencia exportada negativa está implementada y cubierta por tests, pero no se ha probado con una instalación solar real.
- El cambio de modo de red se probó con el broker local; la conexión 4G real con un broker en la nube no se ha comprobado.
- Hasta 16 interruptores por gateway, según el manual.

## Problemas frecuentes

| Síntoma | Qué revisar |
|---|---|
| El gateway no aparece o no responde | Que use el mismo broker que Home Assistant. Su LED IoT parpadea despacio cuando está conectado |
| "No tiene interruptores" | El cable de comunicación, y pulsa **Buscar interruptores** en la ficha del gateway |
| "Está en modo manual" | El selector MAN/AUTO del interruptor |
| Tensión, corriente o potencia desconocidas | Algún interruptor tiene que tener tensión para saber en qué unidad envía los valores el gateway |
| Horas de los eventos desconocidas o desplazadas | Pulsa **Sincronizar reloj**. Si has cambiado la zona horaria del gateway, reinícialo y recarga la integración |

Para informar de un error, adjunta los diagnósticos de la integración. No incluyen números de serie ni contraseñas.

## Comprobación con equipos reales

La documentación de CHINT es ambigua en estos puntos. Compruébalos primero **con un circuito sin cargas críticas**. Estado a 1 de enero de 2027, con SMG-WL1SR V1.5.3 y dos NB2LE-40ZT C16/C20 V1.23:

- [x] La tensión, la corriente y la potencia coinciden con una carga conocida: bombilla de 12 W → 230 V, 0,086 A y 12,0–12,5 W. La integración detecta si el gateway envía los valores en bruto o ya convertidos.
- [x] Abrir y cerrar funciona sin desbloquear antes.
- [x] Al bloquear, el estado pasa a bloqueado y el interruptor no se puede cerrar, tanto desde Home Assistant como mediante una regla del gateway; tampoco se desbloquea solo. El gateway siempre dice que está desbloqueado, así que la integración lo pregunta al propio interruptor.
- [x] La hora de los eventos es correcta.
- [x] Al pulsar el botón de test de un NB2LE se genera el evento de disparo (`leakage`, 50 mA), sube el contador de fugas y el fallo desaparece al rearmar.
- [x] Tras el disparo de test, **Fallo activo** y **Último evento** muestran la misma causa (`leakage`). Estos NB2LE no publican **Última maniobra** ni ofrecen rearme automático; esa parte queda cubierta por los tests con gateway simulado.
- [ ] Tras un disparo real distinto del botón test, el evento muestra tensión y corriente de ese momento. En el botón test el gateway envió `EId = 50 mA` y tensión/corriente/frecuencia a 0; no se ha provocado otro tipo de disparo real.
- [x] **Buscar interruptores** recupera un interruptor que no está en la lista del gateway: al borrar el C16 y pulsar el botón, volvió con el mismo número de serie y dirección Modbus.
- [x] Un horario se ejecuta a su hora con Home Assistant apagado, también el de encendido, que no desbloquea antes (probado con el interruptor desbloqueado y bloqueado).
- [x] En el SMG-WL1SR, el cambio de **Modo de red** se aplica al reiniciar.
- [x] En los NB2LE reconocidos, el modelo y el calibre se muestran y las entidades de fuga están activadas por defecto.
- [x] Al desconectar el RS-485 de un interruptor, el gateway lo marca sin conexión, todas sus entidades pasan a `unavailable` y se recuperan solas al reconectarlo.
- [ ] En circuitos con solar, la potencia exportada sale negativa; no se ha probado con una instalación solar real.

## Desarrollo

Las pruebas necesitan Linux (o WSL/Docker) y Python 3.14:

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check . && mypy && pytest
```

El protocolo está en `custom_components/chint_nb2/gateway`, que no depende de Home Assistant. Las decisiones de diseño y las fuentes están en [PROPUESTA.md](PROPUESTA.md).

## Licencia

El código tiene licencia [MIT](LICENSE). La marca y el logotipo de CHINT pertenecen a su titular, se usan con su permiso y no están incluidos en esa licencia.
