# CHINT NB2 for Home Assistant

**English** | [Español](README.es.md)

Local integration for CHINT NB2 and NB2LE-ZT smart circuit breakers connected to an **SMG-WSR**, **SMG-ESR** or **SMG-WL1SR Open Protocol** gateway. It works over MQTT with your own broker, no cloud.

> **Version 1.0.1.** Unofficial CHINT integration; it does not replace electrical protection or safety procedures.

## Supported devices

| Device | Supported |
|---|---|
| SMG-WSR, SMG-ESR and SMG-WL1SR *Open Protocol* ("open prot" or "OP" in the part number) | Yes |
| NB2-40ZT, NB2-80ZT, NB2LE-40ZT, NB2LE-80ZT | Yes, through the gateway |
| Non-Open Protocol SMG gateways and Connecta gateways | No |
| Direct Modbus connection, without a gateway | No |

Tested with an **SMG-WL1SR** and two **NB2LE-40ZT**. Other Open Protocol variants use the same protocol, but have not been tested with real units.

## Installation

**New to MQTT? Follow the [step-by-step guide](https://github.com/andresruizs/chint-nb2-hass/blob/main/docs/GUIDE.md).**

Requirements: Home Assistant 2026.10 or later (2026.12 recommended), the MQTT integration configured and a broker such as Mosquitto.

1. **Install the integration** from the Marketplace, included in Home Assistant since version 2026.11, and restart Home Assistant:

   [![Open in Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=andresruizs&repository=chint-nb2-hass&category=integration)

   If the button does not work, go to **Settings > Marketplace > Add from link** and paste `https://github.com/andresruizs/chint-nb2-hass`. The first time you will have to accept a warning and connect your GitHub account.

   On Home Assistant 2026.10 use [HACS](https://hacs.xyz): add the same URL as a custom repository of type *Integration*. You can also copy `custom_components/chint_nb2` into your configuration's `custom_components` folder, but you will have to update it manually.
2. **Add the gateway.** The wizard tells you what to enter in it and adds it when it connects:

   [![Add CHINT NB2](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=chint_nb2)

   If the gateway is already connected to your broker, it appears on its own in **Settings > Devices & services**, usually within 5 minutes.

To remove it, delete the entry in **Devices & services** and then uninstall it from the Marketplace. The gateway will keep sending data to the broker until you change its configuration.

### Updates

New versions appear in **Settings > Updates**. To receive beta versions too, enable **Include pre-release versions** in the CHINT NB2 menu inside the Marketplace.

## Features

For each breaker:

- **Switch** to open and close.
- **Maintenance lock**, which keeps it open.
- **Measurements**: voltage, current, power, energy (valid for the Energy dashboard), frequency and power factor. On three-phase models, voltage and current per phase.
- **Trip event** with its cause and whatever the gateway sends at the moment of tripping (voltage, current, leakage…), for automations.
- **Automatic reclosing**, optional and disabled by default. [How it works](#automatic-reclosing).
- **Diagnostics**: active fault, manual mode, voltage lockout, last event, last operation, operation count and temperature.
- **Buttons** to identify it (its LED blinks) and synchronise its clock.

For the gateway: restart it, search for new breakers, see its IP and change how often it sends measurements (applied when it restarts). It also stores [schedules](#schedules).

On the SMG-WL1SR, also the **network mode**: Wi-Fi with 4G backup, Wi-Fi only or 4G only. Restart the gateway after changing it. With the broker on your local network, 4G cannot act as backup because the gateway cannot reach it from outside. That is why **4G only** is rejected in that case.

The integration infers from the model code whether the breaker is NB2LE and its rating: on NB2LE breakers the leakage current and leakage trips are enabled by default, and the device shows its model (for example, **NB2LE-40ZT C16**). On NB2 breakers without residual current protection they do not appear. Unknown model codes show them disabled just in case; enable them if your breaker has residual current protection. If you already had these entities created and disabled from an older version, enable them once manually. Reactive and apparent power, and per-phase power and power factor, are also disabled by default.

Trips and state changes arrive immediately. Measurements are read every 30 seconds; you can change that in the integration options.

### Schedules

To turn a circuit on or off at a set time **even when Home Assistant is off**. In **Settings > Devices & services > CHINT NB2**, click **Add schedule**. With Home Assistant always running, an automation does the same and is more flexible.

- **Caution when turning on.** If the breaker trips due to a fault while Home Assistant is off, the gateway will turn it on again at the scheduled time. While Home Assistant is running, turn-on schedules are removed from the gateway while the breaker remains tripped or locked.
- A schedule never unlocks a breaker.
- Supports up to 10 schedules per breaker. They replace any schedules that breaker already had in the gateway.
- The gateway does not understand weekdays or daylight saving time, so the integration sends it the specific days for the next four weeks and renews them. **If Home Assistant stays off longer**, schedules for individual days will run on the wrong days.
- The gateway gets its time from the internet. Without internet, it may lose the time when powered off.
- Removing the integration deletes them from the gateway. If the gateway is not connected at that moment, it keeps them and they must be deleted by resetting it.

### Automatic reclosing

If you enable it on a breaker, the integration closes it again after some trips:

- **Three attempts maximum**, after 30 seconds, 1 minute and 3 minutes from each trip. If it keeps tripping, it stays open and a repair notice appears in **Settings > Repairs**.
- **The count resets** after 10 minutes closed without tripping, or when you close it from Home Assistant.
- **Only recloses** after overvoltage, undervoltage, overload, overtemperature, phase failure or out-of-range frequency.
- **Never recloses** after leakage, short circuit, test, voluntary opening or an unknown cause, nor if it is locked or in manual mode.
- **Does not reclose either** if it was already open when Home Assistant started.

It only appears on breakers that record the cause of their last operation, because on the others a short circuit could go unnoticed. The tested NB2LE-40ZT breakers do not publish `ChangeR`/`ChangeT`, so they do not offer this entity. It needs Home Assistant and the broker to be running.

> Enable it only where an unexpected closing is not dangerous. Do not use it on circuits with machinery, or on any circuit where someone may be working.

### Example: trip notification

```yaml
triggers:
  - trigger: state
    entity_id: event.nb2_000009_trip
    not_from: unavailable
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.state not in ['unknown', 'unavailable'] }}"
actions:
  - action: notify.notify
    data:
      message: "A breaker tripped: {{ trigger.to_state.attributes.event_type }}"
```

## Security

- **Never unlocks a breaker on its own.** If it is locked, or its lock cannot be read, the close command fails. It must be explicitly unlocked.
- **Only locks a breaker that is already open**, so locking does not cut power.
- **Reads the state before every operation** and waits for the breaker to confirm the change. If it does not confirm, the action fails.
- **Does not close anything on its own**, unless you enable [automatic reclosing](#automatic-reclosing) or create turn-on [schedules](#schedules).
- Remote locking **does not replace** a physical lock when working on a circuit.
- **Use a dedicated MQTT user** for the gateway, with permissions only on `dev/gw/<serial>/#`. Anyone able to write there can operate the breakers and read the Wi-Fi password. The gateway documentation does not mention TLS encryption, so do not expose the broker to the internet.

## Limitations

- A gateway only supports one broker. To use it with another platform too you need a broker bridge.
- Protection thresholds cannot be viewed or changed, nor can the leakage test be triggered: they are not among the data published by the gateway.
- Model and rating are inferred from the model code. Verified models show their full name (for example, NB2LE-40ZT C16); other codes show the product and rating if recognised, or just NB2 if the code is undocumented.
- NB2LE-40ZT breakers do not publish `ChangeR`/`ChangeT`, so they have no last operation or automatic reclosing entity.
- When tripping with the TEST button on an NB2LE-40ZT, the gateway sends the leakage current (about 50 mA), but the event's voltage, current and frequency arrive as 0.
- Negative exported power and real 4G mode with a cloud broker have not been tested in a real installation.
- Up to 16 breakers per gateway, according to the manual.

## Troubleshooting

| Symptom | What to check |
|---|---|
| The gateway does not appear or does not respond | It must use the same broker as Home Assistant. Its IoT LED blinks slowly when connected |
| "No breakers" | The communication cable, and press **Search for breakers** on the gateway page |
| "Manual mode" | The breaker's MAN/AUTO selector |
| Voltage, current or power unknown | At least one breaker needs voltage so the integration can tell in which unit the gateway sends values |
| Event times unknown or shifted | Press **Synchronise clock**. If you changed the gateway time zone, restart it and reload the integration |

To report an error, attach the integration diagnostics. They do not include serial numbers or passwords.

## Development

Tests need Linux (or WSL/Docker) and Python 3.14:

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check . && mypy && pytest
```

The protocol lives in `custom_components/chint_nb2/gateway`, which does not depend on Home Assistant.

## License

The code is licensed under [MIT](LICENSE). The CHINT brand and logo belong to their owner, are used with permission and are not included in that license.
