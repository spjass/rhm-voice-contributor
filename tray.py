"""Only the Tk event loop may touch the application window."""
from pathlib import Path
from threading import Thread
from PIL import Image
from pystray import Icon, Menu, MenuItem


class Tray:
    def __init__(self, events):
        self.events = events
        self.ready = False
        self.paused = False
        self.running = False
        self.icon = Icon("RHM-Aanitalkoot", Image.open(Path(__file__).with_name("voice.ico")),
                         "Äänitalkoot", Menu(
                             MenuItem("Näytä Äänitalkoot",lambda:events.put("show"),default=True),
                             MenuItem(lambda _: "Jatka" if self.paused else "Tauko",
                                      lambda:events.put("pause"),enabled=lambda _:self.running),
                             Menu.SEPARATOR,
                             MenuItem("Sulje sovellus",lambda:events.put("exit"))))
        Thread(target=self.run,daemon=True).start()

    def run(self):
        def setup(icon):
            try:
                icon.visible=True
                self.events.put("tray-ready")
            except Exception:
                icon.stop()
        try:
            self.icon.run(setup)
        finally:
            self.events.put("tray-closed")

    def update(self, running, paused, count, status):
        self.running, self.paused = running, paused
        if self.ready:
            self.icon.title=f"Äänitalkoot · {count} luotu · {status}"[:62]
            self.icon.update_menu()

    def close(self):
        if self.ready:
            self.icon.stop()
