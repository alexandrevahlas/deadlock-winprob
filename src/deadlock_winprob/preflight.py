"""What is checked before a match is opened, so that a mistake shows before one of the few new matches of the
hour is taken."""

import errno
import os
import socket

from deadlock_winprob.delivery import StreamSettings, load_stream_settings
from deadlock_winprob.files import reason
from deadlock_winprob.swings import SwingConfig, load_config


class WatchError(RuntimeError):
    """A problem the user can fix; the message says what to do."""


def port_problem(port: int, option: str, error: Exception) -> str:
    if isinstance(error, OSError) and error.errno == errno.EADDRINUSE:
        return f"port {port} is used by another program: close it, or choose another port with {option}."
    return f"port {port} cannot be used ({reason(error)}): choose another port with {option}."


def check_port_number(port: int, option: str) -> None:
    """Linux does not refuse a number that is too large: it takes another port."""
    if not 0 <= port <= 65535:
        raise WatchError(f"port {port} does not exist: choose one from 0 to 65535 with {option}.")


def check_port(port: int) -> None:
    """Fail before a spectate is taken, not after."""
    check_port_number(port, "--port")
    for family, kind, _, _, address in socket.getaddrinfo("localhost", port, type=socket.SOCK_STREAM):
        with socket.socket(family, kind) as s:
            if os.name == "posix":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the server does
            try:
                s.bind(address)
            except OSError as error:
                if error.errno == errno.EADDRNOTAVAIL:
                    continue  # this computer has no such address (no IPv6), and the server skips it too
                raise WatchError(port_problem(port, "--port", error)) from error


def read_configs() -> tuple[SwingConfig, StreamSettings]:
    """The two config files. A mistake in them must show before a spectate is taken."""
    try:
        return load_config(), load_stream_settings()
    except (OSError, ValueError, TypeError) as error:
        raise WatchError(f"a file in config/ has a mistake: {error}") from error
