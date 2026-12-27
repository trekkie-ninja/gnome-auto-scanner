"""Work around dbus-next treating EAGAIN as a fatal write error."""

from __future__ import annotations

import array
import socket

from gnome_auto_scanner.logutil import get_logger

log = get_logger()
_PATCHED = False


def harden_dbus_next_writer() -> None:
    """Retry non-blocking D-Bus writes instead of dropping the tray connection."""
    global _PATCHED
    if _PATCHED:
        return
    from dbus_next.aio import message_bus

    def write_callback(self):
        try:
            while True:
                if self.buf is None:
                    if self.messages.qsize() == 0:
                        self.loop.remove_writer(self.fd)
                        return
                    buf, unix_fds, fut = self.messages.get_nowait()
                    self.unix_fds = unix_fds
                    self.buf = memoryview(buf)
                    self.offset = 0
                    self.fut = fut

                try:
                    if self.unix_fds and self.negotiate_unix_fd:
                        ancdata = [
                            (
                                socket.SOL_SOCKET,
                                socket.SCM_RIGHTS,
                                array.array("i", self.unix_fds),
                            )
                        ]
                        self.offset += self.sock.sendmsg([self.buf[self.offset :]], ancdata)
                        self.unix_fds = None
                    else:
                        self.offset += self.sock.send(self.buf[self.offset :])
                except BlockingIOError:
                    return

                if self.offset >= len(self.buf):
                    self.buf = None
                    message_bus._future_set_result(self.fut, None)
                else:
                    return
        except Exception as exc:
            message_bus._future_set_exception(self.fut, exc)
            self.bus._finalize(exc)

    message_bus._MessageWriter.write_callback = write_callback
    _PATCHED = True
    log.debug("patched dbus-next writer to retry EAGAIN")
