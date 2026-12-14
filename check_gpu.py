"""Generate two local samples without a coordinator or credentials."""
from pathlib import Path
import tempfile
from time import perf_counter
from tkinter import Tk, filedialog, messagebox
import wave
from client import encode_pcm
from synthesis import load, folder


def check():
    root = Tk()
    root.withdraw()
    if not messagebox.askyesno("Äänitalkoot", "Käytetäänkö näytönohjainta kahteen paikalliseen koeottoon? Valitse luvallinen synteettinen ääninäyte."):
        return
    ref = filedialog.askopenfilename(filetypes=[("WAV","*.wav")])
    root.destroy()
    if not ref:
        return
    render = load(Path(ref), print)
    out = Path(tempfile.mkdtemp(prefix="koe-",dir=folder))
    for text, form, steps, style in [("Korhoselle.", "pass", 8, "name"),
                                     ("Ja nyt tulee laukaus!", "sentence", 4, "action")]:
        job = dict(text=text,form=form,steps=steps,style=style,lang="fi",take=1,id="0"*64,lease="0"*64)
        start = perf_counter()
        pcm = encode_pcm(render(job))
        path = out / (form+".wav")
        with wave.open(str(path),"wb") as file:
            file.setparams((1,2,24000,0,"NONE","not compressed"))
            file.writeframes(pcm)
        print(f"{path}  |  {len(pcm)/48000:.2f} s  |  laskenta {perf_counter()-start:.2f} s")


if __name__=="__main__":
    from windows import signal_running
    running_handle = signal_running()
    check()
