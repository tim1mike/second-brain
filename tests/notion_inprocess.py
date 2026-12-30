"""Запуск без bind: python3 -B -m tests.notion_inprocess. Только HTTP в памяти."""
import http.client
import http.server
import io
import unittest
from unittest.mock import patch

from tests import test_notion


class Server:
    server_port = 8080
    current = None

    def __init__(self, address, handler):
        self.handler = handler
        Server.current = self

    def serve_forever(self):
        pass

    def server_close(self):
        Server.current = None

    def shutdown(self):
        pass


class Wire:
    def __init__(self):
        self.request = io.BytesIO()

    def sendall(self, data):
        self.request.write(data)

    def close(self):
        pass

    def makefile(self, *args, **kwargs):
        out = io.BytesIO()
        data = self.request.getvalue()

        class Local:
            def makefile(self, mode, *args):
                return io.BytesIO(data)

            def sendall(self, chunk):
                out.write(chunk)

        Server.current.handler(Local(), ("127.0.0.1", 1234), Server.current)
        return io.BytesIO(out.getvalue())


def connect(client):
    if client.host != "127.0.0.1":
        raise RuntimeError("Only in-process Notion fixtures are supported")
    client.sock = Wire()


if __name__ == "__main__":
    with patch.object(http.server, "HTTPServer", Server), patch.object(http.client.HTTPConnection, "connect", connect):
        unittest.main(module=test_notion)
