"""The login card in the chat. When a task meets a login page and the vault holds nothing for that site, the question
the harness asks (handoff_rules) reaches the app as a card with username and password fields. Filled once, the two
go into the OS store (Windows Credential Manager), tied to that site, and the agent signs in with them now and on
every later task without asking again. "I'll log in myself" still works: log in in the browser, then tap Done.

The values travel app -> server once, over a connection from this computer or over --tls, and go straight into the
store: never into a message, the task history, a log or the model, which sees only their names (saved_logins).
A one-time code is never saved: it is new each time, so it is always asked.
"""
import re

import logger
import vault_store

LOCAL = ("127.0.0.1", "::1", "localhost")
REFUSED = ("Saving a password from this device needs the server started with --tls, so it does not cross the Wi-Fi "
           "in plain text. Log in yourself in the browser, then tap Done.")


def secure(ws) -> bool:
    """A password may be sent over this socket: it is wss, or it comes from this computer."""
    return ws.url.scheme in ("wss", "https") or bool(ws.client and ws.client.host in LOCAL)


def sites(host: str) -> list[str]:
    """The hosts a login saved on this page may be typed on: the page's host and its www twin."""
    host = host.lower().strip(".")
    bare = host[4:] if host.startswith("www.") else host
    return sorted({host, bare, "www." + bare})


def names(host: str) -> tuple[str, str]:
    """(username name, password name): BDJOBS_USER and BDJOBS_PASSWORD for www.bdjobs.com, or names made from the
    whole host when the short ones already belong to another site."""
    labels = [part for part in host.lower().split(".") if part and part != "www"] or ["site"]
    for base in (labels[0], "_".join(labels)):
        base = re.sub(r"[^A-Z0-9]", "_", base.upper())
        base = base if base[:1].isalpha() else "SITE_" + base
        pair = (base + "_USER", base + "_PASSWORD")
        if not any((got := vault_store.get(name)) and host.lower() not in got[1] for name in pair):
            return pair
    return pair


def save(host: str, username: str, password: str) -> tuple[str, str]:
    """Keep a login for this site. Raises ValueError with a reason the app can show (never the values)."""
    if not vault_store.available():
        raise ValueError("No password store on this computer (pip install keyring). Log in yourself in the browser, "
                         "then tap Done.")
    if not host or not username.strip() or not password:
        raise ValueError("Fill in both the username and the password.")
    logger.remember(username.strip())
    logger.remember_secret(password)
    user_name, pass_name = names(host)
    vault_store.put(user_name, username.strip(), sites(host))
    vault_store.put(pass_name, password, sites(host))
    return user_name, pass_name
