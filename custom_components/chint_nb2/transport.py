"""Connect the gateway client with the MQTT integration."""

import asyncio
from collections.abc import Callable
from typing import Final

from homeassistant.components import mqtt
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .gateway import DeviceUpdate, GatewayClient, GatewayConnectionError

SUBSCRIBE_TIMEOUT: Final = 10
_QOS: Final = 0


@callback
def async_create_client(
    hass: HomeAssistant,
    serial: str,
    on_report: Callable[[list[DeviceUpdate]], None] | None = None,
) -> GatewayClient:
    """Create a client that publishes through the MQTT integration."""

    async def publish(topic: str, payload: str) -> None:
        try:
            await mqtt.async_publish(hass, topic, payload, qos=_QOS)
        except HomeAssistantError as err:
            raise GatewayConnectionError(str(err)) from err

    return GatewayClient(serial, publish, on_report)


async def async_subscribe(hass: HomeAssistant, client: GatewayClient) -> CALLBACK_TYPE:
    """Deliver the messages of the gateway to the client.

    Return once the broker has confirmed the subscriptions. Otherwise the answer
    to the first request could be lost.
    """
    subscriptions: list[CALLBACK_TYPE] = []
    monitors: list[CALLBACK_TYPE] = []
    confirmed = [asyncio.Event() for _ in client.topics]

    @callback
    def message_received(message: mqtt.ReceiveMessage) -> None:
        client.handle_message(message.topic, message.payload)

    @callback
    def unsubscribe() -> None:
        while subscriptions:
            subscriptions.pop()()

    try:
        for topic, event in zip(client.topics, confirmed, strict=True):
            subscriptions.append(
                await mqtt.async_subscribe(hass, topic, message_received, _QOS)
            )
            monitors.append(mqtt.async_on_subscribe_done(hass, topic, _QOS, event.set))
        async with asyncio.timeout(SUBSCRIBE_TIMEOUT):
            for event in confirmed:
                await event.wait()
    except (HomeAssistantError, TimeoutError) as err:
        unsubscribe()
        raise GatewayConnectionError("The MQTT broker is not available") from err
    except BaseException:
        unsubscribe()
        raise
    finally:
        for stop_monitor in monitors:
            stop_monitor()
    return unsubscribe


async def async_probe(hass: HomeAssistant, serial: str) -> None:
    """Check that a gateway answers. Raise GatewayError if it does not."""
    client = async_create_client(hass, serial)
    unsubscribe = await async_subscribe(hass, client)
    try:
        await client.get_breakers()
    finally:
        unsubscribe()
