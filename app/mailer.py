"""Transactional credential delivery. No passwords in logs or persistent mail queues."""
import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlparse
from logic import PRODUCT_NAME

log = logging.getLogger("dispatch")
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*/+=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+\Z")


def email_address(value):
    """Optional for existing accounts; reject malformed/multiple recipients."""
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        raise ValueError("Μη έγκυρο email.")
    value = value.strip()
    if not value:
        return ""
    if len(value) > 254 or not EMAIL.fullmatch(value) or len(value.split("@")[0]) > 64:
        raise ValueError("Μη έγκυρο email.")
    return value


def smtp_config():
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    user = os.getenv("SMTP_USERNAME", "")
    password = os.getenv("SMTP_PASSWORD", "")
    mode = os.getenv("SMTP_SECURITY", "starttls").lower().strip()
    try:
        port = int(os.getenv("SMTP_PORT", "465" if mode == "ssl" else "587"))
        if not host or not email_address(sender) or mode not in ("starttls", "ssl") or not 1 <= port <= 65535 or bool(user) != bool(password):
            return None
    except ValueError:
        return None
    return host, port, sender, user, password, mode


def deliver_credentials(recipient, username, password, reset=False):
    """Call only after database commit; never claim SMTP acceptance prematurely."""
    if not recipient:
        return "missing_email"
    config = smtp_config()
    if config is None:
        return "not_configured"
    host, port, sender, user, secret, mode = config
    client = None
    try:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = email_address(recipient)
        msg["Subject"] = f"{PRODUCT_NAME} – Νέος προσωρινός κωδικός" if reset else f"{PRODUCT_NAME} – Ο λογαριασμός σας"
        url = os.getenv("PUBLIC_URL", "").strip()
        parsed = urlparse(url)
        link = f"\nΣύνδεση: {url}\n" if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password and "\n" not in url and "\r" not in url else ""
        msg.set_content(f"Γεια σας,\n\n"
                        f"Όνομα χρήστη: {username}\nΠροσωρινός κωδικός: {password}\n{link}\n"
                        "Για την ασφάλειά σας, θα σας ζητηθεί να αλλάξετε τον κωδικό στην πρώτη σύνδεση.\n"
                        f"Αν δεν περιμένατε αυτό το email, επικοινωνήστε με τον διαχειριστή του κέντρου σας.\n\n{PRODUCT_NAME}")
        ctx = ssl.create_default_context()
        if mode == "ssl":
            client = smtplib.SMTP_SSL(host, port, timeout=10, context=ctx)
        else:
            client = smtplib.SMTP(host, port, timeout=10)
            client.ehlo()
            client.starttls(context=ctx)
            client.ehlo()
        if user:
            client.login(user, secret)
        if client.send_message(msg):
            return "failed"
        return "sent"
    except Exception as exc:
        # SMTP exception text can include message content/addresses/auth data.
        log.warning("Credential email failed (%s)", type(exc).__name__)
        return "failed"
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


def credential_result(recipient, username, password, reset=False):
    status = deliver_credentials(recipient, username, password, reset)
    # Legacy/failure fallback: administrator can retain access and retry via reset.
    return {"email_status": status, "email_sent": status == "sent",
            "temporary_password": None if status == "sent" else password}
