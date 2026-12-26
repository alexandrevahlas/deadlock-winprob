"""A live-events server the test controls, on a free port. The program under test asks for it at its usual
address (localhost:3000), which `use` sends here: no test may reach a real one."""

import json
import queue
import socket
import threading
import urllib.error
import urllib.request
from contextlib import nullcontext, suppress

from deadlock_winprob.live_events import DEFAULT_SERVER

HEADERS = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"


class LiveServer:
    def __init__(self) -> None:
        self.urls: list[str] = []  # one for each request it got
        self.asked: list[str] = []  # what Valve was asked directly
        self.next: list[list] = []  # what the next connections send first
        self.unavailable = ""  # the reason, while Valve does not give it the match
        self.answers = True  # False: it takes the request and says nothing, as while it waits for Valve
        self.port = 0
        self.connections: list[tuple[socket.socket, queue.Queue]] = []
        self.start()

    def start(self) -> None:
        self.listener = socket.create_server(("127.0.0.1", self.port))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.accept, args=(self.listener,), daemon=True).start()

    def accept(self, listener: socket.socket) -> None:
        while True:
            try:
                connection = listener.accept()[0]
            except OSError:
                return  # stopped
            threading.Thread(target=self.answer, args=(connection,), daemon=True).start()

    def answer(self, connection: socket.socket) -> None:
        with suppress(OSError):  # it was cut
            request = connection.recv(65536).decode()
            self.urls.append(request.split(" ")[1])
            events: queue.Queue = queue.Queue()
            self.connections.append((connection, events))
            if not self.answers:
                return
            if self.unavailable:
                body = json.dumps({"status": 500, "error": f"Internal server error: {self.unavailable}"}).encode()
                head = b"HTTP/1.1 500 Internal Server Error\r\nConnection: close\r\nContent-Length: %d\r\n\r\n"
                connection.sendall(head % len(body) + body)
                connection.close()
                return
            connection.sendall(HEADERS)
            for event in self.next.pop(0) if self.next else []:
                self.write(connection, event)
            while True:
                self.write(connection, events.get())

    def write(self, connection: socket.socket, event) -> None:
        body = f"event: {event.name}\ndata: {event.data}\n\n".encode()
        connection.sendall(b"%x\r\n%s\r\n" % (len(body), body))

    def send(self, *events) -> None:
        for event in events:
            self.connections[-1][1].put(event)

    def cut(self) -> None:
        """Drop every connection."""
        for connection, _ in self.connections:
            with suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)
            connection.close()

    def stop(self) -> None:
        """As a container that stops: nothing answers any more."""
        with suppress(OSError):
            self.listener.shutdown(socket.SHUT_RDWR)
        self.listener.close()
        self.cut()

    def use(self, monkeypatch) -> None:
        real = urllib.request.urlopen

        def urlopen(url, *args, **more):
            if isinstance(url, urllib.request.Request):  # Valve is asked if it has the match
                assert url.get_method() == "HEAD" and url.full_url.startswith(
                    "http://dist1-ord1.steamcontent.com/tv/"
                ), url.full_url
                self.asked.append(url.full_url)
                if "404 Not Found" in self.unavailable:
                    raise urllib.error.HTTPError(url.full_url, 404, "Not Found", {}, None)
                return nullcontext()
            assert isinstance(url, str) and url.startswith(DEFAULT_SERVER), f"a request to {url}"
            return real(url.replace(DEFAULT_SERVER, f"http://127.0.0.1:{self.port}", 1), *args, **more)

        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
