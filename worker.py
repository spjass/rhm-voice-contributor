"""Authenticated native transport. Never follow a redirect with device credentials."""
import base64
import json
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler, Request
from session import work


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Connection:
    def __init__(self, url, token):
        self.url = url
        self.opener = build_opener(NoRedirect())
        self.headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token}

    def post(self, **body):
        req = Request(self.url, data=json.dumps(body).encode(), headers=self.headers)
        try:
            with self.opener.open(req, timeout=30) as response:
                raw = response.read(8193)
                if response.status != 200 or len(raw)>8192:
                    raise ValueError("Invalid response")
                return json.loads(raw)
        except HTTPError as exc:
            if exc.code in (401,403):
                raise PermissionError from exc
            raise

    def claim(self):
        return self.post(action="claim")["task"]

    def submit(self, job, pcm):
        result = self.post(action="submit",id=job["id"],lease=job["lease"],
                           pcm=base64.b64encode(pcm).decode("ascii"))
        if result != {"accepted":True}:
            raise ValueError("Unexpected submission response")


def run(url, token, reference, ready, stop, report):
    from synthesis import load
    connection = Connection(url, token)
    work(ready, stop, report, connection.claim, connection.submit, lambda:load(reference,report))
