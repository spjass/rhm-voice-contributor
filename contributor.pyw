"""Foreground volunteer application. Closing the window ends participation."""
import os
import sys
from pathlib import Path
from totals import Totals
from tray import Tray
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from client import endpoint, can_run
from windows import idle, on_ac


class Contributor:
    def __init__(self, root):
        self.root = root
        root.title("Retro Hockey Manager   /   Äänitalkoot")
        root.iconbitmap(str(Path(__file__).with_name("voice.ico")))
        root.resizable(False,False)
        ttk.Style(root).theme_use("vista")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.thread = None
        self.stop = Event()
        self.paused = Event()
        self.events = Queue()
        directory = Path(os.environ["LOCALAPPDATA"]) / "RHM-Aanitalkoot"
        directory.mkdir(exist_ok=True)
        self.totals = Totals(directory / "counts.sqlite")
        self.tray = Tray(self.events)
        self.running = False
        self.count = 0
        self.consent = tk.BooleanVar()
        self.idle_only = tk.BooleanVar(value=True)
        self.ac_only = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ei käynnissä")
        self.created = tk.StringVar()
        self.sent = tk.StringVar()
        self.current = tk.StringVar()
        self.update_counts()
        self.reference = tk.StringVar()
        pane = ttk.Frame(root,padding=24)
        pane.pack(fill="both",expand=True)
        pane.columnconfigure(1,weight=1)
        header = tk.Frame(pane,bg="#10283c",padx=20,pady=14)
        header.grid(row=0,column=0,columnspan=3,sticky="ew",pady=(0,12))
        tk.Label(header,text="RETRO HOCKEY MANAGER    /    ÄÄNITALKOOT",bg="#10283c",fg="#72ecd4",
                 font=("Segoe UI",10,"bold")).grid(row=0,column=0,columnspan=3,sticky="w")
        for i,(label,var) in enumerate([("Luotu yhteensä",self.created),("Tällä ajolla",self.current),
                                        ("Lähetetty yhteensä",self.sent)]):
            header.columnconfigure(i,weight=1)
            tk.Label(header,textvariable=var,bg="#10283c",fg="white",
                     font=("Segoe UI",23,"bold")).grid(row=1,column=i,sticky="w")
            tk.Label(header,text=label,bg="#10283c",fg="#c7dce9",font=("Segoe UI",10)).grid(row=2,column=i,sticky="w")
        ttk.Label(pane,textvariable=self.status,wraplength=525,font=("Segoe UI",10,"bold"),
                  foreground="#126856").grid(row=1,column=0,columnspan=3,pady=(0,12),sticky="w")
        self.server = ttk.Entry(pane)
        self.token = ttk.Entry(pane,show="•")
        self.path = ttk.Entry(pane,textvariable=self.reference)
        self.inputs = [self.server,self.token,self.path]
        for i,(label,control) in enumerate(zip(("Palvelin (HTTPS)","Laiteavain","Ääninäyte (.wav)"),self.inputs),2):
            ttk.Label(pane,text=label).grid(row=i,column=0,sticky="w",padx=(0,12))
            control.grid(row=i,column=1,columnspan=1 if i==4 else 2,sticky="ew",pady=4)
        browse = ttk.Button(pane,text="Valitse…",command=self.choose)
        browse.grid(row=4,column=2,padx=(8,0))
        self.inputs.append(browse)
        for i,(text,var) in enumerate([("Vain kun kone on ollut käyttämättä 5 minuuttia",self.idle_only),
                                        ("Vain verkkovirralla",self.ac_only)],5):
            box = ttk.Checkbutton(pane,text=text,variable=var)
            box.grid(row=i,column=0,columnspan=3,sticky="w",pady=4)
            self.inputs.append(box)
        ttk.Label(pane,wraplength=550,justify="left",text=(
            "Laskenta käyttää näytönohjainta, sähköä ja verkkoyhteyttä kaupallisen pelin hyväksi. "
            "Palvelin lähettää selostustekstin ja saa luodun äänen tarkistukseen sekä mahdolliseen julkaisuun. "
            "Valitse vain tähän käyttöön luvallinen synteettinen ääninäyte. Näytettä ei lähetetä. "
            "Tauko ja lopetus vaikuttavat viimeistään nykyisen oton jälkeen.")).grid(
                row=7,column=0,columnspan=3,pady=12,sticky="w")
        box = ttk.Checkbutton(pane,text="Hyväksyn vapaaehtoisen laskennan ja äänten käytön tässä ajossa.",variable=self.consent)
        box.grid(row=8,column=0,columnspan=3,sticky="w")
        self.inputs.append(box)
        self.settings=[widget for widget in pane.grid_slaves() if 2<=widget.grid_info()["row"]<=8]
        controls = ttk.Frame(pane)
        controls.grid(row=9,column=0,columnspan=3,sticky="w",pady=16)
        self.start_button=ttk.Button(controls,text="Käynnistä",command=self.start)
        self.pause_button=ttk.Button(controls,text="Tauko",command=self.pause,state="disabled")
        self.stop_button=ttk.Button(controls,text="Lopeta",command=self.cancel,state="disabled")
        for button in (self.start_button,self.pause_button,self.stop_button):
            button.pack(side="left",padx=(0,8))
        self.hide_button=ttk.Button(controls,text="Piilota ilmaisinalueelle",command=self.hide,state="disabled")
        self.hide_button.pack(side="left")
        root.after(200,self.poll)

    def update_counts(self):
        created, sent = self.totals.read()
        self.created.set(str(created))
        self.sent.set(str(sent))
        self.current.set(str(self.count))

    def refresh_tray(self):
        self.tray.update(self.running and not self.stop.is_set(), self.paused.is_set(),
                         self.created.get(),self.status.get())

    def hide(self):
        if self.tray.ready:
            self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def choose(self):
        path=filedialog.askopenfilename(filetypes=[("Ääninäyte","*.wav")])
        if path:
            self.reference.set(path)

    def start(self):
        import re
        try:
            url=endpoint(self.server.get())
        except ValueError:
            messagebox.showwarning("Palvelin","Tarkista palvelimen HTTPS-osoite.")
            return
        token=self.token.get().strip()
        ref=Path(self.reference.get())
        if not self.consent.get() or not re.fullmatch("[a-f0-9]{64}",token) or not ref.is_file() or ref.suffix.lower()!=".wav":
            messagebox.showwarning("Tarkista tiedot","Tarkista laiteavain, WAV-tiedosto ja suostumus.")
            return
        self.count=0
        self.update_counts()
        self.running=True
        self.stop.clear()
        self.paused.clear()
        for item in self.inputs+[self.start_button]:
            item.configure(state="disabled")
        for widget in self.settings:
            widget.grid_remove()
        self.start_button.pack_forget()
        self.pause_button.configure(state="normal",text="Tauko")
        self.stop_button.configure(state="normal")
        self.status.set("Valmistellaan…")
        self.thread=Thread(target=self.run,args=(url,token,ref,self.idle_only.get(),self.ac_only.get(),self.consent.get()),daemon=True)
        self.thread.start()
        self.refresh_tray()

    def run(self,url,token,ref,only_idle,only_ac,consent):
        try:
            from worker import run
            def ready():
                return not self.stop.is_set() and can_run(consent,self.paused.is_set(),only_idle,not only_idle or idle()) and (not only_ac or on_ac())
            run(url,token,ref,ready,self.stop,self.events.put)
        except PermissionError:
            self.events.put("Tarkista laiteavain ja palvelimen osoite.")
        except Exception as exc:
            self.events.put("Ajo pysähtyi. Tarkista asennus ja yhteys. ("+type(exc).__name__+")")
        finally:
            self.events.put(None)

    def cancel(self):
        self.stop.set()
        self.status.set("Lopetetaan…")
        self.pause_button.configure(state="disabled")
        self.refresh_tray()

    def pause(self):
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
        self.stop.set()
        self.tray.close()
        self.totals.close()
        self.root.destroy()

    def poll(self):
        try:
            while True:
                event=self.events.get_nowait()
                if event=="exit":
                    self.close()
                    return
                if event=="show":
                    self.show()
                elif event=="pause":
                    self.pause()
                elif event=="tray-ready":
                    self.tray.ready=True
                    self.hide_button.configure(state="normal")
                elif event=="tray-closed":
                    self.tray.ready=False
                    self.hide_button.configure(state="disabled")
                    self.show()
                elif event is None:
                    self.running=False
                    for widget in self.settings:
                        widget.grid()
                    self.start_button.pack(side="left",padx=(0,8),before=self.pause_button)
                    for item in self.inputs+[self.start_button]:
                        item.configure(state="normal")
                    self.pause_button.configure(state="disabled")
                    self.stop_button.configure(state="disabled")
                    self.consent.set(False)
                    if self.stop.is_set():
                        self.status.set("Lopetettu")
                elif event in ("created","sent"):
                    self.totals.add(event)
                    if event=="created":
                        self.count+=1
                    self.update_counts()
                else:
                    self.status.set(event)
                self.refresh_tray()
        except Empty:
            pass
        self.root.after(300,self.poll)


if __name__=="__main__":
    from windows import signal_running
    running_handle = signal_running()
    # pythonw has no console. Model progress reporting expects writable streams.
    if sys.stdout is None:
        sys.stdout=open(os.devnull,"w")
    if sys.stderr is None:
        sys.stderr=open(os.devnull,"w")
    window=tk.Tk()
    Contributor(window)
    window.mainloop()
