"""One sign-in per temporary IPv4 loopback listener. No credentials in access logs."""

import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# The fragment never enters HTTP logs. Erase it before consuming the single-use ticket.
PAGE = """<!doctype html><meta charset=utf-8><title>RHM · Äänitalkoot</title>
<style>body{background:#10283c;color:white;font:18px system-ui;margin:12%}
h1{color:#72ecd4}</style><h1>Äänitalkoot</h1><p>Yhdistetään…</p>
<script>
const ticket = location.hash.slice(1);
history.replaceState(null, "", "/");
if (/^[a-f0-9]{64}$/.test(ticket)) {
  const message = document.querySelector("p");
  fetch("PATH", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: ticket
  }).then(response => {
    if (!response.ok) throw Error();
    message.textContent = "Kirjautuminen onnistui. Voit sulkea välilehden.";
  }).catch(() => {
    message.textContent = "Yhteys katkesi. Yritä uudelleen sovelluksessa.";
  });
}
</script>"""


class _Callback(BaseHTTPRequestHandler):
    """Handle requests for this login attempt only."""

    def log_message(self, *args):
        """Suppress request logging because the path identifies a pending login."""
        pass

    def setup(self):
        """Bound the time a local client can hold a callback connection open."""
        self.request.settimeout(4)
        super().setup()

    def valid(self):
        """Match both the random path and this listener's host and port."""
        return (
            self.path == self.server.callback_path and self.headers.get("Host") == self.server.host
        )

    def reply(self, status, content=b""):
        """Send HTTP status and optional HTML bytes with caching disabled."""
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
        )
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        """Serve the ticket handoff page for this attempt."""
        if not self.valid():
            return self.reply(404)
        self.reply(200, PAGE.replace("PATH", self.server.callback_path).encode())

    def do_POST(self):
        """Validate the local request and serialize concurrent redemption attempts."""
        if (
            not self.valid()
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("Content-Length") != "64"
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.reply(403)
        raw = self.rfile.read(64)
        if len(raw) != 64 or any(b not in b"0123456789abcdef" for b in raw):
            return self.reply(400)
        self.reply(self.server.redeem(raw.decode("ascii")))


class _LoginListener(ThreadingHTTPServer):
    """Own a single pending sign-in and serialize ticket redemption across requests."""

    def __init__(self, stop, exchange, timeout):
        """Bind a random loopback port with login's cancellation event, exchange and timeout."""
        self.callback_path = "/" + secrets.token_hex(32) + "/"
        self.stop = stop
        self.exchange = exchange
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.error = None
        super().__init__(("127.0.0.1", 0), _Callback)
        self.host = f"127.0.0.1:{self.server_port}"
        self.deadline = time.monotonic() + timeout
        self.timeout = 0.25  # Periodically check stop even if the browser never returns.

    def pending(self):
        """Return whether this listener can still accept a ticket."""
        return (
            not self.done.is_set() and not self.stop.is_set() and time.monotonic() < self.deadline
        )

    def redeem(self, ticket):
        """Try one exchange and return an HTTP status without disclosing error details."""
        with self.lock:
            if not self.pending():
                return 410
            try:
                self.exchange(ticket)
            except Exception as error:
                self.error = error
            finally:
                self.done.set()
            return 409 if self.error is not None else 200


def login(server, browser, stop, exchange, timeout=600):
    """Exchange one browser ticket through a temporary loopback listener.

    Args:
        server: Trusted game origin without an API path.
        browser: Callable that opens the login URL and reports success.
        stop: Event that cancels waiting for the browser.
        exchange: Redeem a single-use ticket on the callback thread.
        timeout: Maximum wait in seconds for the callback to arrive.

    Returns:
        True after exchange, False on cancellation, timeout or browser failure.
        Exceptions from exchange propagate to the caller.
    """
    with _LoginListener(stop, exchange, timeout) as listener:
        nonce = listener.callback_path[1:-1]
        if not browser(f"{server}/voice-contributor#{listener.server_port}.{nonce}"):
            return False
        while listener.pending():
            listener.handle_request()
        # If cancellation raced an exchange, wait for the credential update to finish.
        with listener.lock:
            if listener.error is not None:
                raise listener.error
            return listener.done.is_set()
