"""Which controls do something at once? The words on them, the script behind them, or the address they lead to.
approver.py asks here before a click: a "Send!" that a script runs, a link that sends a form, a link to /delete?id=5.
A link that leads to a page is never judged by its words: "Post office opening hours" opens a page. No Playwright."""
import re

WORDS = ("checkout", "pay", "payment", "delete", "send", "buy", "purchase", "submit", "order",
         "refund", "remove", "transfer", "withdraw", "publish", "schedule", "share")
PHRASES = ("place order", "buy now", "submit order", "confirm order")
# Only on a control, never on a link that leads to a page: a button that says this does it at once.
_POST = re.compile(r"^(?:post|reply|comment|tweet|repost|পোস্ট|প্রকাশ)(?: (?:now|it|this|here|all|comment|reply|review|tweet|job|ad|করুন|করো))?$"
                   r"|^(?:add|leave) (?:a |your )?(?:comment|reply|review)$")
_DOES = {*WORDS, "donate", "subscribe", "unsubscribe", "deactivate", "invite", "enviar", "pagar", "comprar", "eliminar", "borrar",
         "publicar", "envoyer", "payer", "acheter", "supprimer", "publier", "senden", "bezahlen", "kaufen", "löschen"}
_DOES_PART = ("পাঠান", "পাঠাও", "পাঠিয়ে", "পরিশোধ", "জমা দিন", "জমা দাও", "প্রকাশ করুন", "भेजें", "भुगतान", "हटाएं", "खरीदें",
              "apply now", "book now", "confirm booking")
# In a form that posts, a script behind one of these may send it, although the browser does not call it a submit button.
_GO = re.compile(r"^(?:next|continue|yes|ok|okay|confirm|proceed|done|finish|save|accept|agree|i agree|register|join|sign up|apply|"
                 r"হ্যাঁ|ঠিক আছে|নিশ্চিত|সেভ|সংরক্ষণ|পরবর্তী)\b")
_PATHS = {"delete", "remove", "destroy", "refund", "pay", "buy", "purchase", "transfer", "withdraw"}
_PICKS = re.compile(r"\b(?:upload|attach|browse|choose|add|select|drop)\b.*\b(?:files?|photos?|images?|pictures?|cv|resume|documents?|attachments?)\b"
                    r"|^(?:upload|attach|browse|choose file)$|ফাইল|ছবি")
ENTER = re.compile(r"(?:^|\+)(?:enter|return|numpadenter|space)$")


def _label(el) -> str:
    """The control's words, in lower case and without signs; a name read twice ("Post Post") counts once."""
    words = re.findall(r"[^\W_]+(?:[\u0980-\u09ff\u0900-\u097f]+)*", str(el.get("text") or "").lower())
    half = len(words) // 2
    return " ".join(words[:half] if half and words[:half] == words[half:] else words)


def acts(el) -> bool:
    """A control (not a link to a page) that by its words, its script or its address does something at once."""
    raw, label = str(el.get("text") or "").lower(), _label(el)
    form = str(el.get("form_action") or "") if el.get("search") or el.get("submit") else ""
    if leads(str(el.get("path") or "")) or _PATHS & set(re.split(r"[/_.;-]", form.split("?")[0].lower())):
        return True
    if (el.get("tag") == "a" and not el.get("scripted")) or el.get("value") is not None or el.get("search"):
        return False
    if _POST.search(label) or set(label.split()) & _DOES or any(part in raw or part in label for part in _DOES_PART):
        return True
    return posts(el) and bool(el.get("sends") or _GO.search(label))


def leads(address: str) -> bool:
    """Does opening this address do it? /item/5/delete does, /refund?id=5 may; /refund and /blog/how-to-buy are pages."""
    path, _, query = address.lower().partition("?")
    parts = [part for part in path.split("/") if part]
    last = next((part for part in reversed(parts) if not part.isdigit()), "")
    return last in ("delete", "remove", "destroy") or (last in _PATHS and bool(query or parts[-1].isdigit()))


def posts(el) -> bool:
    return bool(el.get("in_form")) and (el.get("finder") or {}).get("get") is False


def picks_file(el) -> bool:
    """A button that by its words opens a file window: an upload may press it, although it stands in a form that posts."""
    return bool(_PICKS.search(_label(el))) and not set(_label(el).split()) & {"send", "submit", "pay", "delete", "buy"}


def save_hint(eid, elements) -> str:
    """The way on after a field is filled: the button of its form, by name and id, when the page shows one."""
    field = next((el for el in elements if str(el.get("id")) == str(eid)), {})
    button = next((el for el in elements if el.get("submit") and field.get("in_form") and el.get("in_form") == field["in_form"]
                   and el.get("form_action") == field.get("form_action")), None)
    return f"press {button['text']!r} (id {button['id']}) now" if button and button.get("text") else "save or submit"
