"""Nexora AI — ONE agent for the whole CRM.

Pure-Python intent engine that reads and writes the live database.
Optional "enhanced" mode: if OPENAI_API_KEY is set in the environment,
the agent may call OpenAI (gpt-4o-mini) with a CRM summary as context;
when unset it says so plainly and uses this local engine. No reply is
ever faked as an LLM reply.
"""
import json
import os
import re
import urllib.request
import urllib.error
from datetime import date, timedelta

from django.db.models import Sum, Q
from django.urls import reverse
from django.utils import timezone

from . import ai
from .models import Account, Activity, Deal, Invoice, Lead, Task, Ticket


def llm_available():
    return bool(os.environ.get("OPENAI_API_KEY"))


def _money(x):
    try:
        return f"₹{float(x):,.0f}"
    except Exception:
        return str(x)


def _lead_link(lead):
    return f"/leads/{lead.pk}/"


def _briefing(tenant, user):
    """Daily briefing: top 3 real next actions for this tenant."""
    items = []
    top = Lead.objects.filter(tenant=tenant, status__in=["new", "contacted", "qualified"]) \
        .order_by("-score", "-created_at").first()
    if top:
        items.append(f"Top lead: {top.name} (score {top.score}/100, {top.status}) — {ai.next_best_action(top)} See {_lead_link(top)}")
    overdue = Task.objects.filter(tenant=tenant, status__in=["todo", "in_progress"],
                                  due_date__lt=timezone.now().date()).order_by("due_date").first()
    if overdue:
        items.append(f"Overdue task: '{overdue.title}' was due {overdue.due_date} — finish or reassign it: /kanban/")
    unpaid = Invoice.objects.filter(tenant=tenant, status__in=["sent", "overdue"]) \
        .order_by("due_date").first()
    if unpaid:
        items.append(f"Unpaid invoice {unpaid.number} ({_money(unpaid.total())}, {unpaid.account}) — chase payment: /invoices/{unpaid.pk}/")
    at_risk = Deal.objects.filter(tenant=tenant, stage__in=["proposal", "negotiation"]) \
        .exclude(expected_close__isnull=True) \
        .filter(expected_close__lt=timezone.now().date()).order_by("expected_close").first()
    if at_risk:
        items.append(f"At-risk deal: '{at_risk.title}' ({_money(at_risk.value)}) expected close {at_risk.expected_close} has passed — follow up today: /deals/")
    if not items:
        items.append("All clear — no overdue tasks, unpaid invoices or at-risk deals. Add a lead to get started: /leads/new/")
    return items[:3]


def _summary(tenant):
    leads = Lead.objects.filter(tenant=tenant)
    deals = Deal.objects.filter(tenant=tenant)
    invoices = Invoice.objects.filter(tenant=tenant)
    won = deals.filter(stage="closed_won")
    pipeline = deals.exclude(stage__in=["closed_won", "closed_lost"]) \
        .aggregate(s=Sum("value"))["s"] or 0
    unpaid = sum((i.outstanding() for i in invoices.filter(status__in=["sent", "overdue"])), 0)
    return {
        "leads_total": leads.count(),
        "leads_by_status": {s: leads.filter(status=s).count() for s, _ in Lead._meta.get_field("status").choices},
        "open_deals": deals.exclude(stage__in=["closed_won", "closed_lost"]).count(),
        "pipeline_value": float(pipeline),
        "won_value": float(won.aggregate(s=Sum("value"))["s"] or 0),
        "unpaid_invoices": float(unpaid),
        "open_tickets": Ticket.objects.filter(tenant=tenant, status__in=["open", "in_progress"]).count(),
        "overdue_tasks": Task.objects.filter(tenant=tenant, status__in=["todo", "in_progress"],
                                            due_date__lt=timezone.now().date()).count(),
    }


def _enhanced_reply(message, tenant):
    """Optional real LLM call. Returns None on any failure (caller falls back)."""
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        return None
    try:
        payload = json.dumps({
            "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            "messages": [
                {"role": "system", "content": "You are Nexora AI, a CRM assistant. Answer only from the CRM summary given; never invent numbers, names or dates. Keep replies short and practical."},
                {"role": "user", "content": f"CRM summary: {json.dumps(_summary(tenant))}\nQuestion: {message}"},
            ],
            "temperature": 0.2,
        }).encode()
        req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=payload,
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


def run_agent(tenant, user, message, conversation=None):
    """Parse a user message, optionally act on the DB, return (reply_text, created_objects).

    created_objects is a list of dicts {type, id, label, url} for the UI/API.
    """
    from .models import AgentConversation, AgentMessage
    text = (message or "").strip()
    low = text.lower()
    created = []
    s = _summary(tenant)

    def reply(t):
        return t, created

    if not text:
        return reply("Tell me what to do — e.g. 'pipeline value', 'create lead Priya Sharma priya@x.com 9876543210', 'show top leads', 'daily briefing', or 'draft email to Acme about pricing'.")

    # --- daily briefing / next best action ---
    if any(k in low for k in ("briefing", "daily briefing", "what should i do", "next best action", "next-best-action", "what's next", "whats next")):
        items = _briefing(tenant, user)
        return reply("Your Nexora AI daily briefing:\n" + "\n".join(f"{i+1}. {x}" for i, x in enumerate(items)))

    # --- create lead: create lead <Name> <email> <phone> ---
    m = re.search(r"create\s+lead\s+(.+)", low)
    if m:
        # parse from original text after "create lead"
        idx = low.find("create lead") + len("create lead")
        rest = text[idx:].strip()
        email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", rest)
        phone = re.search(r"\b\d{6,15}\b", rest)
        name = rest
        if email:
            name = name.replace(email.group(0), "")
        if phone:
            name = name.replace(phone.group(0), "")
        name = re.sub(r"\s+", " ", name).strip(" ,-")
        if not name:
            return reply("I need a name to create a lead — try: create lead Priya Sharma priya@example.com 9876543210")
        email_v = email.group(0) if email else ""
        phone_v = phone.group(0) if phone else ""
        if email_v and Lead.objects.filter(tenant=tenant, email__iexact=email_v).exists():
            return reply(f"A lead with email {email_v} already exists in this workspace — I did not create a duplicate.")
        if phone_v and Lead.objects.filter(tenant=tenant, phone=phone_v).exists():
            return reply(f"A lead with phone {phone_v} already exists in this workspace — I did not create a duplicate.")
        lead = Lead.objects.create(tenant=tenant, name=name, email=email_v, phone=phone_v, source="Website", notes="Created by Nexora AI agent")
        lead.score, _ = ai.score_lead(lead)
        lead.save()
        created.append({"type": "lead", "id": lead.pk, "label": lead.name, "url": _lead_link(lead)})
        return reply(f"Done — created lead {lead.name} (AI score {lead.score}/100). {_lead_link(lead)}")

    # --- create task: create task <title> [tomorrow / YYYY-MM-DD] ---
    m = re.search(r"create\s+task\s+(.+)", low)
    if m:
        idx = low.find("create task") + len("create task")
        title = text[idx:].strip()
        due = None
        if "tomorrow" in low:
            due = timezone.now().date() + timedelta(days=1)
            title = re.sub(r"\btomorrow\b", "", title, flags=re.I).strip()
        else:
            dm = re.search(r"(\d{4}-\d{2}-\d{2})", title)
            if dm:
                due = date.fromisoformat(dm.group(1))
                title = title.replace(dm.group(1), "").strip()
        if not title:
            return reply("I need a task title — try: create task Call Rahul tomorrow")
        task = Task.objects.create(tenant=tenant, title=title, status="todo", priority="Medium",
                                   assigned_to=user, due_date=due)
        created.append({"type": "task", "id": task.pk, "label": task.title, "url": "/kanban/"})
        return reply(f"Done — created task '{task.title}'" + (f", due {due}" if due else "") + ". See it on the Kanban board: /kanban/")

    # --- draft email to <name> about <topic> ---
    m = re.search(r"draft\s+email\s+to\s+(.+?)(?:\s+about\s+(.+))?$", low)
    if m:
        idx = low.find("draft email to") + len("draft email to")
        rest = text[idx:].strip()
        topic = "follow-up"
        if " about " in rest.lower():
            name_part, topic = re.split(r"\s+about\s+", rest, flags=re.I)
        else:
            name_part = rest
        draft = ai.draft_email(name_part.strip(), topic.strip())
        return reply("Here is your AI draft — edit before sending:\n\n" + draft)

    # --- summarise customer <name> ---
    m = re.search(r"summar(y|ise|ize)\s+(?:customer|account|client)\s+(.+)", low)
    if m:
        name = re.sub(r".*?(customer|account|client)\s+", "", text, flags=re.I).strip()
        acc = Account.objects.filter(tenant=tenant, name__icontains=name).first()
        if not acc:
            return reply(f"I could not find a customer matching '{name}' in this workspace.")
        deals = Deal.objects.filter(tenant=tenant, account=acc)
        invs = Invoice.objects.filter(tenant=tenant, account=acc)
        tkts = Ticket.objects.filter(tenant=tenant, account=acc, status__in=["open", "in_progress"])
        acts = ai.churn_risk(acc, Activity.objects.filter(related_account=acc), deals)
        return reply(f"{acc.name} ({acc.type}, {acc.city or 'no city'}, segment: {acc.segment or '—'}): "
                     f"{deals.count()} deal(s) worth {_money(sum((d.value for d in deals), 0))}, "
                     f"{invs.count()} invoice(s), {tkts.count()} open ticket(s), churn risk {acts[0]} — {acts[1]}")

    # --- top leads ---
    if "top lead" in low or "best lead" in low or "show top" in low:
        top = Lead.objects.filter(tenant=tenant).order_by("-score", "-created_at")[:5]
        if not top:
            return reply("No leads yet — create one and I will rank it.")
        lines = [f"{i+1}. {l.name} — score {l.score}/100, {l.status}, {l.city or '—'} — {_lead_link(l)}" for i, l in enumerate(top)]
        return reply("Top leads by AI score:\n" + "\n".join(lines))

    # --- counts / summaries ---
    if "pipeline" in low or "deal" in low:
        return reply(f"Pipeline: {s['open_deals']} open deal(s) worth {_money(s['pipeline_value'])}; "
                     f"closed-won so far {_money(s['won_value'])}. See /pipeline/")
    if "unpaid" in low or "invoice" in low or "outstanding" in low:
        return reply(f"Unpaid invoices total {_money(s['unpaid_invoices'])}. See /invoices/ and /finance/")
    if "ticket" in low:
        return reply(f"{s['open_tickets']} open ticket(s). See /tickets/")
    if "overdue" in low or "task" in low:
        return reply(f"{s['overdue_tasks']} overdue task(s). See /kanban/")
    if "lead" in low:
        by = ", ".join(f"{k}: {v}" for k, v in s["leads_by_status"].items() if v)
        return reply(f"{s['leads_total']} lead(s) in total ({by or 'none yet'}). See /leads/")
    if "revenue" in low or "forecast" in low:
        f, note = ai.forecast_next_month(Deal.objects.filter(tenant=tenant))
        return reply(f"Forecast for next month: {_money(f)}. {note}")
    if "help" in low or "what can you do" in low:
        return reply("I can: summarise pipeline, leads, invoices, tickets and tasks; create a lead or task; show top leads; summarise a customer; draft an email; and give your daily briefing. Try 'daily briefing' or 'create lead Priya Sharma priya@example.com 9876543210'.")
    if low in ("hi", "hello", "hey", "good morning", "good afternoon", "good evening"):
        return reply("Hello! I am Nexora AI. Ask me for your daily briefing, pipeline value, top leads — or tell me to create a lead or task.")

    # --- optional real LLM, only when a key is configured ---
    if llm_available():
        enhanced = _enhanced_reply(text, tenant)
        if enhanced:
            return reply(f"[Enhanced answer — OpenAI, key configured]\n{enhanced}")
        return reply("I tried the enhanced (OpenAI) answer but the provider call failed, so here is the local answer instead: " + _fallback_summary(s))

    return reply(_fallback_summary(s) + "\n\nTip: try 'daily briefing', 'pipeline value', 'top leads', or 'help'.")


def _fallback_summary(s):
    return (f"Here is your CRM at a glance: {s['leads_total']} lead(s), {s['open_deals']} open deal(s) "
            f"worth ₹{s['pipeline_value']:,.0f}, ₹{s['unpaid_invoices']:,.0f} unpaid, "
            f"{s['open_tickets']} open ticket(s), {s['overdue_tasks']} overdue task(s).")
