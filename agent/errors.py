"""Exceptions shared by all modules (taken over from the exercise repository)."""


class RunAborted(Exception):
    """Ends one model run. The user gets the message; the bot keeps running."""


class ConfigError(Exception):
    """A setting is missing or invalid. Stops the program at start."""


class RateLimited(Exception):
    """The model endpoint answered HTTP 429; `wait_s` is how long until the limit resets."""

    def __init__(self, wait_s: float, detail: str):
        super().__init__(detail)
        self.wait_s = wait_s


class ModelError(Exception):
    """A model call failed.

    transient:    trying again may help (5xx, network, garbled response)
    parse_failed: the model produced output the endpoint could not parse (HTTP 400)
    """

    def __init__(self, message: str, transient: bool = False, parse_failed: bool = False):
        super().__init__(message)
        self.transient = transient
        self.parse_failed = parse_failed


class ToolError(Exception):
    """A tool failed. The message is passed to the model as the tool result; the run goes on."""


class Refused(Exception):
    """A domain action was refused (rule, stale proposal, unknown name). The message is for the user."""
