import threading
import time

from gnome_auto_scanner import notify


def test_send_notification_uses_worker_thread(monkeypatch):
    seen = {}

    def fake_send(title, body):
        seen["thread"] = threading.current_thread().name
        seen["title"] = title
        seen["body"] = body

    monkeypatch.setattr(notify, "_send_in_thread", fake_send)
    notify.send_notification("Scan saved", "doc.pdf")
    deadline = time.time() + 1
    while "title" not in seen and time.time() < deadline:
        time.sleep(0.01)
    assert seen["title"] == "Scan saved"
    assert seen["thread"] != threading.main_thread().name
