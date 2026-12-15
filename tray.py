"""Only the Tk event loop may touch the application window."""

from pathlib import Path
from threading import Thread

from PIL import Image
from pystray import Icon, Menu, MenuItem


class Tray:
    """Relay Windows tray menu actions to the Tk thread."""

    def __init__(self, events):
        """Start the tray thread with events as its outgoing UI queue."""
        self.events = events
        self.ready = False
        self.paused = False
        self.running = False
        self.icon = Icon(
            "RHM-Aanitalkoot",
            Image.open(Path(__file__).with_name("voice.ico")),
            "Äänitalkoot",
            Menu(
                MenuItem("Näytä Äänitalkoot", lambda: events.put("show"), default=True),
                MenuItem(
                    lambda _: "Jatka" if self.paused else "Tauko",
                    lambda: events.put("pause"),
                    enabled=lambda _: self.running,
                ),
                Menu.SEPARATOR,
                MenuItem("Sulje sovellus", lambda: events.put("exit")),
            ),
        )
        Thread(target=self.run, daemon=True).start()

    def run(self):
        """Run the native icon loop and notify Tk even if startup fails."""

        def setup(icon):
            """Publish the supplied icon before allowing Tk to hide its window."""
            try:
                icon.visible = True
                self.events.put("tray-ready")
            except Exception:
                icon.stop()

        try:
            self.icon.run(setup)
        finally:
            self.events.put("tray-closed")

    def update(self, running, paused, count, status):
        """Mirror running and paused flags, lifetime count text and current status."""
        self.running, self.paused = running, paused
        if self.ready:
            self.icon.title = f"Äänitalkoot · {count} luotu · {status}"[:62]
            self.icon.update_menu()

    def close(self):
        """Stop the tray loop if the icon reached the ready state."""
        if self.ready:
            self.icon.stop()
