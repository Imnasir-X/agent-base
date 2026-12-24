"""Drafts: a post, a reply, a week's plan. TemplateWriter is offline and deterministic (model_writer.py uses a model).

A draft never states a price, a discount, stock or a delivery term the owner did not give: it leaves a
[PLACEHOLDER] that the owner must fill in before the card can be accepted.
"""
import re
from typing import Protocol

PLACEHOLDER = re.compile(r"\[[A-Z][A-Z /]+\]")
BASE_TOPICS = ("new arrivals", "care tips", "weaver stories", "offer", "delivery info", "wedding season")

POSTS = {
    "new arrivals": {"bn": "নতুন শাড়ি এসে গেছে ✨ পছন্দের রংটা ইনবক্স করে জানান।",
                     "en": "New sarees have arrived. Message us with the colour you like."},
    "care tips": {"bn": "যত্নের টিপস: হাতে বোনা শাড়ি ছায়ায় শুকান, রং ভালো থাকবে।",
                  "en": "Care tip: dry handloom sarees in the shade to keep the colour."},
    "weaver stories": {"bn": "প্রতিটি শাড়ির পেছনে একজন তাঁতির দিনের পর দিন পরিশ্রম।",
                       "en": "Behind every saree there are days of a weaver's work at the loom."},
    "offer": {"bn": "এই সপ্তাহের অফার: [OFFER DETAILS]। বিস্তারিত ইনবক্সে।",
              "en": "This week's offer: [OFFER DETAILS]. Message us for more."},
    "delivery info": {"bn": "ডেলিভারি তথ্য: [DELIVERY DETAILS]", "en": "Delivery information: [DELIVERY DETAILS]"},
    "wedding season": {"bn": "বিয়ের মৌসুম! কাতান আর বেনারসি দেখতে দোকানে আসুন।",
                       "en": "Wedding season is here. Come and see our Katan and Benarasi."},
}
REPLIES = {
    "price": {"bn": "দাম [PRICE] টাকা।", "en": "the price is [PRICE] taka."},
    "delivery": {"bn": "ডেলিভারি: [DELIVERY DETAILS]", "en": "about delivery: [DELIVERY DETAILS]"},
    "stock": {"bn": "স্টক/সাইজ: [SIZE OR STOCK]", "en": "about that: [SIZE OR STOCK]"},
    "order": {"bn": "দেরির জন্য দুঃখিত। আপনার অর্ডার: [ORDER STATUS]", "en": "sorry for the wait. Your order: [ORDER STATUS]"},
    "wholesale": {"bn": "পাইকারি বিষয়ে: [YOUR ANSWER]", "en": "about wholesale: [YOUR ANSWER]"},
    "other": {"bn": "প্রশ্নের জন্য ধন্যবাদ। [YOUR ANSWER]", "en": "thank you for asking. [YOUR ANSWER]"},
}


class Writer(Protocol):
    def draft_post(self, topic: str, voice_examples: list[str], lang: str) -> str: ...
    def draft_reply(self, question: str, context: dict) -> str: ...
    def week_plan(self, insights: dict, trends: list, recent_posts: list) -> list[dict]: ...


def best_hour(insights: dict) -> int:
    """The hour with the highest average reach; hours seen twice or more win over one lucky post."""
    rows = insights.get("by_hour", {})
    often = {h: v for h, v in rows.items() if v.get("posts", 0) >= 2} or rows
    return int(max(often, key=lambda h: (often[h]["reach"], h))) if often else 20


class TemplateWriter:
    def draft_post(self, topic: str, voice_examples: list[str], lang: str = "bn") -> str:
        if topic.startswith("#"):
            return {"bn": f"{topic} নিয়ে আমাদের হাতে বোনা শাড়ি দেখুন।",
                    "en": f"See our handloom sarees for {topic}."}.get(lang, "") + f" {topic}"
        return POSTS.get(topic, POSTS["new arrivals"]).get(lang) or POSTS["new arrivals"]["en"]

    def draft_reply(self, question: str, context: dict) -> str:
        """context: name, topic, lang, facts (what the owner stated, by topic)."""
        name = (context.get("name") or "").split(" ")[0]
        topic, lang = context.get("topic", "other"), context.get("lang", "en")
        fact = context.get("facts", {}).get(topic)
        body = fact or REPLIES.get(topic, REPLIES["other"])[lang]
        return f"{name}, {body}" if name else body

    def week_plan(self, insights: dict, trends: list, recent_posts: list) -> list[dict]:
        topics = list(BASE_TOPICS) + [t for t in trends if t.startswith("#")][:2]
        return [{"day": day, "topic": topics[day % len(topics)], "hour": best_hour(insights)} for day in range(len(topics))]
