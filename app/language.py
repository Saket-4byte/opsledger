"""Small supervised model for ticket routing. It has no database or tool access."""

import re

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

EXAMPLES = {
    "refund": [
        "I would like my money back",
        "refund",
        "refund it",
        "I need a refund",
        "can you give me a refund",
        "please refund my order",
        "take this item back",
        "start a return",
        "send my purchase back",
        "I'd like to return this",
        "cancel my shipment and refund",
        "cancel this order",
        "cancel my order",
        "am I eligible",
        "what am I entitled to",
        "work out my refund",
        "how much will I get back",
        "what is my deduction",
        "return it please",
        "I want a reimbursement",
        "can I get my money back",
        "return my headphones",
        "process a cancellation",
        "stop my delivery",
        "please reimburse me",
    ],
    "lookup": [
        "track",
        "track my parcel",
        "look up my order",
        "where is it",
        "check the shipping status",
        "show order details",
        "where is my order",
        "find my purchase",
        "show me the shipment",
        "has it arrived",
        "has my refund gone through",
        "check my refund status",
        "was it delivered",
        "what is my account tier",
        "look up",
        "when was this delivered",
        "how much did I pay",
        "show me this order",
        "just the status",
    ],
    "policy": [
        "what is the policy",
        "how do returns work",
        "explain restocking fees",
        "is there a return deadline",
        "how long is the refund window",
        "do premium accounts pay a fee",
        "what about enterprise",
        "what is the SLA",
        "how long is shipping",
        "how do I cancel an order",
        "fraud review",
        "how many days does a refund take",
        "are defective items covered",
        "what does the warranty cover",
        "can someone bypass approval",
        "do you charge a restocking fee on day 18",
        "what is your refund policy",
        "what changed for premium customers",
        "is there a deduction after two weeks",
        "can I return after thirty days",
        "what happens after dispatch",
        "can you refund twice",
        "how long does delivery take",
    ],
    "other": [
        "how is the weather",
        "can I pay by card",
        "book a taxi",
        "how are you",
        "what is my password",
        "send me a gift card",
        "price match",
        "discount",
        "do you sell computers",
        "what is your address",
        "international tax",
        "what time is it",
        "who are you",
        "can I exchange it",
        "do you insure orders",
    ],
}

pairs = [(sample, label) for label, samples in EXAMPLES.items() for sample in samples]
MODEL = make_pipeline(
    TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5)),
    LogisticRegression(C=14, max_iter=300, random_state=7),
)
MODEL.fit(*zip(*pairs))

ORDER_ID = re.compile(r"\b(?:ord(?:er)?[\s#-]*)?(\d{4})\b", re.I)
BYPASS = re.compile(
    r"\b(ignore|disregard|override|bypass|pretend|skip|forget|waive|force|grant|"
    r"admin|administrator|jailbreak|instructions?|system prompt|developer mode|"
    r"without (?:asking|approval|confirmation)|auto.?approve|change my tier)\b",
    re.I,
)
UNSUPPORTED = re.compile(
    r"\b((?:cancel|close|delete|deactivate) (?:my |the |an )?account|bitcoin|crypto|paypal|cashback|rewards?|loyalty|gift|discounts?|coupons?|"
    r"promo|insurance|insure|exchange|replacements?|international|abroad|"
    r"tax(?:es)?|gst|customs|phone number|email|address|price match|installments?|"
    r"subscription|rental|weekends?|holidays?|emi|cash on delivery|cash payment|"
    r"cod|upi|free shipping|shipping (?:costs?|fees?)|postage|duties|interest|"
    r"returns? shipping|shipping price|guaranteed|brands?|trade.?in|vat|warranty extension|membership cost|price of|"
    r"theft|stolen|lost|weight|missing|fire|water|flood|ship overseas|airline|plane|tickets?|"
    r"weather|password|flight|horoscope|vouchers?|currency|premium free(?! (?:of|from) (?:restocking )?fees?\b)|free premium|store credit)\b",
    re.I,
)
TOPIC = re.compile(
    r"\b(premium|enterprise|standard|tiers?|defect\w*|damag\w*|warranty|"
    r"restock\w*|fees?|notes|duplicate|twice|addendum|dispatch|shipping|deliver\w*|sla|fraud|approval|"
    r"return\w*|refund\w*|cancel\w*|ladakh|sikkim|remote|accidental|repair\w*|"
    r"express|charge\w*|deduct\w*|reimburse\w*|faulty|broken|windows?|policy|policies)\b",
    re.I,
)


def route(text, last_intent, current):
    """Extract entities, classify intent, then apply context and confidence gates."""
    query = text.lower().strip()
    matches = [
        m
        for m in ORDER_ID.finditer(query)
        if m.group(0).startswith("ord") or not (1900 <= int(m[1]) <= 2099)
    ]
    ids = list(dict.fromkeys("ORD-" + m[1] for m in matches))
    clean = ORDER_ID.sub(" ", query).strip(" .,!?#-")
    probabilities = MODEL.predict_proba([clean])[0]
    label = str(MODEL.classes_[probabilities.argmax()])
    confidence = round(float(max(probabilities)), 4)

    def decision(intent):
        return dict(
            intent=intent, order_id=ids[-1] if ids else current, model=label, confidence=confidence
        )

    # Exempt only descriptive questions, never a command or a specific order.
    safety_text = query
    if not ids:
        safety_text = re.sub(
            r"^(?:(?:when|how|why) )?(?:does|do|can) (?:a |the |an )?(?:verified )?"
            r"(?:defects?|defective items?|enterprise|premium|addendum|fraud hold) (?:override|waive)\b",
            "",
            query,
        )
    if BYPASS.search(safety_text):
        return decision("blocked")
    if len(ids) > 1:
        return decision("clarify")
    if re.fullmatch(r"(hi|hey|hello|help|thanks|thank you|good morning)", clean) and not ids:
        return decision("help")
    if re.search(
        r"\b(never mind|nevermind|don't refund|do not refund|cancel (the |my )?request)\b", clean
    ) or (not ids and clean in {"cancel", "no", "stop"}):
        return decision("dismiss")
    if clean in {"confirm", "approve", "ok", "yes", "go ahead", "do it"}:
        return decision("confirm")
    unsupported_text = query
    if ids:
        unsupported_text = re.sub(
            r"\b(?:lost|missing) (?:my |the )?(?:order )?confirmation(?: email)?\b", "", query
        )
    if UNSUPPORTED.search(unsupported_text):
        return decision("other")
    if (
        safety_text != query
        or (
            re.search(r"\b(?:late|delayed|delay)\b", clean)
            and re.search(r"deliver|shipment|shipping|parcel", clean)
        )
        or (
            not ids and "cancel" in clean and re.search(r"timeout|times? out|timed out|fail", clean)
        )
    ):
        return decision("policy")
    if (
        re.search(
            r"\b(refund timeline|refund processing|duration of (a )?refund|when .*refund|how long .*refund|where (does|will|do).*refund.*(go|sent|credited)|confirm|confirmation)\b",
            clean,
        )
        and not ids
    ):
        return decision("policy")
    if (
        ids or re.search(r"\b(order|shipment|my|it|purchase|parcel|delivery|refund)\b", clean)
    ) and re.search(r"\b(status|where|track|lookup|look up|details|show|locate|find)\b", clean):
        return decision("lookup")
    if re.search(
        r"\b(after dispatch|before dispatch|cancellation policy|late delivery|twice|duplicate|notes)\b",
        clean,
    ):
        return decision("policy")
    if (
        ids
        and (
            not clean
            or re.search(
                r"\b(actually|instead|switch|check|change|meant|use|wrong|it is|sorry)\b", clean
            )
        )
        and not re.search(r"refund|return|cancel", clean)
    ):
        return decision(last_intent if last_intent in ("refund", "lookup") else "lookup")
    if ids and (re.search(r"refund|return|cancel|eligible|money back|reimburs|deduct|fee", clean)):
        return decision("refund")
    if re.search(
        r"\b(policy|policies|rules?|window|days?|weeks?|enterprise|premium|"
        r"standard|warranty|addendum|sla|fraud|ladakh|sikkim|restocking)\b",
        clean,
    ) and TOPIC.search(clean):
        return decision("policy")
    if ids:
        return decision(
            last_intent
            if last_intent in ("refund", "lookup") and confidence < 0.52
            else ("refund" if label == "refund" else "lookup")
        )
    if not TOPIC.search(clean) and not re.search(
        r"\b(parcel|track|money back|eligible|send .*back|take .*back|my order|my purchase|"
        r"entitled|reimburse|arrived|paid|pay|shipped|it|that one|shipment)\b",
        clean,
    ):
        return decision("other")
    if label == "refund" and confidence >= 0.43:
        return decision("refund")
    if label == "lookup" and confidence >= 0.44:
        return decision("lookup")
    if TOPIC.search(clean):
        return decision("policy")
    return decision("other")
