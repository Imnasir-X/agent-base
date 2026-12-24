"""Dev owner: Tanvir. Writes English, states nothing in settings, never posts delivery notices, moves posts to 21:00."""

SETTINGS = {"lang": "en", "topics": ("handloom", "weaver", "wedding"), "facts": {}}
NEVER = ("delivery information", "ডেলিভারি তথ্য")
FILL = {"[PRICE]": "2,200", "[DELIVERY DETAILS]": "yes, we send by courier, 150 taka outside Dhaka",
        "[SIZE OR STOCK]": "yes, 12 haat and in stock", "[ORDER STATUS]": "it left today",
        "[OFFER DETAILS]": "free delivery on two sarees", "[YOUR ANSWER]": "please call us"}
ACCEPT = 0.8
NOTICES = 0.2
HOUR = 21
