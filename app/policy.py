"""Index Markdown sections and retrieve the applicable rules with their sources."""

import math
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer

from .db import TODAY
from .tools import EFFECTIVE, fee_free_days

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = {}
for file in sorted((ROOT / "policies").glob("*.md")):
    title, *chunks = file.read_text(encoding="utf8").strip().split("\n## ")
    for chunk in chunks:
        head, body = chunk.split("\n", 1)
        number, heading = head.split(" | ")
        key = f"{file.stem}.{number}"
        SECTIONS[key] = {
            "id": key,
            "label": f"{title.strip()[2:]} §{number}",
            "heading": heading,
            "text": body.strip(),
        }


def tokens(text):
    return [
        t
        for t in re.findall("[a-z0-9]+", text.lower())
        if t
        not in "a an the i what about when are is how do does have to of can if for on in as this it and with my your there after before through days day".split()
    ]


KEYS = list(SECTIONS)
CORPUS = [" ".join((s["label"], s["heading"], s["text"])) for s in SECTIONS.values()]
WORDS = [Counter(tokens(text)) for text in CORPUS]
DF = Counter(w for bag in WORDS for w in bag)
AVERAGE = sum(sum(bag.values()) for bag in WORDS) / len(WORDS)
VECTOR = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
MATRIX = VECTOR.fit_transform(CORPUS)
# The immutable snapshot is separate from candidate claims returned by retrieval.
EVIDENCE = {key: (doc["label"], doc["heading"], doc["text"]) for key, doc in SECTIONS.items()}


def grounded(claims):
    """Extractive answers must match a section exactly, including numbers."""
    return all(
        c["id"] in EVIDENCE and (c["label"], c["heading"], c["text"]) == EVIDENCE[c["id"]]
        for c in claims
    )


def bm25(query):
    scores = {}
    for key, bag in zip(KEYS, WORDS):
        length = sum(bag.values()) / AVERAGE
        score = 0
        for word in set(tokens(query)):
            freq = bag[word]
            weight = math.log(1 + (len(WORDS) - DF[word] + 0.5) / (DF[word] + 0.5))
            score += weight * (2.5 * freq) / (freq + 1.5 * (0.25 + 0.75 * length))
        if score > 0:
            scores[key] = score
    return scores


def search(query, mode="hybrid"):
    lexical = bm25(query)
    scores = lexical
    if mode == "hybrid":
        similarities = (MATRIX @ VECTOR.transform([query]).T).toarray().ravel()
        vectors = {key: float(score) for key, score in zip(KEYS, similarities) if score >= 0.06}
        scores = Counter()
        for ranking in (lexical, vectors):
            for rank, k in enumerate(sorted(ranking, key=ranking.get, reverse=True)[:8], 1):
                scores[k] += 1 / (60 + rank)
    return [
        dict(SECTIONS[key], score=round(scores[key], 6))
        for key in sorted(scores, key=scores.get, reverse=True)[:5]
    ]


def _related(query, hits, expand=True):
    """Join matched sections to the exceptions and base rules they depend on."""
    q = query.lower()
    if not hits:
        return []

    def has(pattern):
        return re.search(pattern, q)

    if not covered(q):
        return []
    if not expand:
        return [hit["id"] for hit in hits[:3]]
    if has("fraud|hold") and has("enterprise"):
        return ["fraud.1", "tiers.1"]
    if has("fraud|hold"):
        return ["fraud.1"]
    if has("warranty|repair|manufacturing|accidental"):
        return ["warranty.1"]
    if has(r"\b(?:late|delay|delayed)\b") and has("deliver|shipment|shipping|parcel"):
        return ["shipping.2"]
    if has("approval|confirm|twice|duplicate|notes"):
        return ["approval.2" if has("notes") else "approval.1"]
    if has("cancel|after dispatch|before dispatch") and not has("shipping|delivery"):
        return ["cancellation.1"] + (
            ["cancellation.2"] if has("fail|timeout|times? out|timed out") else []
        )
    if (
        has("refund")
        and has(
            "timeline|processing|expect|duration|business|payment|where|receive|credited|credit|take|long.*refund|arrive|settle|when .*refund"
        )
        and not has("window|return")
    ):
        return ["refunds.3"]
    if has("shipping|deliver|sla|express|sikkim|ladakh|remote|late") and not has(
        "refund|return|fee|premium|enterprise|defect|damage|faulty"
    ):
        if has("late|delay"):
            return ["shipping.2"]
        return (["regions.1"] if has("ladakh|sikkim|remote") else []) + ["shipping.1"]
    if has("defect|damag|broken|faulty"):
        return ["defects.1", "defects.2", "refunds.1", "refunds.2"]
    if has("premium|addendum|enterprise|tier|standard|fee|charge|deduct|restock|return|refund"):
        ids = []
        if has("enterprise|tier"):
            ids.append("tiers.1")
        if has("premium|addendum|tier"):
            ids += (
                ["tiers.2", "addendum.1"]
                if has("november|before (1|december)")
                else ["addendum.1", "tiers.2"]
            )
        return ids + ["refunds.2", "refunds.1"]
    return []


# Fail closed on new subjects in a policy question. Function words and domain
# synonyms are allowed, but an unsupported qualifier requires staff review.
VOCABULARY = set(re.findall("[a-z]+", " ".join(CORPUS).lower())) | set(
    """
cancelled canceled cancelling canceling times out timeout timed restored delayed shipment overrides
a about above accept accidental according account accounts addendum affect after ago all
allow allowed am amount an and any anything applicable applied applies apply applying
approval april are areas around arrival arrive arrives as ask asking at august available
back bad be before benefits between beyond both bought broken but buyer by calculate
calculator can case change changed changes charge charged charges claim claims click
company compared condition conditions confirm confirmation confirmed conflict
conflicting considered cost costing could cover coverage covers credited customer
customers d damage damaged date day days deadline dec december deducted deduction
deductions default defect defective defects delay delayed delays delivered deliveries
delivery despite destination details did difference different do does done due duplicate
duration during earlier effective eligibility eligible end enterprise entitled estimate
even every example exception exceptions exempt exemption expect expenses expensive
explain express extended extra fast faster fault faulty february fee fees first
following for four fourteen frame fraud free from full generally get getting go goods
happen happens has have help higher hold how i if ill impact in include included is it
item items its january july june just know last late latest limit ll long longer m made
many march may me money months much my nd necessary need new ninety no normal notes nov
november oct october of offered old older on once one options or order orders ordinary
original originally our outside over override package paid pay paying payment people
period place please policies policy possible premium prepaid previous prior process
processed processing product products provide provided purchase purchased purchases
qualified quote rate rd re reason receive receives receiving reduce reduced refund
refundability refundable refunded refunds relates remote repair repairs replacing
required requirement restock restocking return returnable returning returns review rule
rules s same schedule sent september service settlement seven shipped shipping should
show since situation sla something soon st staff standard still stock support supposed t
take takes taking team tell terms th than that the their there these they thirty this
three tier time timeframe timeline times to too twenty twice two typically under until
updated upon us usually valid ve verified vs waive waived waivers want warranty was we
week weeks what when where whether which who why will window with within without work
works would written yes you your
""".split()
)


def covered(query):
    if re.search(
        r"same.day|next.day|premium (?:cost|price)|(?:cost|price) of|how much (?:is |does )?(?:a )?(?:premium|enterprise) (?:cost|membership)",
        query,
    ):
        return False
    return set(re.findall("[a-z]+", query)) <= VOCABULARY


def resolve(query, hits, expand=True):
    """Require a relevant retrieved anchor before following policy cross-references."""
    ids = _related(query, hits, expand)
    if not ids or not any(h["id"] in ids for h in hits):
        return []
    return ids


MONTHS = (
    "january february march april may june july august september october november december".split()
)
CALENDAR = re.compile(
    r"\b(?:(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})|(\d{4}-\d{2}-\d{2}))\b"
)


class UnclearDelivery(ValueError):
    pass


def delivery_context(query):
    """Day N is a hypothetical age. N days ago is relative to the demo clock."""
    # Normalise month-first input before comparing absolute and relative dates.
    query = re.sub(r"\b(" + "|".join(MONTHS) + r") (\d{1,2}),? (\d{4})\b", r"\2 \1 \3", query)
    dates = set()
    try:
        for day, month, year, iso in CALENDAR.findall(query):
            dates.add(
                date.fromisoformat(iso)
                if iso
                else date(int(year), MONTHS.index(month) + 1, int(day))
            )
    except ValueError as exc:
        raise UnclearDelivery from exc
    for age in re.findall(r"\b(\d{1,4}) days? ago\b", query):
        dates.add(TODAY - timedelta(days=int(age)))
    if len(dates) > 1 or any(d > TODAY for d in dates):
        raise UnclearDelivery
    delivered = next(iter(dates), None)
    days = re.findall(r"\bday (\d{1,4})\b", query)
    age = int(days[-1]) if days else (TODAY - delivered).days if delivered else None
    return delivered, age


def defect_expired(query, age):
    # "After 45 days" excludes day 45, which is still covered.
    after = re.search(r"\bafter (\d{1,4}) days?\b", query)
    return (age is not None and age > 45) or (after is not None and int(after[1]) >= 45)


def answer(query, ids):
    """Explain a clear fee scenario. Leave ambiguous dates to the cited conditions."""
    q = query.lower()
    delivered, age = delivery_context(q)
    if ids[0] == "shipping.2":
        return "Late delivery alone does not qualify for an automatic refund.", ids[0]
    if ids[0] == "defects.1" and defect_expired(q, age):
        return "The verified defect return window ends on day 45. This request is outside it.", ids[
            0
        ]
    if age is not None and set(ids) <= {
        "addendum.1",
        "tiers.2",
        "refunds.2",
        "refunds.1",
        "tiers.1",
    }:
        if age > 30 and "refunds.1" in ids:
            return "The ordinary return window has closed.", "refunds.1"
        if "tiers.1" in ids and "enterprise" in q and "premium" not in q:
            return "Enterprise customers are exempt from the fee.", "tiers.1"
        if "premium" in q and "enterprise" not in q and "addendum.1" in ids and "refunds.2" in ids:
            if delivered is None:
                return "The delivery date determines which Premium rule applies.", "addendum.1"
            if age <= fee_free_days("Premium", delivered):
                return (
                    "No restocking fee applies in this example.",
                    "addendum.1" if delivered >= EFFECTIVE else "refunds.2",
                )
            return "The default restocking fee applies in this example.", "refunds.2"
    if ids[0] == "fraud.1":
        return "A fraud hold takes priority over refund exceptions.", ids[0]
    if ids[0] == "defects.1":
        return "Verified defects have a separate return window.", ids[0]
    return "Here’s what the policy says.", None
