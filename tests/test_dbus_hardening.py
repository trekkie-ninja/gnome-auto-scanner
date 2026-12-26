import socket

from gnome_auto_scanner.dbus_hardening import harden_dbus_next_writer


class FakeSock:
    def __init__(self) -> None:
        self.calls = 0

    def send(self, data):
        self.calls += 1
        if self.calls == 1:
            raise BlockingIOError(11, "Resource temporarily unavailable")
        return len(data)

    def sendmsg(self, data, ancdata):
        return self.send(data[0])


class FakeLoop:
    def __init__(self) -> None:
        self.removed = False

    def remove_writer(self, fd) -> None:
        self.removed = True

    def add_writer(self, fd, callback) -> None:
        return None


class FakeBus:
    def __init__(self) -> None:
        self.finalized = False

    def _finalize(self, err=None) -> None:
        self.finalized = True


def test_eagain_does_not_finalize_dbus_connection():
    harden_dbus_next_writer()
    from dbus_next.aio import message_bus

    writer = message_bus._MessageWriter.__new__(message_bus._MessageWriter)
    writer.messages = __import__("asyncio").Queue()
    writer.negotiate_unix_fd = False
    writer.bus = FakeBus()
    writer.sock = FakeSock()
    writer.loop = FakeLoop()
    writer.buf = memoryview(b"hello")
    writer.fd = 1
    writer.offset = 0
    writer.unix_fds = None
    writer.fut = None

    writer.write_callback()
    assert writer.bus.finalized is False
    writer.write_callback()
    assert writer.sock.calls == 2
    assert writer.bus.finalized is False
    _ = socket.SOL_SOCKET
