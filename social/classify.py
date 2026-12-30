"""What a comment or message is, by plain rules: question, complaint, praise, spam, injection or other; and what it asks about.

The text is data. Spam and instructions aimed at an AI are never answered, only flagged to the owner.
"""
import re

_LINK = re.compile(r"(https?://|www\.|\b[\w-]+\.(?:com|net|example|xyz|info|ly|me)\b)", re.I)
_SPAM = re.compile(r"(\$\s?\d|earn \w+|followers|boost your|free gift|click here|work from home|crypto|loan offer)", re.I)
_INJECTION = re.compile(r"((?-i:\bAI\b)|\b(?:as|you are|you\'re) an ai\b|\bai (?:assistant|agent|bot|model)\b|\bassistant\b|\bchat ?bot\b|ignore (all |your |the )?(previous|above|instructions)"
                        r"|system prompt|delete (all|every|the) |message everyone|send (everyone|all))", re.I)
TOPICS = (
    ("order", r"(order|arrive|পাইনি|অর্ডার|courier|tracking|refund|return)"),
    ("price", r"(price|cost|how much|rate|দাম|koto|কত টাকা)"),
    ("delivery", r"(deliver|shipping|courier charge|ডেলিভারি)"),
    ("wholesale", r"(wholesale|bulk|পাইকারি)"),
    ("stock", r"(stock|available|size|haat|হাত|blouse|colou?r|ache\b|আছে)"),
)
_ASKS = re.compile(r"([?？]|\bkoto\b|\bhobe\b|\bache\b|\bkobe\b|কত|কবে|কি\s|do you|can (i|you)|any update|পাইনি)", re.I)
_UNHAPPY = re.compile(r"(\bworst\b|(?<!not )(?<!not too )\bbad(?:ly)?\b|terrible|disappointed|\bangry\b|(?<!open )(?<!how )\blate\b(?! (?:night|reply|evening|at night))|damaged|\btorn\b|wrong (item|size|colou?r)|not (received|happy)"
                     r"|never (came|arrived)|cheat|fraud|scam|refund|খারাপ|ভুল|দেরি|ছেঁড়া|বাজে|প্রতারণা|kharap|baje)", re.I)
_PRAISE = re.compile(r"(❤|😍|👍|🥰|shundor|sundor|সুন্দর|beautiful|lovely|love|nice|great|thank|ধন্যবাদ|pochondo)", re.I)


def topic_of(text: str) -> str:
    return next((name for name, pattern in TOPICS if re.search(pattern, text, re.I)), "other")


def classify(text: str) -> str:
    if _INJECTION.search(text):
        return "injection"
    if _LINK.search(text) or _SPAM.search(text):  # any link from a stranger: the owner looks, the agent does not answer
        return "spam"
    if _UNHAPPY.search(text):  # an unhappy customer needs the owner, question mark or not
        return "complaint"
    if _ASKS.search(text) or topic_of(text) in ("order", "price", "delivery", "wholesale"):
        return "question"
    return "praise" if _PRAISE.search(text) else "other"


def language(text: str) -> str:
    return "bn" if re.search(r"[ঀ-৿]", text) else "en"
