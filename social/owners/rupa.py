"""Dev owner: Rupa. Bangla first, gives her delivery terms in settings, never posts discounts."""

SETTINGS = {"lang": "bn", "topics": ("handloom", "saree", "wedding", "eid"),
            "facts": {"delivery": "ঢাকার ভিতরে ৮০ টাকা, বাইরে ১৫০ টাকা।"}}
NEVER = ("offer", "discount", "ছাড়", "অফার")
FILL = {"[PRICE]": "১,৮৫০", "[DELIVERY DETAILS]": "ঢাকার ভিতরে ৮০ টাকা, বাইরে ১৫০ টাকা",
        "[SIZE OR STOCK]": "১২ হাত, স্টকে আছে", "[ORDER STATUS]": "আজ কুরিয়ারে যাবে", "[YOUR ANSWER]": "ইনবক্সে জানাচ্ছি"}
ACCEPT = 0.92  # of the drafts that are otherwise fine
NOTICES = 0.6  # of the notices she bothers to acknowledge
HOUR = None  # she keeps the suggested time
