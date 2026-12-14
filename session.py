"""One lease at a time. Stop requests discard unsent work."""
from client import validate_job, encode_pcm


def work(ready, stop, report, claim, submit, load):
    render = None
    while not stop.is_set():
        if not ready():
            report("Tauolla. Odotetaan ajoehtojen täyttymistä.")
            while not stop.wait(1) and not ready():
                pass
            continue
        job = claim()
        if job is None:
            report("Ei vapaita tehtäviä. Tarkistetaan minuutin päästä.")
            stop.wait(60)
            continue
        validate_job(job)
        if not ready():
            continue
        if render is None:
            report("Ladataan puhemallia näytönohjaimelle…")
            render = load()
        if not ready():
            continue
        report(f"{job['lang'].upper()}  ·  Otto {job['take']}  ·  {job['text']}")
        pcm = encode_pcm(render(job))
        report("created")
        if stop.is_set():
            return
        submit(job, pcm)
        report("sent")
