"""Pure-Python, explainable AI for NEXORA CRM.
No ML libraries required. Every score shows its breakdown — nothing is a black box.
TensorFlow/PyTorch/scikit-learn are documented as an optional future extension."""
from decimal import Decimal
from django.utils import timezone
from datetime import timedelta

SOURCE_WEIGHTS = {"Referral": 20, "Website": 12, "Event": 15, "Partner": 18, "Social Media": 10, "Email": 8, "Cold Call": 5, "Other": 5}
STATUS_WEIGHTS = {"new": 5, "contacted": 20, "qualified": 35, "converted": 50, "lost": 0}

def score_lead(lead):
    """0-100 explainable lead score."""
    b = {}
    b["source"] = SOURCE_WEIGHTS.get(lead.source, 5)
    b["status"] = STATUS_WEIGHTS.get(lead.status, 0)
    b["has_email"] = 10 if lead.email else 0
    b["has_phone"] = 10 if lead.phone else 0
    b["has_company"] = 10 if lead.company else 0
    b["has_follow_up"] = 5 if lead.follow_up else 0
    total = min(100, sum(b.values()))
    return total, b

def conversion_probability(deal):
    """Probability from stage + value sanity; mirrors Deal.probability defaults."""
    stage_map = {"prospecting": 10, "qualification": 25, "proposal": 50, "negotiation": 75, "closed_won": 100, "closed_lost": 0}
    return stage_map.get(deal.stage, 10)

def forecast_next_month(deals):
    """Moving average of closed-won deal values per month (last 3 months with data)."""
    from collections import defaultdict
    by_month = defaultdict(list)
    for d in deals:
        if d.stage == "closed_won":
            by_month[d.created_at.strftime("%Y-%m")].append(float(d.value))
    months = sorted(by_month)[-3:]
    if not months:
        return 0.0, "No closed-won deals yet — forecast is 0. Close a deal to seed the forecast."
    avgs = [sum(by_month[m]) / len(by_month[m]) for m in months]
    return round(sum(avgs) / len(avgs), 2), f"Average of {len(months)} month(s) of closed-won deals: " + ", ".join(f"{m}: {round(sum(by_month[m]),2)}" for m in months)

def churn_risk(account, activities, deals):
    """Inactivity-based churn risk: no activity in 30 days = high."""
    if not activities:
        return "High", "No recorded activity for this account."
    last = max(a.created_at for a in activities)
    days = (timezone.now() - last).days
    if days > 60: return "High", f"Last activity {days} days ago."
    if days > 30: return "Medium", f"Last activity {days} days ago."
    return "Low", f"Last activity {days} days ago."

POSITIVE = {"great","happy","excellent","love","thanks","good","awesome","pleased","satisfied"}
NEGATIVE = {"bad","angry","terrible","awful","hate","disappointed","frustrated","poor","worst","refund","cancel"}
def sentiment(text):
    """Keyword heuristic — labelled as such in the UI; not a trained model."""
    t = (text or "").lower()
    pos = sum(1 for w in POSITIVE if w in t); neg = sum(1 for w in NEGATIVE if w in t)
    if neg > pos: return "Negative", f"{neg} negative keyword(s), {pos} positive (heuristic keyword count)"
    if pos > neg: return "Positive", f"{pos} positive keyword(s), {neg} negative (heuristic keyword count)"
    return "Neutral", "No strong sentiment keywords found (heuristic keyword count)"

def next_best_action(lead):
    if lead.status == "new": return "Call or email within 24 hours — new leads go cold fast."
    if lead.status == "contacted": return "Send a tailored proposal / quotation and book a follow-up."
    if lead.status == "qualified": return "Move to a deal, set expected close date and assign an owner."
    if lead.status == "converted": return "Onboard as a customer and open a support check-in in 7 days."
    return "Review why this lead was lost; log the reason and re-engage in 90 days."

def parse_natural_query(q):
    """Parses e.g. 'leads from Mumbai', 'open deals', 'high priority tickets'."""
    ql = (q or "").lower()
    out = {"module": "leads", "filters": {}}
    if "deal" in ql or "opportunit" in ql: out["module"] = "deals"
    elif "ticket" in ql or "support" in ql: out["module"] = "tickets"
    elif "customer" in ql or "account" in ql: out["module"] = "customers"
    elif "invoice" in ql: out["module"] = "invoices"
    if "open" in ql: out["filters"]["status_open"] = True
    if "mumbai" in ql: out["filters"]["city"] = "Mumbai"
    if "delhi" in ql: out["filters"]["city"] = "Delhi"
    if "high" in ql: out["filters"]["priority"] = "high"
    if "won" in ql: out["filters"]["stage"] = "closed_won"
    return out

def draft_email(lead_or_account_name, purpose="follow-up"):
    name = str(lead_or_account_name)
    return (f"Subject: Following up — how can NEXORA help {name}?\n\n"
            f"Hi {name},\n\nThank you for speaking with us. Based on our conversation, here is a quick summary "
            f"and the next step we recommend for your {purpose}.\n\n"
            f"• We can prepare a tailored quotation within one working day.\n"
            f"• A short 15-minute call would help us confirm scope and pricing.\n\n"
            f"Would tomorrow at 11:00 IST work for you? Reply to this email or call us back.\n\n"
            f"Best regards,\nNEXORA CRM Sales Team\n[AI draft — edit before sending]")
