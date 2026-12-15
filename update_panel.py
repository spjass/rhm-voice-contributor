"""Nonblocking release checks with an idle-only restart on the Tk thread."""

import tkinter as tk
from threading import Thread
from tkinter import ttk

import updates


class UpdatePanel:
    """Manage one package's automatic and user-requested updates."""

    def __init__(self, app, current):
        """Attach the tab to app. A source checkout has no installed version."""
        self.app = app
        self.current = current
        self.release = None
        self.ready = None
        self.busy = False
        self.requested = False
        self.after_id = None
        frame = ttk.Frame(app.book, padding=22)
        self.frame = frame
        app.book.add(frame, text="Päivitykset")
        ttk.Label(
            frame,
            text=f"Äänitalkoot  ·  {current or 'lähdekoodiversio'}",
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w")
        self.status = tk.StringVar()
        self.notes = tk.StringVar()
        ttk.Label(frame, textvariable=self.status, wraplength=460).pack(anchor="w", pady=12)
        ttk.Label(frame, textvariable=self.notes, wraplength=460).pack(anchor="w")
        if not current:
            self.status.set("Lähdekoodiversio päivitetään käsin.")
            return
        self.auto = tk.BooleanVar(value=updates.marker("manual") != "1")
        ttk.Checkbutton(
            frame,
            text="Asenna päivitykset automaattisesti",
            variable=self.auto,
            command=self.toggle,
        ).pack(anchor="w", pady=(18, 6))
        ttk.Label(
            frame,
            wraplength=460,
            text="Sovellus tarkistaa päivitykset GitHubista käynnistyessä. "
            "Päivitys odottaa, että lopetat äänityksen, ja avaa sovelluksen uudelleen. "
            "Kirjautuminen, asetukset ja historia säilyvät.",
        ).pack(anchor="w")
        bar = ttk.Frame(frame)
        bar.pack(anchor="w", pady=20)
        self.refresh = ttk.Button(bar, text="Tarkista päivitykset", command=self.check)
        self.refresh.pack(side="left", padx=(0, 8))
        self.install = ttk.Button(bar, text="Päivitä nyt", command=self.manual, state="disabled")
        self.install.pack(side="left")
        app.root.after(500, self.check)

    def toggle(self):
        """Persist the preference independently from the user's resource limits."""
        try:
            updates.write_marker(updates.SLOTS / "manual", "0" if self.auto.get() else "1")
        except OSError:
            self.auto.set(not self.auto.get())
            self.status.set("Valintaa ei voitu tallentaa. Tarkista kansion kirjoitusoikeus.")
            return
        self.schedule()

    def background(self, kind, work):
        """Run work without Tk calls and return the tagged result via the app queue."""
        self.busy = True
        self.refresh.configure(state="disabled")
        self.install.configure(state="disabled")

        def run():
            try:
                result = work()
            except Exception:
                result = None
            self.app.events.put(("update", (kind, result)))

        Thread(target=run, daemon=True).start()

    def check(self):
        """Check the signature and release notes without blocking startup."""
        if self.busy or self.app.ended:
            return
        self.cancel_timer()
        self.release = self.ready = None
        self.requested = False
        self.status.set("Tarkistetaan päivityksiä…")
        self.notes.set("")
        self.background("check", updates.check)

    def receive(self, kind, result):
        """Handle a completed check or staging operation on the UI thread."""
        self.busy = False
        self.refresh.configure(state="normal")
        if result is None:
            self.requested = False
            self.status.set(
                "Päivitys ei onnistunut. Nykyinen versio säilyi. Tarkista yhteys ja yritä uudelleen."
            )
            return
        if kind == "check":
            info, raw = result
            if updates.version(info["version"]) <= updates.version(self.current):
                self.status.set("Käytössäsi on uusin versio.")
                return
            self.app.book.tab(self.frame, text="Päivitys saatavilla")
            if not self.app.running and self.app.book.index("current") == 0:
                self.app.book.select(self.frame)
            self.notes.set("Versio " + info["version"] + "\n\n" + info["notes"])
            self.release = (info, raw)
        else:
            self.ready = result
            self.install.configure(state="normal")
            if self.requested or self.auto.get():
                self.advance()
                return
        self.install.configure(state="normal")
        self.schedule()

    def cancel_timer(self):
        """Cancel the pending idle check, if any."""
        if self.after_id is not None:
            self.app.root.after_cancel(self.after_id)
            self.after_id = None

    def manual(self):
        """Allow one explicit installation, including retrying a rolled-back version."""
        self.requested = True
        self.advance()

    def schedule(self):
        """Offer time to opt out before automatically installing a release."""
        self.cancel_timer()
        if self.busy or not self.release:
            return
        number = self.release[0]["version"]
        if not self.requested:
            if updates.marker("failed") == number:
                self.status.set("Uusi versio ei käynnistynyt. Edellinen versio palautettiin.")
                return
            if not self.auto.get():
                self.status.set("Päivitys on saatavilla.")
                return
        self.status.set("Päivitys alkaa 30 sekunnin kuluttua, kun äänitys on lopetettu.")
        self.app.root.title("Äänitalkoot · Päivitys saatavilla")
        self.after_id = self.app.root.after(30000, self.advance)

    def advance(self):
        """Recheck the idle gate both before downloading and before restarting."""
        self.cancel_timer()
        if self.busy or not self.release or self.app.ended or self.app.closing:
            return
        if self.app.running or self.app.signing_out:
            self.status.set("Päivitys odottaa. Lopeta käynnissä oleva ajo, kun olet valmis.")
            self.after_id = self.app.root.after(1500, self.advance)
            return
        if not self.ready:
            raw = self.release[1]
            self.status.set("Ladataan ja tarkistetaan muuttuneet tiedostot…")
            self.background("stage", lambda: updates.stage(raw, self.current))
            return
        try:
            updates.write_marker(updates.SLOTS / "pending", self.ready)
        except OSError:
            self.status.set("Päivitystä ei voitu tallentaa. Nykyinen versio säilyi.")
            return
        self.app.restart = True
        self.app.close()
