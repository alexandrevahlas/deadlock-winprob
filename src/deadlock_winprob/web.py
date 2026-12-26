"""One way to read a web page, for every service the program asks."""

import urllib.request
from collections.abc import Callable

Fetch = Callable[[str], bytes]


def fetch(url: str, timeout_s: float = 30) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "deadlock-winprob"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        return response.read()
