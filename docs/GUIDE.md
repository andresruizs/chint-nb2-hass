# Getting started guide

**English** | [Español](GUIA.md)

To connect your CHINT NB2 or NB2LE breakers to Home Assistant with no prior experience. Allow about half an hour.

> Working inside the electrical panel is dangerous. If the breakers or the gateway are not installed, have an electrician do it.

## Before you start

- [ ] The NB2 or NB2LE breakers and the **SMG-WSR**, **SMG-ESR** or **SMG-WL1SR** *Open Protocol* gateway installed, wired to each other and powered.
- [ ] Home Assistant 2026.11 or later. You can check in **Settings > About**.
- [ ] A phone or computer with Wi-Fi.
- [ ] For SMG-WSR or SMG-WL1SR, the name and password of your **2.4 GHz** Wi-Fi. For SMG-ESR, a network cable to the router.

## 1. Prepare MQTT

MQTT is the messaging system the gateway uses to talk to Home Assistant. **If you already use it, go to step 2.**

1. Click this button and confirm:

   [![Add MQTT](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mqtt)
2. Choose **the official Mosquitto add-on**. Home Assistant installs and configures it.
3. Create a user for the gateway: in **Settings > Add-ons > Mosquitto broker > Configuration**, add a user under **Logins**, for example `gateway`, and a password. Save and restart the add-on.

**Write down the username and password**: you will enter them in the gateway.

If there is no Mosquitto option, your installation does not support add-ons, which is common with Docker. You need to install an MQTT broker yourself.

## 2. Install CHINT NB2

1. Click this button:

   [![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=andresruizs&repository=chint-nb2-hass&category=integration)
2. The first time, Home Assistant warns that the content is from a third party and asks you to connect a GitHub account, which is free. Then click the button again.
3. Install **CHINT NB2** and restart Home Assistant.

If the button does not work, go to **Settings > Marketplace > Add from link** and paste `https://github.com/andresruizs/chint-nb2-hass`.

## 3. Connect the gateway

1. Click this button and confirm:

   [![Add CHINT NB2](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=chint_nb2)
2. Choose **Set up a new gateway**.

   <img src="images/asistente.jpg" width="420" alt="Wizard options: set up a new gateway, find one already set up, or enter the serial number">
3. You will see the steps with your network details. **Take a photo of your screen**, not of this guide: the address will be different.

   <img src="images/pasos.jpg" width="420" alt="Steps to set up the gateway, with the details to enter in it">
4. Follow the steps in the gateway. Under **UserName** and **PassWord**, enter the username and password from step 1 of this guide.
5. Go back to your Wi-Fi and click **Next**. The gateway is added on its own when it appears, usually within about 5 minutes.

If your phone warns that the gateway Wi-Fi has no internet, choose to stay connected. If the page does not open, turn off mobile data while you configure it.

## 4. Name the breakers

Write what each one protects, such as "Kitchen" or "Air conditioning". If you do not know which is which, finish setup, open a breaker and press **Identify**: its light will blink.

Done. In **Settings > Devices & services > CHINT NB2** you have each breaker with its controls and measurements:

<img src="images/interruptor.jpg" width="640" alt="Breaker page with its controls and measurements">

## 5. Recommended

- **Check measurements and switching** on a circuit with nothing important connected.
- **Consumption:** in **Energy**, add your breakers' energy to see daily usage.
- **If you have breakers with residual current protection (NB2LE):** on recognised models, **Leakage current** and **Leakage trips** already appear enabled. If your model is not recognised, enable them on each breaker page.
- **Schedules:** to turn a circuit on or off at a set time even when Home Assistant is off, [add a schedule](../README.md#schedules). Read the warnings first.
- **Phone notifications:** create an automation using the **Trip** event. There is an [example](../README.md#example-trip-notification).

## If something does not work

Look at the gateway's blue **IoT** light:

| IoT light | Meaning | What to do |
|---|---|---|
| Blinks very fast | No network | Check the Wi-Fi, which must be 2.4 GHz, or the cable |
| Blinks fast | Has network, but cannot reach MQTT | Check **Broker Host**, **Port**, **UserName** and **PassWord** |
| Blinks slowly (1 second on and 1 second off) | Connected | Wait 5 minutes. If it does not appear, check it is using your Home Assistant MQTT |

- **No breakers appear, or you installed a new one:** check the cable between the gateway and the breakers. Then, on the gateway page, press **Search for breakers** and wait a couple of minutes.
- **You do not see the `SMG-OPEN-XXXX` Wi-Fi:** press the gateway button for 1 second.
- **It stopped working after a few days:** your Home Assistant IP may have changed. Reserve a static IP for it on your router.
- **You want to start over:** hold the gateway button for 15 seconds. It erases all its settings.

More cases in the [README](../README.md#troubleshooting). If you cannot solve it, [tell us](https://github.com/andresruizs/chint-nb2-hass/issues) and attach the diagnostics: on the breaker page, **Download diagnostics**.
