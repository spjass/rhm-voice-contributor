"""Desktop resource views. The UI owns the local SQLite connection."""

import time
import tkinter as tk
from pathlib import Path
from threading import Thread
from tkinter import messagebox, ttk

from desktop import MAC
from resources_local import (
    DAY,
    METRICS,
    MIN_DISK_GB,
    OPTIONS,
    PROFILES,
    Controls,
    History,
    storage_warning,
)

PERIODS = {"1 h": 3600, "24 h": DAY, "7 vrk": 7 * DAY, "30 vrk": 30 * DAY}
NAVY = "#10283c"
MINT = "#72ecd4"


def privacy(root):
    """Show the bundled privacy text in a read-only child of root."""
    popup = tk.Toplevel(root)
    popup.title("Äänitalkoot · Tietosuojaseloste")
    bar = ttk.Scrollbar(popup)
    bar.pack(side="right", fill="y")
    text = tk.Text(
        popup, width=72, height=26, wrap="word", padx=20, pady=16, yscrollcommand=bar.set
    )
    bar.configure(command=text.yview)
    text.pack(fill="both", expand=True)
    text.insert("1.0", Path(__file__).with_name("TIETOSUOJA.md").read_text(encoding="utf-8"))
    text.configure(state="disabled")


def progress(data):
    """Return a percentage and Finnish label from total and remaining job counts.

    Reject inconsistent data. An empty queue has no displayed percentage.
    """
    total, left = data["total"], data["remaining"]
    if type(total) is not int or type(left) is not int or not 0 <= left <= total:
        raise ValueError("Invalid progress")
    percent = (total - left) * 100 / total if total else 0
    return percent, (
        f"Yhteinen jono   ·   {left:,} / {total:,} äänittämättä   ·   {percent:.1f} % äänitetty".replace(
            ",", " "
        ).replace(".", ",")
        if total
        else "Yhteinen jono on tyhjä"
    )


class PhaseTimes:
    """Track wall seconds for each phase. Concurrent uploads share one clock."""

    def __init__(self):
        """Reset the counters for a new run."""
        self.active = {}
        self.started = {}
        self.elapsed = {}

    def record(self, phase, change, now):
        """Apply a start (+1) or finish (-1) event timestamped by the worker."""
        count = self.active.get(phase, 0)
        if count == 0:
            self.started[phase] = now
        self.active[phase] = count + change
        if not self.active[phase]:
            self.elapsed[phase] = self.seconds(phase, now)
            del self.started[phase]

    def seconds(self, phase, now):
        """Include any interval that is still in progress at sample time."""
        return self.elapsed.get(phase, 0) + max(0, now - self.started.get(phase, now))

    def label(self, now):
        """Format cumulative per-run timings for the overview."""
        return "   ·   ".join(
            f"{title} {self.seconds(key, now):.1f} s".replace(".", ",")
            for key, title in (
                ("render", "Generointi"),
                ("upload", "Lähetys"),
                ("wait", "Verkon odotus"),
            )
        )


class Dashboard:
    """Manage local resource settings, live readings and history on the Tk thread."""

    def __init__(self, book, pane, directory, notify):
        """Attach resource views to the main window.

        Args:
            book: Notebook that owns the resource and history tabs.
            pane: Overview frame for current status and queue progress.
            directory: User data path for limits and SQLite history.
            notify: Thread-safe callback used by the background sampler.
        """
        self.controls = Controls(directory)
        self.history = History(directory / "resources.sqlite")
        self.last = time.monotonic()
        self.pending = 0
        self.seconds = 0
        self.active = 0
        self.count = 0
        self.parallel = 1
        self.phases = PhaseTimes()
        self.timings = tk.StringVar()
        self.speed = tk.StringVar(value="—")
        self.previous_work = 0
        self.last_data = {}
        self.session_start = None
        self.queue = tk.StringVar(value="Yhteinen jono   ·   Haetaan tilannetta…")
        self.user = tk.StringVar()
        self.reason = tk.StringVar()
        ttk.Label(pane, textvariable=self.user).grid(row=4, column=0, columnspan=3, sticky="w")
        queue_label = ttk.Label(pane, textvariable=self.queue, font=("Segoe UI", 11, "bold"))
        queue_label.grid(row=11, column=0, columnspan=3, sticky="w", pady=(6, 4))
        self.bar = ttk.Progressbar(pane, maximum=100)
        self.bar.grid(row=12, column=0, columnspan=3, sticky="ew")
        caption = ttk.Label(pane, text="Sisältää palvelimen vastaanottamat otot.")
        caption.grid(row=13, column=0, columnspan=3, sticky="w")
        self.queue_widgets = (queue_label, self.bar, caption)
        self.live_line = tk.StringVar()
        ttk.Label(pane, textvariable=self.live_line).grid(
            row=14, column=0, columnspan=3, sticky="w", pady=6
        )
        ttk.Label(pane, textvariable=self.reason).grid(row=15, column=0, columnspan=3, sticky="w")
        ttk.Label(pane, textvariable=self.timings).grid(row=16, column=0, columnspan=3, sticky="w")
        ttk.Button(pane, text="Tietosuojaseloste", command=lambda: privacy(pane)).grid(
            row=10, column=2, sticky="e"
        )
        self.options(book)
        self.charts(book)
        Thread(target=self.controls.monitor, args=(notify,), daemon=True).start()

    def shared_progress(self, visible):
        """Hide the public campaign bar while processing only private requests."""
        for widget in self.queue_widgets:
            if visible:
                widget.grid()
            else:
                widget.grid_remove()

    def options(self, book):
        """Create the profile cards and editable resource limits in the supplied notebook."""
        frame = tk.Frame(book, bg=NAVY, padx=18, pady=14)
        book.add(frame, text="Resurssit")
        self.fields = {key: tk.IntVar(value=v) for key, v in self.controls.values.items()}
        self.cards = {}
        self.sliders = {}
        self.feedback = tk.StringVar()
        self.details = tk.StringVar()
        self.space = tk.StringVar(value="Mitataan levytilaa…")
        self.heading = tk.StringVar()

        self._profile_cards(frame)
        self._parallel_options(frame)
        self._resource_sliders(frame)
        self._storage_footer(frame)
        self.paint_options()

    @staticmethod
    def _label(parent, text, color="white", size=13, bold=False):
        """Build a resource label with literal or Tk-bound text and pixel-sized type."""
        args = {"text": text} if isinstance(text, str) else {"textvariable": text}
        return tk.Label(
            parent,
            bg=NAVY,
            fg=color,
            anchor="w",
            padx=0,
            pady=0,
            font=("Helvetica", -size, "bold" if bold else "normal"),
            **args,
        )

    def _profile_cards(self, frame):
        """Add preset cards and keyboard navigation to the resource frame."""
        header = tk.Frame(frame, bg=NAVY)
        header.pack(fill="x")
        self._label(header, "Suorituskyky", size=21, bold=True).pack(side="left")
        self._label(header, self.heading, MINT, 13, True).pack(side="right")
        cards = tk.Frame(frame, bg=NAVY)
        cards.pack(fill="x", pady=(10, 14))
        for i, name in enumerate(PROFILES):
            cards.columnconfigure(i, weight=1, uniform="profile")
            card = tk.Canvas(
                cards,
                width=166,
                height=70,
                highlightthickness=0,
                bg=NAVY,
                takefocus=True,
                cursor="hand2",
            )
            card.grid(row=0, column=i, padx=(0 if i == 0 else 8, 0), sticky="ew")
            self.cards[name] = card
            for event in ("<Button-1>", "<space>", "<Return>"):
                card.bind(event, lambda e, n=name: self.select_profile(n))
            for event in ("<Configure>", "<FocusIn>", "<FocusOut>"):
                card.bind(event, lambda e: self.paint_options())

    def _parallel_options(self, frame):
        """Offer discrete local batch ceilings alongside the resource profile."""
        from resources_local import PARALLEL

        row = tk.Frame(frame, bg=NAVY)
        row.pack(fill="x", pady=(0, 5))
        self._label(row, "Samanaikaiset äänitykset", size=14, bold=True).grid(
            row=0, column=0, sticky="w"
        )
        self._label(row, "64–256 ovat kokeellisia", size=12, color=MINT).grid(
            row=1, column=0, sticky="w"
        )
        for index, size in enumerate(PARALLEL):
            ttk.Radiobutton(
                row,
                text=str(size) if size else "Auto",
                value=size,
                variable=self.fields["parallel"],
                command=self.paint_options,
            ).grid(row=index // 6, column=1 + index % 6, sticky="w", padx=5)

    def _resource_sliders(self, frame):
        """Bind each draft resource key to one slider and its value label."""
        hints = {
            "gpu": "Työaikatavoite säätelee ottojen välisiä taukoja.",
            "cpu": "PyTorchin osuus CPU-säikeistä, vähintään yksi säie.",
            "vram": "PyTorchin muistiraja. Liian pieni arvo estää mallin latauksen.",
            "disk": f"Vähintään {MIN_DISK_GB} Gt. Mukana ovat puhemalli, koeäänitteet, näyte ja historia.",
        }
        for key, (title, _lo, _hi, _) in OPTIONS.items():
            if key == "parallel":
                continue
            if key == "disk":
                tk.Frame(frame, bg="#345268", height=1).pack(fill="x", pady=(2, 9))
                self.space_label = self._label(frame, self.space, MINT, 13, True)
                self.space_label.pack(fill="x", pady=(0, 8))
            row = tk.Frame(frame, bg=NAVY)
            row.pack(fill="x")
            self._label(row, title, size=14, bold=True).pack(side="left")
            value = self._label(row, "", MINT, 15, True)
            value.pack(side="right")
            track = tk.Canvas(
                frame,
                width=520,
                height=30 if MAC else 20,
                bg=NAVY,
                highlightthickness=0,
                cursor="hand2",
                takefocus=True,
            )
            track.pack(fill="x")
            self.sliders[key] = (track, value)
            for event in ("<Button-1>", "<B1-Motion>"):
                track.bind(event, lambda e, k=key: self.move_slider(k, e))
            for event, step in (("<Left>", -1), ("<Right>", 1), ("<Down>", -1), ("<Up>", 1)):
                track.bind(
                    event, lambda e, k=key, s=step: self.set_limit(k, self.fields[k].get() + s)
                )
            for event in ("<Configure>", "<FocusIn>", "<FocusOut>"):
                track.bind(event, lambda e, k=key: self.paint_slider(k))
            self._label(frame, hints[key], "#b8cddd", 12).pack(fill="x", pady=(0, 3 if MAC else 9))

    def _storage_footer(self, frame):
        """Add the usage bar, save action and feedback to the resource frame."""
        self.usage_bar = tk.Canvas(frame, width=520, height=10, bg=NAVY, highlightthickness=0)
        self.usage_bar.pack(fill="x", pady=(0, 6))
        self.usage_bar.bind("<Configure>", lambda _: self.show_disk())
        self._label(
            frame, "Rajan täyttyessä äänitys odottaa. Tiedostoja ei poisteta.", "#b8cddd", 12
        ).pack(fill="x", pady=(0, 6))
        footer = tk.Frame(frame, bg=NAVY)
        footer.pack(fill="x", pady=(3, 6))
        self._label(footer, self.feedback, "#d4e4ef").pack(side="left")
        self.save_button = ttk.Button(footer, text="Tallenna asetukset", command=self.apply)
        self.save_button.pack(side="right")
        tk.Label(
            frame,
            textvariable=self.details,
            wraplength=525,
            justify="left",
            anchor="w",
            bg=NAVY,
            fg="#b8cddd",
            font=("Helvetica", -12),
        ).pack(fill="x")

    def select_profile(self, name):
        """Apply the named CPU and GPU preset without changing memory or disk limits."""
        for key, value in zip(("gpu", "cpu"), PROFILES[name], strict=True):
            self.fields[key].set(value)
            self.paint_slider(key)
        self.paint_options()

    def set_limit(self, key, value):
        """Clamp a draft value to the range for key and refresh the preview."""
        _, lo, hi, _ = OPTIONS[key]
        self.fields[key].set(min(hi, max(lo, value)))
        self.paint_slider(key)
        self.paint_options()

    def move_slider(self, key, event):
        """Convert a pointer event on the specified track to a draft limit."""
        track = self.sliders[key][0]
        track.focus_set()
        _, lo, hi, _ = OPTIONS[key]
        self.set_limit(
            key, round(lo + (hi - lo) * (event.x - 10) / max(1, track.winfo_width() - 20))
        )

    def paint_slider(self, key):
        """Draw the thumb and value for the resource identified by key."""
        track, label = self.sliders[key]
        _, lo, hi, _ = OPTIONS[key]
        v = self.fields[key].get()
        label.configure(text=f"{v} " + ("Gt" if key == "disk" else "%"))
        end = max(11, track.winfo_width() - 10)
        x = 10 + (end - 10) * (v - lo) / (hi - lo)
        y = 15 if MAC else 10
        track.delete("all")
        track.create_line(10, y, end, y, width=5, capstyle="round", fill="#38546b")
        track.create_line(10, y, x, y, width=5, capstyle="round", fill=MINT)
        if track.focus_get() == track:
            track.create_oval(x - 9, y - 9, x + 9, y + 9, outline="white")
        track.create_oval(x - 6, y - 6, x + 6, y + 6, fill="white", outline=MINT, width=2)

    def paint_options(self):
        """Mark the matching preset and show whether the draft has unsaved changes."""
        current = tuple(self.fields[k].get() for k in ("gpu", "cpu"))
        active = next((k for k, v in PROFILES.items() if v == current), "Oma profiili")
        self.heading.set(active)
        for i, (name, card) in enumerate(self.cards.items()):
            gpu, cpu = PROFILES[name]
            selected = active == name
            accent = MINT if selected else "#a5bed0"
            width = card.winfo_width()
            card.delete("all")
            card.create_rectangle(
                1,
                1,
                width - 1,
                69,
                fill="#17454e" if selected else "#1a354c",
                outline="white" if card.focus_get() == card else MINT if selected else "#38546b",
                width=2 if selected else 1,
            )
            for n in range(3):
                x = 12 + n * 6
                card.create_rectangle(
                    x, 27 - 5 * (n + 1), x + 4, 27, outline="", fill=accent if n <= i else "#456176"
                )
            card.create_text(
                37, 20, text=name, anchor="w", fill="white", font=("Helvetica", -14, "bold")
            )
            card.create_text(
                12, 40, text=f"GPU  {gpu} %", anchor="w", fill=accent, font=("Helvetica", -12)
            )
            card.create_text(
                12, 56, text=f"CPU  {cpu} %", anchor="w", fill=accent, font=("Helvetica", -12)
            )
        dirty = any(v.get() != self.controls.values[k] for k, v in self.fields.items())
        self.save_button.configure(state="normal" if dirty else "disabled")
        self.feedback.set("Tallentamattomia muutoksia" if dirty else "Asetukset ovat käytössä.")
        self.show_disk()

    def show_disk(self):
        """Draw measured disk usage against the draft allowance."""
        if "free" not in self.last_data or "disk" not in self.last_data:
            return
        free, used = self.last_data["free"], self.last_data["disk"]
        limit = self.fields["disk"].get()
        warning = storage_warning(used, free, limit)
        color = "#ffcb80" if warning else MINT
        self.space_label.configure(fg=color)
        note = warning or f"Levyllä vapaana {free:.1f} Gt"
        self.space.set(f"Käytössä {used:.2f} / {limit} Gt    ·    {note}".replace(".", ","))
        bar = self.usage_bar
        bar.delete("all")
        width = bar.winfo_width()
        bar.create_rectangle(0, 1, width, 9, fill="#38546b", outline="")
        bar.create_rectangle(0, 1, width * min(1, used / limit), 9, fill=color, outline="")

    def apply(self):
        """Save validated draft limits and report the outcome in the resource tab."""
        try:
            self.controls.save({k: v.get() for k, v in self.fields.items()})
            self.paint_options()
        except (ValueError, tk.TclError, OSError):
            self.feedback.set("Tallennus epäonnistui. Tarkista levytila.")

    def charts(self, book):
        """Add history selectors, chart and deletion controls to the supplied notebook."""
        self.page = frame = ttk.Frame(book, padding=16)
        book.add(frame, text="Historia")
        self.metric = ttk.Combobox(frame, values=list(METRICS.values()), state="readonly", width=28)
        self.period = ttk.Combobox(frame, values=list(PERIODS), state="readonly", width=9)
        for i, box in enumerate((self.metric, self.period)):
            box.current(0)
            box.grid(row=0, column=i, sticky="w")
            box.bind("<<ComboboxSelected>>", lambda _: self.draw())
        self.canvas = tk.Canvas(frame, width=490, height=200, bg=NAVY, highlightthickness=0)
        self.canvas.grid(row=1, column=0, columnspan=2, pady=12, sticky="ew")
        self.canvas.bind("<Motion>", self.hover)
        self.hint = tk.StringVar()
        self.summary = tk.StringVar()
        ttk.Label(frame, textvariable=self.hint).grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Label(frame, textvariable=self.summary, wraplength=490).grid(
            row=3, column=0, columnspan=2, pady=10, sticky="w"
        )
        ttk.Label(
            frame,
            text="Mittaukset säilyvät vain tällä koneella 30 vrk. Puuttuvat arvot näkyvät aukkoina. "
            "Energia-arvio kattaa koko GPU:n mitatut jaksot generoinnin aikana.",
            wraplength=490,
        ).grid(row=4, column=0, columnspan=2, sticky="w")
        ttk.Button(frame, text="Tyhjennä resurssihistoria", command=self.clear).grid(
            row=5, column=0, sticky="w", pady=12
        )
        book.bind(
            "<<NotebookTabChanged>>", lambda _: self.draw() if frame.winfo_ismapped() else None
        )
        frame.bind("<Map>", lambda _: self.draw())

    def clear(self):
        """Ask before removing resource measurements. Lifetime counters are separate."""
        if messagebox.askyesno("Historia", "Poistetaanko kaikki paikalliset resurssimittaukset?"):
            self.history.clear()
            self.active = self.seconds = self.pending = 0
            self.draw()

    def draw(self):
        """Plot the selected metric and period, leaving gaps for missing samples."""
        key = list(METRICS)[self.metric.current()]
        end = int(time.time())
        span = PERIODS[self.period.get()]
        start = end - span
        width, rows, (count, seconds, energy, coverage) = self.history.view(key, start, end)
        c = self.canvas
        c.delete("all")
        self.points = []
        high = max([v for _, v in rows if v is not None] + [0.01])
        for i in range(4):
            y = 15 + i * 50
            c.create_line(65, y, 480, y, fill="#294660")
            c.create_text(57, y, text=f"{high * (3 - i) / 3:.2f}", fill="white", anchor="e")
        for f in (0, 0.5, 1):
            t = time.localtime(start + span * f)
            c.create_text(
                65 + 395 * f,
                184,
                text=time.strftime("%H:%M" if span <= DAY else "%d.%m.", t),
                fill="white",
            )
        previous = None
        for index, value in rows:
            if value is None:
                previous = None
                continue
            x = 65 + 415 * index * width / span
            y = 165 - 150 * value / high
            if previous and index == previous[0] + 1:
                c.create_line(*previous[1:], x, y, width=2, fill=MINT)
            c.create_oval(x - 2, y - 2, x + 2, y + 2, fill=MINT, outline="")
            self.points.append((x, start + index * width, value))
            previous = (index, x, y)
        self.hint.set(
            "Osoita mittausta nähdäksesi arvon."
            if self.points
            else "Ei mittaustietoa tällä jaksolla."
        )
        estimate = (
            f"{energy:.3f} kWh  ·  mitattu {coverage / 60:.1f} min"
            if coverage
            else "Energia-arvio ei ole saatavilla."
        )
        self.summary.set(
            f"{int(count or 0)} ääntä  ·  generointia {(seconds or 0) / 60:.1f} min\n" + estimate
        )

    def hover(self, event):
        """Show the historical reading nearest the pointer event on the time axis."""
        if getattr(self, "points", None):
            _, stamp, value = min(self.points, key=lambda p: abs(p[0] - event.x))
            self.hint.set(
                time.strftime("%d.%m. %H:%M", time.localtime(stamp))
                + f"  ·  {self.metric.get()}  {value:.2f}"
            )

    def sample(self, data):
        """Merge local data into the current interval and refresh live indicators."""
        now = time.monotonic()
        delta = min(now - self.last, 5)
        self.last = now
        self.seconds += delta
        current = self.controls.total_work()
        self.active += max(0, current - self.previous_work)
        self.previous_work = current
        self.last_data = data
        self.show_disk()

        def value(key):
            """Format an available metric by key and distinguish missing data from zero."""
            return f"{data[key]:.2f}" if key in data else "—"

        self.live_line.set(
            "CPU "
            + value("cpu")
            + " %    GPU "
            + value("gpu")
            + " %    RAM "
            + value("ram")
            + " Gt    Levy "
            + value("disk")
            + " Gt"
        )
        self.details.set(
            "   ·   ".join(
                [self.controls.name or "Mittaukset"]
                + [
                    METRICS[k] + " " + value(k)
                    for k in ("vram", "temp", "power", "read", "write", "network")
                    if k in data
                ]
            )
        )
        info = self.controls.reason if self.session_start else ""
        if self.session_start:
            self.timings.set(self.phases.label(now))
            elapsed = max(1, now - self.session_start)
            self.speed.set(
                f"{self.count * 3600 / elapsed:,.0f}".replace(",", " ") if self.count else "—"
            )
            if not self.controls.reason:
                info = f"Ajo {int(elapsed // 3600)} h {int(elapsed % 3600 // 60)} min   ·   Viimeisin eräkoko {self.parallel}"
        self.reason.set(info)
        if self.seconds >= 10:
            self.flush()
            if self.page.winfo_ismapped():
                self.draw()

    def flush(self):
        """Record the current interval if storage permits and reset interval counters."""
        data = self.last_data
        now = time.monotonic()
        if self.seconds or self.pending:
            if not storage_warning(
                data.get("disk", float("inf")), data.get("free", 0), self.controls.values["disk"]
            ):
                row = dict(data, created=self.pending)
                if self.session_start:
                    row["rate"] = self.count * 3600 / max(1, now - self.session_start)
                self.history.record(int(time.time()), row, self.seconds, self.active)
            self.pending = self.seconds = self.active = 0
