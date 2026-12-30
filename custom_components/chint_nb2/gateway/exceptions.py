"""Exceptions raised by the gateway client."""


class GatewayError(Exception):
    """Base class for every error of the gateway client."""


class GatewayConnectionError(GatewayError):
    """The request could not be published."""


class GatewayTimeoutError(GatewayError):
    """The gateway did not answer in time."""


class BreakerOfflineError(GatewayError):
    """The gateway cannot reach the device on the RS-485 bus."""


class CommandCancelledError(GatewayError):
    """The command was no longer wanted when its turn came."""


class CommandRejectedError(GatewayError):
    """The gateway or the device refused to write a value."""
