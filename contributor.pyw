"""Foreground volunteer application. Closing the window ends participation."""

import json
import os
import sqlite3
import sys
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from tkinter import ttk

from client import can_run, endpoint
from dashboard import Dashboard, PhaseTimes, progress
from desktop import HAS_IDLE, MAC, WINDOWS, data_dir, idle, on_ac, signal_running
from device import SERVER, KeyringVault, Vault, logout
from totals import Totals

if WINDOWS:
    from tray import Tray


class Contributor:
    """Own the Tk window, user consent and transitions between worker sessions."""

    def __init__(self, root):
        """Restore the local session and check the account before enabling generation."""
        self.root = root
        self.restart = False
        root.title("Retro Hockey Manager   /   Äänitalkoot")
        if WINDOWS:
            root.iconbitmap(str(Path(__file__).with_name("voice.ico")))
        root.resizable(False, False)
        if WINDOWS:
            ttk.Style(root).theme_use("vista")
        elif MAC:
            # Put the extra space inside the controls so it receives clicks.
            style = ttk.Style(root)
            style.configure("TButton", padding=(4, 6))
            style.configure("TCheckbutton", padding=(4, 8))
            style.configure("TNotebook.Tab", padding=(16, 7, 16, 6))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.thread = None
        self.stop = Event()
        self.paused = Event()
        self.events = Queue()
        directory = data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        self.totals = Totals(directory / "counts.sqlite")
        self.tray = Tray(self.events) if WINDOWS else None
        self.running = False
        self.count = 0
        self.closing = False
        self.idle_only = tk.BooleanVar(value=False)
        self.release_gpu = tk.BooleanVar(value=False)
        self.idle_only.trace_add("write", lambda *_: self.release_gpu.set(self.idle_only.get()))
        self.mode = tk.StringVar(value="")
        self.auto_retry = tk.BooleanVar(value=False)
        self.ac_only = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Ei käynnissä")
        self.created = tk.StringVar()
        self.sent = tk.StringVar()
        self.current = tk.StringVar()
        self.speed = tk.StringVar(value="—")
        self.update_counts()
        self.ended = False
        self.book = ttk.Notebook(root)
        self.book.pack(fill="both", expand=True)
        pane = ttk.Frame(self.book, padding=18)
        self.book.add(pane, text="Yleiskatsaus")
        pane.columnconfigure(1, weight=1)
        self._build_header(pane)
        self._build_preferences(pane)
        self._build_actions(pane)
        self.vault = Vault() if WINDOWS else KeyringVault()
        self.signing_out = False
        self.dashboard = Dashboard(self.book, pane, directory, self.events.put)
        from update_panel import UpdatePanel

        self.updates = UpdatePanel(self, globals().get("installed_version"))
        self.permission = directory / "remote-generation.json"
        self.checking = False
        self.standby = False
        self.restore(resume=True)
        self.check_campaign()
        root.after(200, self.poll)

    def _build_header(self, pane):
        """Bind the overview pane to aggregate counts and the current status."""
        header = tk.Frame(pane, bg="#10283c", padx=20, pady=14)
        header.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 12))
        tk.Label(
            header,
            text="RETRO HOCKEY MANAGER    /    ÄÄNITALKOOT",
            bg="#10283c",
            fg="#72ecd4",
            font=("Segoe UI", 10, "bold"),
        ).grid(row=0, column=0, columnspan=4, sticky="w")
        for i, (label, var) in enumerate(
            [
                ("Luotu yhteensä", self.created),
                ("Tällä ajolla", self.current),
                ("Lähetetty yhteensä", self.sent),
                ("Äänitteitä/h", self.speed),
            ]
        ):
            header.columnconfigure(i, weight=1)
            tk.Label(
                header, textvariable=var, bg="#10283c", fg="white", font=("Segoe UI", 23, "bold")
            ).grid(row=1, column=i, sticky="w")
            tk.Label(header, text=label, bg="#10283c", fg="#c7dce9", font=("Segoe UI", 10)).grid(
                row=2, column=i, sticky="w"
            )
        ttk.Label(
            pane,
            textvariable=self.status,
            wraplength=525,
            font=("Segoe UI", 10, "bold"),
            foreground="#126856"
            if WINDOWS
            else ttk.Style(self.root).lookup("TLabel", "foreground") or "black",
        ).grid(row=1, column=0, columnspan=3, pady=(0, 12), sticky="w")
        if MAC:
            # Keep controls still when short status messages wrap to two lines.
            pane.rowconfigure(1, minsize=46)

    def _build_preferences(self, pane):
        """Add pre-run choices to pane and remember which widgets to hide during work."""
        self.inputs = []
        ttk.Label(pane, text="Kalervo Katiskaranta   ·   " + SERVER, wraplength=515).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=4
        )
        ttk.Label(
            pane,
            wraplength=515,
            justify="left",
            text=(
                "Käynnistämällä hyväksyt näytönohjaimen, sähkön ja verkon käytön Retro Hockey Managerin "
                "kaupalliseen selostukseen. Sovellus hakee Kalervon ääninäytteen ja seuraavat tekstit "
                "automaattisesti. Yhteisen jonon äänet tallennetaan äänikirjastoon. "
                "Resurssitiedot pysyvät koneellasi. Laskenta jatkuu myös akulla, ellet rajaa sitä."
            ),
        ).grid(row=3, column=0, columnspan=3, pady=10, sticky="w")
        self.choices = choices = ttk.Frame(pane)
        choices.grid(row=5, column=0, columnspan=3, sticky="w")
        ttk.Label(choices, text="Valitse jono").pack(side="left", padx=(0, 10))
        self.modes = {}
        for mode, title in (
            ("shared", "Yhteinen jono ja omat otot"),
            ("private", "Vain omat generoinnit (ylläpitäjä)"),
        ):
            button = ttk.Radiobutton(
                choices, text=title, variable=self.mode, value=mode, command=self._update_start
            )
            button.pack(side="left", padx=(0, 6))
            self.modes[mode] = button
            self.inputs.append(button)
        self.remote = tk.BooleanVar(value=False)
        self.remote_box = ttk.Checkbutton(
            pane, text="Salli omat etägeneroinnit", variable=self.remote, command=self._toggle_remote
        )
        self.remote_box.grid(row=7, column=0, columnspan=3, sticky="w")
        self.remote_help = ttk.Label(
            pane, wraplength=515,
            text="Avoin sovellus tarkistaa omat studiotyöt 5 sekunnin välein ja käynnistää ne "
            "automaattisesti. Lupa ja käyttörajat säilyvät tällä laitteella. Lopeta peruu luvan.",
        )
        self.remote_help.grid(row=8, column=0, columnspan=3, sticky="w")
        self.admin_controls = (choices, self.remote_box, self.remote_help)
        options = ttk.Frame(pane)
        options.grid(row=6, column=0, columnspan=3, sticky="w")
        for text, var in (
            ("Vain kun kone on ollut käyttämättä 5 minuuttia", self.idle_only),
            ("Vapauta GPU-muisti tauon aikana", self.release_gpu),
            ("Vain verkkovirralla", self.ac_only),
            ("Yritä automaattisesti uudelleen, jos generointi keskeytyy", self.auto_retry),
        ):
            if var is self.idle_only and not HAS_IDLE:
                continue
            box = ttk.Checkbutton(options, text=text, variable=var)
            box.pack(anchor="w", pady=1 if MAC else 4)
            self.inputs.append(box)
        self.settings = [
            widget for widget in pane.grid_slaves() if 2 <= widget.grid_info()["row"] <= 8
        ]

    def _update_start(self):
        """Require a fresh choice on each run, even after an automatic update."""
        allowed = not (self.checking or self.running or self.signing_out) and (
            not self.can_start or self.mode.get() in self.modes
        )
        self.start_button.configure(state="normal" if allowed else "disabled")

    def _build_actions(self, pane):
        """Configure run controls and platform-specific window actions in pane."""
        self.mode_label = ttk.Label(pane, font=("Segoe UI", 12, "bold"))
        controls = ttk.Frame(pane)
        controls.grid(row=9, column=0, columnspan=3, sticky="w", pady=8 if MAC else 16)
        self.start_button = ttk.Button(controls, text="Hyväksy ja käynnistä", command=self.start)
        self.pause_button = ttk.Button(controls, text="Tauko", command=self.pause, state="disabled")
        self.stop_button = ttk.Button(
            controls, text="Lopeta", command=self.cancel, state="disabled"
        )
        for button in (self.start_button, self.pause_button, self.stop_button):
            button.pack(side="left", padx=(0, 8))
        self.hide_button = ttk.Button(
            controls, text="Piilota ilmaisinalueelle", command=self.hide, state="disabled"
        )
        if WINDOWS:
            self.hide_button.pack(side="left")
        else:
            self.hide_button.configure(text="Pienennä", command=self.root.iconify, state="normal")
            self.hide_button.pack(side="left")
        account = ttk.Frame(pane)
        account.grid(row=10, column=0, columnspan=3, sticky="w")
        ttk.Button(account, text="Hallitse laitteita", command=self.manage_devices).grid(
            row=0, column=0, padx=(0, 8)
        )
        self.signout = ttk.Button(account, text="Kirjaudu ulos", command=self.sign_out)
        self.signout.grid(row=0, column=1)

    def manage_devices(self):
        """Open account management without a pairing callback or desktop credentials."""
        url = SERVER + "/voice-contributor"
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        self.status.set(f"Avaa selaimessa {url}")

    def check_campaign(self):
        """Poll public availability once per minute without blocking Tk."""
        if self.ended:
            return
        if not self.signing_out:

            def check():
                """Read the campaign in a background thread and queue its result."""
                from worker import availability_error, campaign

                try:
                    self.events.put(("progress", campaign(endpoint(SERVER))))
                except Exception as error:
                    self.events.put(("availability_error", availability_error(error)))

            Thread(target=check, daemon=True).start()
        self.root.after(60000, self.check_campaign)

    def finish_campaign(self):
        """Stop work and replace all controls with the final campaign message."""
        if self.ended:
            return
        self.ended = True
        self.stop.set()
        self.dashboard.controls.closed.set()
        self.book.pack_forget()
        frame = ttk.Frame(self.root, padding=32)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text="Äänitalkoot ovat päättyneet. Kiitos osallistumisesta!",
            font=("Segoe UI", 14, "bold"),
            wraplength=390,
        ).pack(pady=12)
        ttk.Button(frame, text="Sulje", command=self.close).pack()
        self.status.set("Äänitalkoot ovat päättyneet.")
        self.show()

    def restore(self, resume=False):
        """Check the saved device before exposing any administrator controls."""
        self.signout.grid_remove()
        self.can_start = False
        self.mode.set("")
        self.remote.set(False)
        self.admin_device = None
        self.saved_url = None
        self.standby = False
        for widget in self.admin_controls:
            widget.grid_remove()
        try:
            saved = self.vault.read()
        except Exception:
            self.status.set("Avaa käyttöjärjestelmän avainnippu ja käynnistä sovellus uudelleen.")
            self.start_button.configure(state="disabled")
            return
        if saved:
            self.saved_url = saved[0]
            self.signout.grid()
            self._check_role(resume)
        else:
            self.start_button.configure(text="Kirjaudu selaimessa")
            self._update_start()

    def _check_role(self, resume):
        self.checking = True
        self.signout.configure(state="disabled")
        if self.start_button.cget("text") == "Yritä uudelleen":
            self.status.set("Ei käynnissä")
        self.start_button.configure(text="Tarkistetaan kirjautumista…")
        self._update_start()

        def check():
            from worker import capabilities

            try:
                result = capabilities(endpoint(SERVER), self.vault)
            except Exception:
                result = None
            self.events.put(("capabilities", (result, resume)))

        self.thread = Thread(target=check, daemon=True)
        self.thread.start()

    def _apply_role(self, result, resume):
        self.checking = False
        if self.ended or self.closing:
            return
        self.signout.configure(state="normal")
        if result is None:
            self.status.set("Kirjautumista ei voitu tarkistaa. Yritä uudelleen tai kirjaudu ulos.")
            self.start_button.configure(text="Yritä uudelleen")
            self._update_start()
            return
        self.can_start = True
        if self.status.get() == "Ei käynnissä":
            self.status.set("Valmis aloittamaan")
        self.start_button.configure(text="Hyväksy ja käynnistä")
        if result["admin"]:
            self.admin_device = result["device"]
            for widget in self.admin_controls:
                widget.grid()
            self._restore_permission(resume)
        else:
            self.mode.set("shared")
        self._update_start()

    def _limits(self):
        return (self.idle_only, self.ac_only, self.release_gpu, self.auto_retry)

    def _restore_permission(self, resume):
        try:
            data = json.loads(self.permission.read_text(encoding="ascii"))
            if not isinstance(data, dict) or data.get("device") != self.admin_device:
                return
            limits = data.get("limits")
            if not isinstance(limits, list) or len(limits) != len(self._limits()) or not all(
                type(value) is bool for value in limits
            ):
                raise ValueError
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self.status.set("Etälupaa ei voitu tarkistaa. Etägenerointi ei käynnistynyt.")
            return
        self.remote.set(True)
        if resume:
            for var, value in zip(self._limits(), limits, strict=True):
                var.set(value)
            self._start_standby()

    def _start_standby(self):
        self.mode.set("private")
        self.standby = True
        self.start()

    def _toggle_remote(self):
        from updates import write_marker

        if not self.admin_device:
            self.remote.set(False)
            return
        try:
            if self.remote.get():
                data = {"device": self.admin_device, "limits": [v.get() for v in self._limits()]}
                write_marker(self.permission, json.dumps(data))
                self._start_standby()
            else:
                self.permission.unlink(missing_ok=True)
        except OSError:
            self.remote.set(not self.remote.get())
            self.status.set("Etälupaa ei voitu muuttaa. Tarkista kansion kirjoitusoikeus.")

    def _pair(self):
        self.running = True
        self.mode_label.configure(text="Kirjautuminen")
        self.stop.clear()
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")

        def pair():
            from worker import authorize

            try:
                authorize(endpoint(SERVER), self.vault, self.stop, self.events.put)
                self.events.put("Kirjautuminen onnistui.")
            except Exception:
                self.events.put("Kirjautuminen keskeytyi.")
            finally:
                self.events.put(None)

        self.thread = Thread(target=pair, daemon=True)
        self.thread.start()

    def sign_out(self):
        """Disable competing actions while the background thread revokes the login."""
        from worker import Connection

        if self.remote.get():
            self.remote.set(False)
            self._toggle_remote()
            if self.remote.get():
                return
        url = self.saved_url

        def revoke():
            """Report the logout result and always signal worker completion."""
            try:
                logout(url, self.vault, Connection)
                self.events.put("Kirjauduttu ulos.")
            except Exception:
                self.events.put(
                    "Uloskirjautuminen epäonnistui. Tarkista yhteys ja yritä uudelleen."
                )
            finally:
                self.events.put(None)

        self.signing_out = True
        self.stop.clear()
        self.signout.configure(state="disabled")
        self.start_button.configure(state="disabled")
        self.status.set("Kirjaudutaan ulos…")
        self.thread = Thread(target=revoke, daemon=True)
        self.thread.start()

    def update_counts(self):
        """Refresh lifetime totals and the current run's generation count."""
        created, sent = self.totals.read()
        self.created.set(str(created))
        self.sent.set(str(sent))
        self.current.set(str(self.count))

    def refresh_tray(self):
        """Mirror run state and status to the optional Windows tray icon."""
        if not self.tray:
            return
        self.tray.update(
            self.running and not self.stop.is_set(),
            self.paused.is_set(),
            self.created.get(),
            (self.mode_label.cget("text") + " · " if self.running else "") + self.status.get(),
        )

    def hide(self):
        """Withdraw the window only after the tray can restore it."""
        if self.tray.ready:
            self.root.withdraw()

    def show(self):
        """Restore the window and request focus on the Tk thread."""
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def start(self):
        """Capture the user's choices and launch a single background worker."""
        if self.ended or self.running or self.signing_out or self.checking:
            return
        if not self.can_start:
            if self.saved_url:
                self.restore()
            else:
                self._pair()
            return
        mode = self.mode.get()
        if mode == "private" and not self.admin_device:
            return
        if not self.can_start or mode not in self.modes:
            return
        self.count = 0
        self.update_counts()
        self.signout.configure(state="disabled")
        self.signout.grid_remove()
        self.dashboard.session_start = time.monotonic()
        self.dashboard.count = 0
        self.dashboard.parallel = 1
        self.dashboard.phases = PhaseTimes()
        self.dashboard.timings.set("")
        self.speed.set("—")
        self.running = True
        self.stop.clear()
        self.paused.clear()
        for item in self.inputs + [self.start_button]:
            item.configure(state="disabled")
        for widget in self.settings:
            widget.grid_remove()
        title = self.modes[mode].cget("text") if self.admin_device else "Yhteinen jono"
        self.mode_label.configure(text="Omat etägeneroinnit" if self.standby else title)
        self.mode_label.grid(row=5, column=0, columnspan=3, sticky="w")
        if mode == "private":
            self.dashboard.shared_progress(False)
        self.start_button.pack_forget()
        self.pause_button.configure(state="normal", text="Tauko")
        self.stop_button.configure(
            state="normal", text="Lopeta ja peru etälupa" if self.standby else "Lopeta"
        )
        self.status.set("Valmistellaan…")
        self.thread = Thread(
            target=self.run,
            args=(
                self.idle_only.get(),
                self.ac_only.get(),
                self.release_gpu.get(),
                self.auto_retry.get(),
                mode == "private",
                self.admin_device if self.standby else None,
            ),
            daemon=True,
        )
        self.thread.start()
        self.refresh_tray()

    def run(self, only_idle, only_ac, release_gpu, auto_retry, private_only, standby_device):
        """Forward an immutable snapshot of the session options to the worker.

        Args:
            only_idle: Require five minutes of desktop inactivity.
            only_ac: Require an external power source.
            release_gpu: Allow model unloading while paused.
            auto_retry: Resume recoverable interruptions without a new click.
            private_only: Request only studio work assigned to the administrator.
            standby_device: Device whose owner allowed remote work on this installation.

        Worker callbacks use threading events and the UI queue. They must never
        read Tk variables from this thread.
        """
        try:
            from worker import SetupError, UpdateRequired, run

            def ready():
                """Combine the stop flag with manual pause, inactivity and power rules."""
                return (
                    not self.stop.is_set()
                    and can_run(True, self.paused.is_set(), only_idle, not only_idle or idle())
                    and (not only_ac or on_ac())
                )

            def release_requested():
                """Detect pauses that warrant unloading the model, excluding duty-cycle waits."""
                return (
                    self.paused.is_set() or (only_idle and not idle()) or (only_ac and not on_ac())
                )

            run(
                endpoint(SERVER),
                self.vault,
                ready,
                self.stop,
                self.events.put,
                self.dashboard.controls,
                release_requested=release_requested if release_gpu else None,
                auto_retry=auto_retry,
                private_only=private_only,
                standby_device=standby_device,
            )
        except UpdateRequired as exc:
            self.events.put(("update_required", str(exc)))
        except SetupError as exc:
            self.events.put(str(exc))
        except PermissionError:
            self.events.put("Käyttöoikeus päättyi. Tarkista osallistumisoikeus pelissä.")
        except Exception as exc:
            self.events.put(
                "Ajo pysähtyi. Tarkista asennus ja yhteys. (" + type(exc).__name__ + ")"
            )
        finally:
            self.events.put(None)

    def cancel(self):
        """Signal cancellation and leave cleanup to the worker."""
        self.stop.set()
        self.status.set("Lopetetaan…")
        if self.standby:
            self.remote.set(False)
            self._toggle_remote()
        self.pause_button.configure(state="disabled")
        self.refresh_tray()

    def pause(self):
        """Toggle the manual pause while preserving the active session."""
        if not self.running or self.stop.is_set():
            return
        if self.paused.is_set():
            self.paused.clear()
            self.status.set("Jatketaan…")
            self.pause_button.configure(text="Tauko")
        else:
            self.paused.set()
            self.pause_button.configure(text="Jatka")
            self.status.set("Siirrytään tauolle…")

        self.refresh_tray()

    def close(self):
        """Wait for worker cleanup before closing SQLite connections and the window."""
        if self.signing_out:
            self.show()
            return
        self.stop.set()
        if self.running:
            self.closing = True
            self.status.set("Suljetaan turvallisesti…")
            return
        if self.tray:
            self.tray.close()
        self.dashboard.controls.closed.set()
        try:
            self.dashboard.flush()
        except sqlite3.Error:
            pass
        self.dashboard.history.db.close()
        self.totals.close()
        self.root.destroy()

    def _update_progress(self, data):
        """Apply a public mode or authenticated queue snapshot from data."""
        if data.get("mode") == "ended":
            self.finish_campaign()
            return
        if data.get("mode") == "paused":
            self.status.set(
                "Äänitalkoot ovat tauolla ottelun ajan."
                if data.get("pauseReason") == "match"
                else "Äänitalkoot ovat tauolla."
            )
        if "total" not in data:
            # During matches the coordinator skips the expensive queue count.
            if not self.running:
                self.dashboard.queue.set("Yhteinen jonotilanne näkyy kirjautumisen jälkeen.")
            return
        try:
            pct, text = progress(data)
            self.dashboard.bar.configure(value=pct)
            self.dashboard.queue.set(text)
            if data.get("username"):
                self.dashboard.user.set("Kirjautunut · " + str(data["username"]))
        except (KeyError, ValueError, TypeError):
            self.dashboard.queue.set("Jonotilanne ei ole saatavilla.")

    def _handle_update(self, kind, data):
        """Route a tagged update by kind and keep its data on the Tk thread."""
        if kind == "capabilities":
            self._apply_role(*data)
        elif kind == "update":
            self.updates.receive(*data)
        elif kind == "update_required":
            self.status.set(data)
            self.book.select(self.updates.frame)
            if self.updates.current:
                self.updates.check()
        elif kind == "availability_error" and not self.running:
            self.dashboard.queue.set(data)
        elif kind == "progress":
            self._update_progress(data)
        elif kind == "timing":
            self.dashboard.phases.record(*data)
            self.dashboard.timings.set(self.dashboard.phases.label(time.monotonic()))
        elif kind == "parallel":
            self.dashboard.parallel = data
        elif kind == "sample":
            try:
                self.dashboard.sample(data)
                self.speed.set(self.dashboard.speed.get())
            except sqlite3.Error:
                self.dashboard.reason.set("Historiaa ei voitu tallentaa.")

    def _finish_worker(self):
        """Restore controls after generation or logout. Return False if Tk was closed."""
        self.signing_out = False
        self.running = False
        self.dashboard.session_start = None
        self.dashboard.user.set("")
        if self.closing:
            self.close()
            return False
        if self.ended:
            return True
        self.mode_label.grid_remove()
        self.dashboard.shared_progress(True)
        for widget in self.settings:
            widget.grid()
        self.start_button.pack(side="left", padx=(0, 8), before=self.pause_button)
        for item in self.inputs + [self.start_button]:
            item.configure(state="normal")
        self.pause_button.configure(state="disabled")
        self.stop_button.configure(state="disabled", text="Lopeta")
        self.restore()
        if self.stop.is_set():
            self.status.set("Lopetettu")
        return True

    def _count(self, event):
        """Record one created or sent event and update the matching counters."""
        self.totals.add(event)
        if event == "created":
            self.count += 1
            self.dashboard.pending += 1
            self.dashboard.count += 1
        self.update_counts()

    def _handle_event(self, event):
        """Dispatch a queued event. Return False when the window no longer exists."""
        if event == "exit":
            self.close()
            return self.closing
        if event is None:
            return self._finish_worker()
        if event == "ended":
            self.finish_campaign()
        elif isinstance(event, tuple):
            self._handle_update(*event)
        elif event == "show":
            self.show()
        elif event == "pause":
            self.pause()
        elif event == "tray-ready":
            self.tray.ready = True
            self.hide_button.configure(state="normal")
        elif event == "tray-closed":
            self.tray.ready = False
            self.hide_button.configure(state="disabled")
            self.show()
        elif event in ("created", "sent"):
            self._count(event)
        else:
            self.status.set(event)
        return True

    def poll(self):
        """Drain pending events on the Tk thread and schedule the next poll."""
        while True:
            try:
                event = self.events.get_nowait()
            except Empty:
                break
            if not self._handle_event(event):
                return
            if self.restart:
                return
            self.refresh_tray()
        self.root.after(300, self.poll)


if __name__ == "__main__":
    if "installed_version" not in globals():
        running_handle = signal_running()
    # pythonw has no console. Model progress reporting expects writable streams.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    window = tk.Tk()
    app = Contributor(window)
    if globals().get("trial"):
        import updates

        def confirm_startup():
            """Promote this version only after Tk has initialized the dashboard."""
            try:
                updates.write_marker(updates.SLOTS / "active", globals()["installed_version"])
            except OSError:
                app.close()

        window.after_idle(confirm_startup)
    window.mainloop()
    if app.restart:
        from updates import RESTART

        sys.exit(RESTART)
