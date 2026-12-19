"""One remembered voice device per OS user. Persist only the refresh key."""

import json
import re
import time
from threading import Lock

from client import endpoint
from worker import Ended, Jobs

SERVER = "https://retrohockeymanager.net"
API_URL = endpoint(SERVER)


def origin(url: str) -> str:
    """Accept only the production coordinator for pairing and credential renewal."""
    if url != API_URL:
        raise ValueError("Unknown device server")
    return SERVER


def _saved_login(value: str) -> tuple[str, str] | None:
    """Ignore credentials from pilot builds. Pairing replaces them only on success."""
    url, secret = json.loads(value)
    if not valid(secret) or not isinstance(url, str):
        raise ValueError("Invalid credential")
    return (url, secret) if url == API_URL else None


RENEW_EARLY_SECONDS = 15 * 60
MAX_ACCESS_SECONDS = 8 * 60 * 60
TARGET = "RHM-Aanitalkoot/device-v1"


def valid(value: object) -> bool:
    """Return whether value has the expected 64-character lowercase hex format."""
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


class Vault:
    """Store one refresh credential in Windows Credential Manager."""

    def __init__(self):
        """Import Windows credential APIs only on a Windows client."""
        import pywintypes
        import win32cred

        self.error = pywintypes.error
        self.api = win32cred

    def read(self) -> tuple[str, str] | None:
        """Return the saved (API URL, refresh key) pair or None if absent."""
        try:
            item = self.api.CredRead(TARGET, self.api.CRED_TYPE_GENERIC)
        except self.error as exc:
            if exc.winerror == 1168:
                return None
            raise
        # pywin32 311 writes a WCHAR string but CredRead returns the raw bytes.
        # Older clients may have stored the same ASCII JSON as UTF-8.
        blob = item["CredentialBlob"]
        encoding = "utf-16-le" if blob.startswith(b"[\x00") else "utf-8"
        return _saved_login(blob.decode(encoding))

    def save(self, url: str, secret: str) -> None:
        """Replace the refresh secret for the given API URL in the OS credential store."""
        origin(url)
        self.api.CredWrite(
            dict(
                Type=self.api.CRED_TYPE_GENERIC,
                TargetName=TARGET,
                UserName="RHM",
                Persist=self.api.CRED_PERSIST_LOCAL_MACHINE,
                CredentialBlob=json.dumps([url, secret]),
            ),
            0,
        )

    def clear(self) -> None:
        """Delete the local credential without contacting the server."""
        try:
            self.api.CredDelete(TARGET, self.api.CRED_TYPE_GENERIC)
        except self.error as exc:
            if exc.winerror != 1168:
                raise


def logout(url, vault, connect):
    """Revoke the saved device before clearing its local credential.

    Args:
        url: API endpoint that issued the stored key.
        vault: Native credential store with read and clear operations.
        connect: Transport factory accepting the endpoint and refresh key.

    An expired key or ended campaign also permits local removal. A connection
    failure leaves the key available for another logout attempt.
    """
    origin(url)
    saved = vault.read()
    if not saved or saved[0] != url:
        raise ValueError("Wrong server")
    try:
        if connect(url, saved[1]).post(action="logout") != {"revoked": True}:
            raise ValueError("Invalid logout response")
    except Ended:
        pass
    except PermissionError as exc:
        if exc.args != (401,):
            raise
    vault.clear()


class Device(Jobs):
    """Manage short-lived access and rotating refresh credentials for one API origin."""

    def __init__(self, url, code, vault, connect, clock=time.time, *, expected_device=None):
        """Prepare a device without sending a request.

        Args:
            url: Allowed API endpoint, including its path.
            code: Single-use browser ticket, or an empty string to resume.
            vault: Native store for the rotating refresh credential.
            connect: Factory taking an API URL and bearer secret.
            clock: Seconds clock used to schedule renewal before expiration.
            expected_device: Restrict automatic use to the locally approved device.
        """
        origin(url)
        self.url = url
        self.vault = vault
        self.connect = connect
        self.clock = clock
        self.expected_device = expected_device
        self.request_lock = Lock()
        self.deadline = 0
        self.code = code
        self.access = None

    def renew(self) -> None:
        """Redeem the ticket or rotate the saved key, then keep access in memory.

        HTTP 401 during refresh clears the stored key. Other failures leave it intact.
        """
        saved = self.vault.read()
        if self.code:
            if saved or not valid(self.code):
                raise ValueError("Sign out before pairing")
            action, secret = "pair", self.code
        elif saved and saved[0] == self.url:
            action, secret = "refresh", saved[1]
        else:
            raise PermissionError
        started = self.clock()
        try:
            data = self.connect(self.url, secret).post(action=action)
        except PermissionError as exc:
            if action == "refresh" and exc.args == (401,):
                self.vault.clear()
            raise
        access, refresh, ttl = data["access"], data["refresh"], data["expiresIn"]
        if (
            not valid(access)
            or not valid(refresh)
            or len({access, refresh, secret}) != 3
            or type(ttl) is not int
            or not RENEW_EARLY_SECONDS < ttl <= MAX_ACCESS_SECONDS
        ):
            raise ValueError("Invalid credentials")
        self.vault.save(self.url, refresh)
        if self.expected_device is not None and data.get("device") != self.expected_device:
            self.access = None
            raise PermissionError(403)
        self.code = None
        self.access = self.connect(self.url, access)
        self.deadline = started + ttl - RENEW_EARLY_SECONDS

    def post(self, **body):
        """Send action fields as keywords. Retry once after a 401 with renewed access."""
        # Only key rotation needs serialization. Each request uses its own snapshot.
        with self.request_lock:
            if self.access is None or self.clock() >= self.deadline:
                self.renew()
            access = self.access
        try:
            return access.post(**body)
        except PermissionError as exc:
            if exc.args != (401,):
                raise
            with self.request_lock:
                # A concurrent 401 may already have rotated this exact credential.
                if self.access is access:
                    self.renew()
                access = self.access
            return access.post(**body)


class KeyringVault:
    """Use macOS Keychain or Linux Secret Service without a plaintext fallback."""

    def __init__(self):
        """Select the native backend explicitly to avoid third-party fallback stores."""
        import sys

        if sys.platform == "darwin":
            from keyring.backends.macOS import Keyring
        else:
            from keyring.backends.SecretService import Keyring
        self.api = Keyring()

    def read(self) -> tuple[str, str] | None:
        """Return the saved (API URL, refresh key) pair or None if absent."""
        value = self.api.get_password(TARGET, "RHM")
        if value is None:
            return None
        return _saved_login(value)

    def save(self, url: str, secret: str) -> None:
        """Replace the refresh secret for the given API URL in the OS credential store."""
        origin(url)
        self.api.set_password(TARGET, "RHM", json.dumps([url, secret]))

    def clear(self) -> None:
        """Delete the local credential without contacting the server."""
        self.api.delete_password(TARGET, "RHM")
