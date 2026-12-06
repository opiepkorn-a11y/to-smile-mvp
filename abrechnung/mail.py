"""E-Mail-Versand über Resend (gleiche Zugangsdaten wie die Hinweis-Mails der Auftrags-App).

Umgebungsvariablen: RESEND_API_KEY, HINWEIS_ABSENDER (bzw. RECHNUNG_ABSENDER).
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request


class VersandFehler(Exception):
    pass


def bereit() -> bool:
    return bool(os.getenv("RESEND_API_KEY"))


def absender() -> str:
    return os.getenv("RECHNUNG_ABSENDER") or os.getenv("HINWEIS_ABSENDER") or "To Smile <onboarding@resend.dev>"


def senden(empfaenger: str, betreff: str, html: str, anhaenge: list[tuple[str, bytes]] = (),
           antwort_an: str = "") -> str:
    api_key = os.getenv("RESEND_API_KEY")
    if not api_key:
        raise VersandFehler("Mailversand ist nicht eingerichtet (RESEND_API_KEY fehlt).")
    payload = {
        "from": absender(),
        "to": [empfaenger],
        "subject": betreff,
        "html": html,
        "attachments": [{"filename": name, "content": base64.b64encode(inhalt).decode("ascii")}
                        for name, inhalt in anhaenge],
    }
    if antwort_an:
        payload["reply_to"] = antwort_an
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                 "User-Agent": "To-Smile-Abrechnung/1.0", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as antwort:
            return json.loads(antwort.read().decode("utf-8")).get("id", "")
    except urllib.error.HTTPError as exc:
        raise VersandFehler(f"Mail konnte nicht gesendet werden: {exc.read().decode('utf-8', 'replace')}")
    except Exception as exc:  # Netzwerkfehler
        raise VersandFehler(f"Mail konnte nicht gesendet werden: {exc}")
