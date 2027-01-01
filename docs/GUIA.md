# Guía de puesta en marcha

[English](GUIDE.md) | **Español**

Para conectar tus interruptores CHINT NB2 o NB2LE a Home Assistant sin conocimientos previos. Calcula una media hora.

> Trabajar en el cuadro eléctrico es peligroso. Si los interruptores o el gateway no están instalados, encárgaselo a un electricista.

## Antes de empezar

- [ ] Los interruptores NB2 o NB2LE y el gateway **SMG-WSR**, **SMG-ESR** o **SMG-WL1SR** *Open Protocol*, instalados, cableados entre sí y con corriente.
- [ ] Home Assistant 2026.11 o posterior. Lo ves en **Ajustes > Acerca de**.
- [ ] Un móvil o un ordenador con wifi.
- [ ] Con el SMG-WSR o el SMG-WL1SR, el nombre y la contraseña de tu wifi **de 2,4 GHz**. Con el SMG-ESR, un cable de red hasta el router.

## 1. Prepara MQTT

MQTT es el sistema de mensajes con el que el gateway habla con Home Assistant. **Si ya lo usas, pasa al paso 2.**

1. Pulsa este botón y confirma:

   [![Añadir MQTT](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mqtt)
2. Elige **la aplicación oficial Mosquitto**. Home Assistant la instala y la configura.
3. Crea un usuario para el gateway: en **Ajustes > Aplicaciones > Mosquitto broker > Configuración**, añade en **Logins** un usuario, por ejemplo `gateway`, y una contraseña. Guarda y reinicia la aplicación.

**Apunta el usuario y la contraseña**: los escribirás en el gateway.

Si no te aparece la opción de Mosquitto, tu instalación no admite aplicaciones, algo habitual con Docker. Necesitas instalar un broker MQTT por tu cuenta.

## 2. Instala CHINT NB2

1. Pulsa este botón:

   [![Abrir en el Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=andresruizs&repository=chint-nb2-hass&category=integration)
2. La primera vez, Home Assistant avisa de que el contenido es de terceros y te pide conectar una cuenta de GitHub, que es gratuita. Después, vuelve a pulsar el botón.
3. Instala **CHINT NB2** y reinicia Home Assistant.

Si el botón no funciona, ve a **Ajustes > Marketplace > Añadir desde enlace** y pega `https://github.com/andresruizs/chint-nb2-hass`.

## 3. Conecta el gateway

1. Pulsa este botón y confirma:

   [![Añadir CHINT NB2](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=chint_nb2)
2. Elige **Preparar un gateway nuevo**.

   <img src="images/asistente.jpg" width="420" alt="Opciones del asistente: preparar un gateway nuevo, buscar uno ya preparado o escribir el número de serie">
3. Verás los pasos con los datos de tu red. **Haz una foto de tu pantalla**, no de esta: la dirección será distinta.

   <img src="images/pasos.jpg" width="420" alt="Pasos para preparar el gateway, con los datos que hay que escribir en él">
4. Sigue los pasos en el gateway. En **UserName** y **PassWord**, escribe el usuario y la contraseña del paso 1 de esta guía.
5. Vuelve a tu wifi y pulsa **Siguiente**. El gateway se añade solo cuando aparece, normalmente en unos 5 minutos.

Si tu móvil avisa de que el wifi del gateway no tiene internet, elige seguir conectado. Si la página no se abre, desactiva los datos móviles mientras lo configuras.

## 4. Pon nombre a los interruptores

Escribe qué protege cada uno, como "Cocina" o "Aire acondicionado". Si no sabes cuál es cuál, termina el alta, abre un interruptor y pulsa **Identificar**: parpadeará su luz.

Ya está. En **Ajustes > Dispositivos y servicios > CHINT NB2** tienes cada interruptor con sus controles y medidas:

<img src="images/interruptor.jpg" width="640" alt="Ficha de un interruptor con sus controles y medidas">

## 5. Recomendado

- **Comprueba las medidas y el encendido** con un circuito sin nada importante conectado.
- **Consumo:** en **Energía**, añade la energía de tus interruptores para ver el gasto por días.
- **Si tienes interruptores con diferencial (NB2LE):** en los modelos reconocidos, **Corriente de fuga** y **Disparos por fuga** ya aparecen activadas. Si tu modelo no se reconoce, actívalas en la ficha de cada interruptor.
- **Horarios:** para encender o apagar un circuito a su hora aunque Home Assistant esté apagado, [añade un horario](../README.es.md#horarios). Lee antes los avisos.
- **Avisos en el móvil:** crea una automatización con el evento **Disparo**. Tienes un [ejemplo](../README.es.md#ejemplo-aviso-de-disparo).

## Si algo no funciona

Mira la luz azul **IoT** del gateway:

| Luz IoT | Qué significa | Qué hacer |
|---|---|---|
| Parpadea muy rápido | No tiene red | Revisa el wifi, que debe ser de 2,4 GHz, o el cable |
| Parpadea rápido | Tiene red, pero no llega a MQTT | Revisa **Broker Host**, **Port**, **UserName** y **PassWord** |
| Parpadea despacio (1 segundo encendida y 1 apagada) | Está conectado | Espera 5 minutos. Si no aparece, comprueba que sea el MQTT de tu Home Assistant |

- **No aparece ningún interruptor, o has instalado uno nuevo:** revisa el cable entre el gateway y los interruptores. Después, en la ficha del gateway, pulsa **Buscar interruptores** y espera un par de minutos.
- **No ves el wifi `SMG-OPEN-XXXX`:** pulsa el botón del gateway 1 segundo.
- **Dejó de funcionar al cabo de unos días:** puede haber cambiado la IP de Home Assistant. Resérvale una fija en tu router.
- **Quieres empezar de cero:** mantén pulsado el botón del gateway 15 segundos. Borra toda su configuración.

Hay más casos en el [README](../README.es.md#problemas-frecuentes). Si no lo resuelves, [cuéntanoslo](https://github.com/andresruizs/chint-nb2-hass/issues) y adjunta los diagnósticos: en la ficha del interruptor, **Descargar diagnósticos**.
