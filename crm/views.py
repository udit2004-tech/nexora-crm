"""NEXORA CRM web views — every button performs its real action."""
import csv, io, json, secrets, urllib.request, urllib.error
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from django.contrib.auth import views as auth_views
from django.contrib.auth.models import User
from django.contrib import messages
from django.http import HttpResponse, JsonResponse, Http404
from django.db.models import Sum, Count, Q
from django.utils import timezone
from django.utils.text import slugify
from django.core.mail import send_mail
from django.conf import settings
from django.views.decorators.http import require_POST
from datetime import timedelta
from .models import *
from .forms import *
from .utils import *
from . import ai
from .whatsapp import normalize_phone, build_wa_url, render_whatsapp_templates, TEMPLATE_LABELS
from . import excel_import
from .permissions import can
from . import emailing
from .security import (WebhookURLError, ping_webhook, rate_limit_clear,
                       rate_limit_exceeded, rate_limit_hit, validate_webhook_url)
from django.views.decorators.clickjacking import xframe_options_exempt

# ---------- helpers ----------
def tenant_qs(request, model):
    t = user_tenant(request)
    if request.user.is_superuser and not t:
        return model.objects.all()
    if not t: return model.objects.none()
    return model.objects.filter(tenant=t)

def _paginate(request, qs, n=20):
    from django.core.paginator import Paginator
    return Paginator(qs, n).get_page(request.GET.get("page"))

def _csv_cell(v):
    # NX-20: neutralise formula injection (= + - @, tab/CR prefix).
    s = str(v)
    if s[:1] in ("=", "+", "-", "@", "\t", "\r"): s = "'" + s
    return s
def _csv_response(filename, header, rows):
    r = HttpResponse(content_type="text/csv"); r["Content-Disposition"] = f'attachment; filename="{filename}"'
    w = csv.writer(r); w.writerow([_csv_cell(h) for h in header])
    for row in rows: w.writerow([_csv_cell(c) for c in row])
    return r

def _generic_list(request, model, template, form_class=None, search_fields=(), filter_params=()):
    qs = tenant_qs(request, model).order_by("-created_at")
    q = request.GET.get("q", "")
    if q and search_fields:
        cond = Q()
        for f in search_fields: cond |= Q(**{f"{f}__icontains": q})
        qs = qs.filter(cond)
    for p in filter_params:
        v = request.GET.get(p)
        if v: qs = qs.filter(**{p: v})
    sort = request.GET.get("sort")
    if sort in ("name","-name","-created_at","created_at"): qs = qs.order_by(sort)
    ctx = {"objects": _paginate(request, qs), "q": q, "model_name": model.__name__}
    if form_class: ctx["form"] = form_class(tenant=user_tenant(request))
    return render(request, template, ctx)

# ---------- public / auth ----------
def landing(request):
    if request.user.is_authenticated: return redirect("dashboard")
    return render(request, "crm/landing.html")

def register_view(request):
    if request.method == "POST" and rate_limit_hit(request, "register"):
        return HttpResponse("Too many registration attempts. Please try again later.", status=429)
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            if User.objects.filter(username=form.cleaned_data["username"]).exists():
                messages.error(request, "Username already taken."); return render(request, "crm/register.html", {"form": form})
            u = form.save(commit=False); u.set_password(form.cleaned_data["password"]); u.save()
            # P6-S-06: new accounts start unverified (existing users were
            # grandfathered by migration 0005).
            Profile.objects.get_or_create(user=u, defaults={"email_verified": False})
            base_slug = slugify(form.cleaned_data["company"]) or f"workspace-{u.id}"
            slug = base_slug; n = 2
            while Tenant.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{n}"; n += 1
            tenant = Tenant.objects.create(name=form.cleaned_data["company"], slug=slug)
            CompanyProfile.objects.create(tenant=tenant)
            Membership.objects.create(user=u, tenant=tenant, role="CompanyAdmin")
            if emailing.verification_required():
                # No auto-login until the email link is confirmed.
                emailing.send_verification_email(request, u)
                return redirect("verify_email_sent")
            login(request, u)
            if not emailing.email_delivery_configured():
                messages.warning(request, "Your workspace is ready. Email is not configured on this server yet, so your email address could not be verified and password-reset email will not work until the owner configures SMTP.")
            else:
                messages.success(request, f"Welcome to NEXORA, {u.first_name or u.username}! Your workspace '{tenant.name}' is ready.")
            return redirect("dashboard")
    else: form = RegisterForm()
    return render(request, "crm/register.html", {"form": form})

def login_view(request):
    if request.method == "POST":
        username = request.POST.get("username", "")
        if rate_limit_exceeded(request, "login", username):
            return HttpResponse("Too many failed login attempts. Please try again later.", status=429)
        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            candidate = form.get_user()
            if emailing.verification_required() and not emailing.is_verified(candidate):
                messages.error(request, "Please verify your email address first. Use the resend form below if the link has expired.")
                return render(request, "crm/login.html", {"form": form, "show_resend": True})
            rate_limit_clear(request, "login", username)
            login(request, candidate)
            # Customer-role users belong in the portal, not the dashboard.
            return redirect("customer_portal" if user_role(request) == "Customer" else "dashboard")
        rate_limit_hit(request, "login", username)
        messages.error(request, "Invalid username or password.")
    else: form = AuthenticationForm()
    return render(request, "crm/login.html", {"form": form})

@require_POST
def logout_view(request):
    logout(request); return redirect("landing")

# ---------- email verification (P6-S-06) ----------
def verify_email_sent(request):
    return render(request, "crm/verify_sent.html",
                  {"email_configured": emailing.email_delivery_configured()})

def verify_email_view(request, token):
    """GET shows a confirm page (mail scanners/prefetch must not burn
    the link); POST performs the verification."""
    user = emailing.parse_verification_token(token)
    if user is None:
        return render(request, "crm/verify_email.html", {"invalid": True}, status=400)
    if request.method == "POST":
        emailing.mark_verified(user)
        messages.success(request, "Your email address is verified. Please log in.")
        return redirect("login")
    return render(request, "crm/verify_email.html", {"invalid": False})

@require_POST
def verify_email_resend(request):
    identity = (request.POST.get("identity", "") or "").strip()
    if rate_limit_hit(request, "verify_resend", identity):
        return HttpResponse("Too many verification requests. Please try again later.", status=429)
    user = (User.objects.filter(email__iexact=identity).first()
            or User.objects.filter(username__iexact=identity).first())
    # Generic response either way: never reveal whether an account exists.
    if user is not None and not emailing.is_verified(user):
        emailing.send_verification_email(request, user)
    messages.info(request, "If that account exists and is not yet verified, a verification link has been sent.")
    return redirect("login")

class HonestPasswordResetView(auth_views.PasswordResetView):
    """P6-S-06: never pretend a reset email was sent when SMTP is not
    configured in production; say so plainly instead."""
    template_name = "crm/password_reset.html"
    def dispatch(self, request, *args, **kwargs):
        if not emailing.email_delivery_configured() and not settings.DEBUG:
            return render(request, "crm/password_reset_unavailable.html", status=503)
        if request.method == "POST" and rate_limit_hit(request, "password_reset", request.POST.get("email", "")):
            return HttpResponse("Too many password-reset requests. Please try again later.", status=429)
        return super().dispatch(request, *args, **kwargs)
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["email_configured"] = emailing.email_delivery_configured()
        return ctx

@login_required
def otp_demo(request):
    """Demo OTP only (NX-06): shows how a code flow looks, verifies nothing
    real, and NEVER sets mfa_enabled. Real MFA (TOTP) is a separate,
    separately approved implementation — this page must not claim it."""
    import hashlib
    code = hashlib.sha256(f"{request.user.id or 0}-{timezone.now().strftime('%Y%m%d%H%M')}".encode()).hexdigest()[:6].upper()
    if request.method == "POST":
        if request.POST.get("code","").strip().upper() == code:
            messages.info(request, "Demo code matched. This is a demo only — MFA is NOT enabled on your account.")
            return redirect("profile")
        messages.error(request, "Wrong code — try again (code changes every minute).")
    return render(request, "crm/otp.html", {"code": code})

@login_required
def profile_view(request):
    p, _ = Profile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        p.phone = request.POST.get("phone",""); p.designation = request.POST.get("designation",""); p.save()
        request.user.first_name = request.POST.get("first_name","")
        new_email = request.POST.get("email","").strip()
        email_changed = new_email != request.user.email
        request.user.email = new_email; request.user.save()
        if email_changed:
            # P6-S-06: a changed address must be verified again.
            p.email_verified = False; p.email_verified_at = None; p.save(update_fields=["email_verified", "email_verified_at"])
            if emailing.verification_required():
                emailing.send_verification_email(request, request.user)
                messages.info(request, "Profile saved. A verification link was sent to your new email address.")
                return redirect("profile")
        messages.success(request, "Profile saved."); return redirect("profile")
    return render(request, "crm/profile.html", {"profile": p})

def _safe_back(request, default="/dashboard/"):
    from django.utils.http import url_has_allowed_host_and_scheme
    ref = request.META.get("HTTP_REFERER", default)
    return ref if url_has_allowed_host_and_scheme(ref, allowed_hosts={request.get_host()}) else default
def set_theme(request):
    request.session["theme"] = "light" if request.session.get("theme","dark")=="dark" else "dark"
    return redirect(_safe_back(request))
def set_lang(request):
    # NX-17: honest label lives in base.html — this only flips one dashboard word.
    request.session["lang"] = "hi" if request.session.get("lang","en")=="en" else "en"
    return redirect(_safe_back(request))

# ---------- dashboard ----------
def _dashboard_insights(t, leads, deals, invoices, tickets, tasks):
    """AI insights strip: top lead, at-risk deals, overdue items — live data only."""
    insights = []
    top = leads.order_by("-score", "-created_at").first()
    if top:
        insights.append(f"Top lead: {top.name} (score {top.score}/100) — {ai.next_best_action(top)}")
    at_risk = deals.filter(stage__in=["proposal", "negotiation"]).exclude(expected_close__isnull=True).filter(expected_close__lt=timezone.now().date())
    for d in at_risk[:2]:
        insights.append(f"At-risk deal: '{d.title}' ({d.value}) — expected close {d.expected_close} has passed.")
    overdue_tasks = tasks.filter(status__in=["todo", "in_progress"], due_date__lt=timezone.now().date()).count()
    if overdue_tasks:
        insights.append(f"{overdue_tasks} overdue task(s) — clear them from the Kanban board.")
    overdue_inv = invoices.filter(status__in=["sent", "overdue"]).exclude(due_date__isnull=True).filter(due_date__lt=timezone.now().date()).count()
    if overdue_inv:
        insights.append(f"{overdue_inv} overdue invoice(s) — chase payment from Finance.")
    if not insights:
        insights.append("All clear — no at-risk deals or overdue items. Ask Nexora AI for your daily briefing.")
    return insights

@login_required
def dashboard(request):
    t = user_tenant(request)
    if not t and not request.user.is_superuser:
        messages.warning(request, "No workspace found — register a company or ask an admin to add you.")
        return render(request, "crm/dashboard.html", {"kpis": {}})
    leads = tenant_qs(request, Lead); deals = tenant_qs(request, Deal)
    invoices = tenant_qs(request, Invoice); tickets = tenant_qs(request, Ticket); tasks = tenant_qs(request, Task)
    won = deals.filter(stage="closed_won")
    revenue = won.aggregate(s=Sum("value"))["s"] or 0
    outstanding = sum((inv.outstanding() for inv in invoices.prefetch_related("payments", "credit_notes")), Decimal("0"))
    forecast, forecast_note = ai.forecast_next_month(deals)
    funnel = {s: deals.filter(stage=s).count() for s, _ in PIPELINE_STAGES}
    monthly = {}
    for d in won:
        k = d.created_at.strftime("%Y-%m"); monthly[k] = monthly.get(k, 0) + float(d.value)
    ctx = {"kpis": {"leads": leads.count(), "deals": deals.count(), "revenue": revenue,
            "outstanding": outstanding, "open_tickets": tickets.filter(status__in=["open","in_progress"]).count(),
            "tasks_due": tasks.filter(status__in=["todo","in_progress"]).count(),
            "conversion": round(100*leads.filter(status="converted").count()/max(1,leads.count()),1),
            "forecast": forecast},
        "forecast_note": forecast_note, "funnel": funnel,
        "monthly_labels": list(monthly.keys()), "monthly_values": list(monthly.values()),
        "recent_leads": leads.order_by("-created_at")[:5], "recent_deals": deals.order_by("-created_at")[:5],
        "open_tickets": tickets.filter(status__in=["open","in_progress"]).order_by("-created_at")[:5],
        "due_tasks": tasks.filter(status__in=["todo","in_progress"]).order_by("due_date")[:8],
        "notifications": Notification.objects.filter(user=request.user).order_by("-created_at")[:10] if request.user.is_authenticated else [],
        # v2 AI insights strip — all driven by live data
        "insights": _dashboard_insights(t, leads, deals, invoices, tickets, tasks),
        # v2 getting-started checklist — real state, checked off as records are created
        "checklist": [
            ("Add your first lead", leads.exists(), "leads/new/"),
            ("Add a customer", tenant_qs(request, Account).exists(), "customers/new/"),
            ("Create a deal", deals.exists(), "deals/new/"),
            ("Add a product", tenant_qs(request, Product).exists(), "products/new/"),
            ("Raise / receive a ticket", tickets.exists(), "tickets/new/"),
            ("Chat with Nexora AI", AgentConversation.objects.filter(tenant=t, user=request.user).exists(), "ai-agent/"),
        ] if t else []}
    return render(request, "crm/dashboard.html", ctx)

# ---------- search ----------
@login_required
def global_search(request):
    q = request.GET.get("q","").strip()
    ctx = {"q": q}
    if q:
        empty = Lead.objects.none()
        ctx.update({
            "leads": tenant_qs(request, Lead).filter(Q(name__icontains=q)|Q(email__icontains=q)|Q(company__icontains=q))[:10] if can(request, "leads") else empty,
            "accounts": tenant_qs(request, Account).filter(name__icontains=q)[:10] if can(request, "customers") else Account.objects.none(),
            "deals": tenant_qs(request, Deal).filter(title__icontains=q)[:10] if can(request, "deals") else Deal.objects.none(),
            "tickets": tenant_qs(request, Ticket).filter(title__icontains=q)[:10] if can(request, "tickets") else Ticket.objects.none()})
    return render(request, "crm/search.html", ctx)

# ---------- leads ----------
@login_required
def leads_list(request):
    return _generic_list(request, Lead, "crm/leads.html", LeadForm, ("name","email","company","city"), ("status","source"))

@login_required
def lead_create(request):
    form = LeadForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        t = user_tenant(request)
        if not t: messages.error(request, "No workspace."); return redirect("leads")
        email, phone = form.cleaned_data.get("email"), form.cleaned_data.get("phone")
        if email and Lead.objects.filter(tenant=t, email__iexact=email).exists():
            messages.error(request, f"Duplicate blocked: a lead with email {email} already exists in this workspace.")
            return render(request, "crm/form.html", {"form": form, "title": "New Lead"})
        if phone and Lead.objects.filter(tenant=t, phone=phone).exists():
            messages.error(request, f"Duplicate blocked: a lead with phone {phone} already exists in this workspace.")
            return render(request, "crm/form.html", {"form": form, "title": "New Lead"})
        lead = form.save(commit=False); lead.tenant = t
        lead.score, _ = ai.score_lead(lead); lead.save()
        audit(request, "CREATE", "Lead", lead.id, lead.name)
        if lead.assigned_to:
            notify(t, lead.assigned_to, f"Lead assigned to you: {lead.name} (score {lead.score}/100)")
        run_workflows(t, "lead_created", lead)
        messages.success(request, f"Lead {lead.name} created (AI score {lead.score}/100).")
        return redirect("leads")
    return render(request, "crm/form.html", {"form": form, "title": "New Lead"})

@login_required
def lead_detail(request, pk):
    lead = get_object_or_404(tenant_qs(request, Lead), pk=pk)
    score, breakdown = ai.score_lead(lead)
    return render(request, "crm/lead_detail.html", {"lead": lead, "score": score, "breakdown": breakdown,
        "nba": ai.next_best_action(lead), "activities": Activity.objects.filter(related_lead=lead).order_by("-created_at")})

@login_required
@require_POST
def lead_bulk(request):
    ids = request.POST.getlist("ids"); action = request.POST.get("action")
    qs = tenant_qs(request, Lead).filter(pk__in=ids)
    if action == "delete" and not can(request, "leads", "delete"):
        return HttpResponse("Deleting leads requires a Manager or Admin role.", status=403)
    if action == "delete": n, _ = qs.delete(); messages.success(request, f"Deleted {n} lead(s).")
    elif action in dict(LEAD_STATUS):
        n = qs.update(status=action); messages.success(request, f"Updated {n} lead(s) to {action}.")
    elif action == "assign_manager":
        mgr = Membership.objects.filter(tenant=user_tenant(request), role="Manager").first()
        if mgr: n = qs.update(assigned_to=mgr.user); messages.success(request, f"Assigned {n} lead(s) to {mgr.user}.")
        else: messages.warning(request, "No Manager in this workspace to assign to.")
    return redirect("leads")

@login_required
@require_POST
def lead_convert(request, pk):
    # NX-13: POST-only, idempotent, no invented deal value.
    lead = get_object_or_404(tenant_qs(request, Lead), pk=pk)
    if lead.status == "converted" and Deal.objects.filter(tenant=lead.tenant, lead=lead).exists():
        messages.info(request, "Lead was already converted — no duplicate account/deal created.")
        return redirect("lead_detail", pk=pk)
    with transaction.atomic():
        acc, _ = Account.objects.get_or_create(tenant=lead.tenant, name=lead.company or lead.name, defaults={"type":"company","city":lead.city})
        Contact.objects.get_or_create(tenant=lead.tenant, account=acc, name=lead.name, defaults={"email":lead.email,"phone":lead.phone})
        deal = Deal.objects.create(tenant=lead.tenant, title=f"{lead.company or lead.name} — Opportunity", account=acc, lead=lead, value=0, probability=25, owner=request.user)
        lead.status = "converted"; lead.score, _ = ai.score_lead(lead); lead.save()
        audit(request, "UPDATE", "Lead", lead.id, "converted to account+deal")
    messages.success(request, f"Lead converted: account '{acc.name}' and deal '{deal.title}' created (deal value 0 — set a real value on the deal).")
    return redirect("lead_detail", pk=pk)

# ---------- Excel / CSV import (weekly feature 2026-12-21) ----------
def _import_forbidden(request):
    return _is_customer_role(request)

def _run_import(request, kind):
    """Shared leads/customers import: .xlsx or .csv, truthful report.

    Redirects to the list page with the report in messages (added /
    skipped duplicates / bad rows with row numbers), audit-logged.
    """
    is_leads = kind == "leads"
    label = "Leads" if is_leads else "Customers"
    back = "leads" if is_leads else "customers"
    import_url = "leads_import" if is_leads else "customers_import"
    if _import_forbidden(request):
        return HttpResponse("Import is for workspace team members.", status=403)
    if request.method == "POST":
        uploaded = request.FILES.get("file")
        if not uploaded:
            messages.error(request, "Please choose an Excel (.xlsx) or CSV (.csv) file to import.")
            return redirect(import_url)
        tenant = user_tenant(request)
        if not tenant:
            messages.error(request, "No workspace is linked to your account, so nothing was imported.")
            return redirect(import_url)
        aliases = excel_import.LEAD_ALIASES if is_leads else excel_import.CUSTOMER_ALIASES
        try:
            rows = excel_import.read_upload(uploaded, aliases, label.lower())
        except excel_import.ImportFileError as exc:
            messages.error(request, str(exc))
            return redirect(import_url)
        strict_phone = (uploaded.name or "").lower().endswith(".xlsx")
        if is_leads:
            report = excel_import.import_leads(tenant, rows, strict_phone=strict_phone)
        else:
            report = excel_import.import_customers(tenant, rows, strict_phone=strict_phone)
        audit(request, "IMPORT", "Lead" if is_leads else "Account", "",
              f"{label} import ({uploaded.name}): {report['added']} added, "
              f"{report['skipped_duplicates']} duplicates skipped, "
              f"{report['bad_rows']} bad rows of {report['total']}")
        messages.success(request,
            f"{label} import complete: {report['added']} added, "
            f"{report['skipped_duplicates']} duplicates skipped, "
            f"{report['bad_rows']} bad rows (of {report['total']} rows).")
        for reason in report["bad_reasons"]:
            messages.warning(request, "Bad row — " + reason)
        if report["bad_rows"] > len(report["bad_reasons"]):
            messages.warning(request,
                f"…and {report['bad_rows'] - len(report['bad_reasons'])} more bad rows "
                f"(showing first {len(report['bad_reasons'])}).")
        for dup in report["duplicate_rows"]:
            messages.info(request, dup)
        return redirect(back)
    headers = (excel_import.LEAD_TEMPLATE_HEADERS if is_leads
               else excel_import.CUSTOMER_TEMPLATE_HEADERS)
    return render(request, "crm/import.html", {
        "title": f"Import {label} from Excel (.xlsx) or CSV",
        "kind": kind, "headers": headers,
        "template_url_name": "leads_import_template" if is_leads else "customers_import_template",
        "max_rows": excel_import.MAX_ROWS})

@login_required
def leads_import(request):
    return _run_import(request, "leads")

@login_required
def customers_import(request):
    return _run_import(request, "customers")

@login_required
def import_template(request, kind):
    """Downloadable sample .xlsx template (headers + one EXAMPLE row)."""
    if _import_forbidden(request):
        return HttpResponse("Import is for workspace team members.", status=403)
    data = excel_import.sample_template_bytes(kind)
    resp = HttpResponse(data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="nexora-{kind}-import-template.xlsx"'
    return resp

@login_required
def leads_export(request):
    rows = [(l.name,l.email,l.phone,l.company,l.source,l.status,l.score,l.city) for l in tenant_qs(request, Lead)]
    return _csv_response("leads.csv", ["Name","Email","Phone","Company","Source","Status","Score","City"], rows)

# ---------- customers ----------
def _is_customer_role(request):
    return user_role(request) == "Customer"

def _portal_accounts_qs(request):
    """Customer-role users see only accounts linked to them (owner or matching contact email)."""
    t = user_tenant(request)
    qs = Account.objects.filter(tenant=t) if t else Account.objects.none()
    if _is_customer_role(request):
        qs = qs.filter(Q(owner_user=request.user) | Q(contacts__email__iexact=request.user.email)).distinct()
    return qs

@login_required
def customers_list(request):
    if _is_customer_role(request):
        return redirect("customer_portal")
    qs = tenant_qs(request, Account).order_by("-created_at").prefetch_related("contacts")
    q = request.GET.get("q", "")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(industry__icontains=q) | Q(city__icontains=q))
    for p in ("segment", "type"):
        v = request.GET.get(p)
        if v: qs = qs.filter(**{p: v})
    sort = request.GET.get("sort")
    if sort in ("name", "-name", "-created_at", "created_at"): qs = qs.order_by(sort)
    page = _paginate(request, qs)
    for acc in page:  # first contact with a phone drives the row's WhatsApp button
        acc.wa_contact = next((c for c in acc.contacts.all() if c.phone), None)
    return render(request, "crm/customers.html",
                  {"objects": page, "q": q, "model_name": "Account", "form": AccountForm(tenant=user_tenant(request))})
@login_required
def customer_create(request):
    form = AccountForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False); a.tenant = user_tenant(request); a.save()
        audit(request,"CREATE","Account",a.id,a.name); messages.success(request, f"Customer {a.name} created."); return redirect("customers")
    return render(request, "crm/form.html", {"form": form, "title": "New Customer / Account"})
@login_required
def customer_detail(request, pk):
    if _is_customer_role(request):
        acc = get_object_or_404(_portal_accounts_qs(request), pk=pk)
    else:
        acc = get_object_or_404(tenant_qs(request, Account), pk=pk)
    acts = Activity.objects.filter(related_account=acc).order_by("-created_at")
    risk, risk_note = ai.churn_risk(acc, acts, tenant_qs(request, Deal).filter(account=acc))
    return render(request, "crm/customer_detail.html", {"acc": acc,
        "contacts": acc.contacts.all(), "deals": tenant_qs(request, Deal).filter(account=acc),
        "orders": tenant_qs(request, SalesOrder).filter(account=acc), "invoices": tenant_qs(request, Invoice).filter(account=acc),
        "tickets": tenant_qs(request, Ticket).filter(account=acc), "activities": acts,
        "tasks": tenant_qs(request, Task).filter(status__in=["todo","in_progress"])[:5],
        "churn": risk, "churn_note": risk_note})
@login_required
def contacts_list(request):
    return _generic_list(request, Contact, "crm/contacts.html", ContactForm, ("name","email","phone"), ())

# ---------- WhatsApp click-to-chat ----------
def _whatsapp_picker(request, obj, kind):
    """Template picker + send for a Lead or Contact.

    GET shows editable pre-filled templates. POST logs an Activity
    ("WhatsApp chat opened" — never "message sent", because wa.me only
    opens WhatsApp with pre-filled text) and redirects to the wa.me link;
    the form targets a new tab so the CRM stays open.
    """
    if _is_customer_role(request):
        return HttpResponse("WhatsApp click-to-chat is for workspace team members.", status=403)
    tenant = obj.tenant
    sender = request.user.get_full_name() or request.user.username
    templates = render_whatsapp_templates(obj.name, tenant.name, sender)
    number = normalize_phone(obj.phone)
    back_url = f"/leads/{obj.pk}/" if kind == "lead" else (f"/customers/{obj.account_id}/" if obj.account_id else "/contacts/")
    ctx = {"obj": obj, "kind": kind, "templates": templates, "number": number,
           "back_url": back_url, "error": None, "selected": "greeting",
           "message": templates[0]["message"]}
    if not obj.phone:
        ctx["error"] = f"No phone number saved for {obj.name}. Add a phone number first, then use WhatsApp."
        return render(request, "crm/whatsapp.html", ctx)
    if not number:
        ctx["error"] = (f"The saved phone number '{obj.phone}' cannot be used for WhatsApp. "
                        "Please correct it to a valid mobile number (for example 98765 43210 or +91 98765 43210).")
        return render(request, "crm/whatsapp.html", ctx)
    if request.method == "POST":
        key = request.POST.get("template", "greeting")
        if key not in TEMPLATE_LABELS: key = "greeting"
        message = (request.POST.get("message") or "").strip()
        ctx["selected"] = key; ctx["message"] = message
        if not message:
            ctx["error"] = "Message is empty. Please write a message before opening WhatsApp."
            return render(request, "crm/whatsapp.html", ctx)
        url = build_wa_url(obj.phone, message)
        if not url:  # number became invalid between checks — never open a broken link
            ctx["error"] = "This phone number cannot be used for WhatsApp. Please correct it and try again."
            return render(request, "crm/whatsapp.html", ctx)
        Activity.objects.create(
            tenant=tenant, kind="note",
            subject=f"WhatsApp chat opened — {obj.name} ({TEMPLATE_LABELS[key]})",
            body=(f"{sender} opened a WhatsApp chat with {obj.name} (+{number}) "
                  f"using the '{TEMPLATE_LABELS[key]}' template. "
                  f"Pre-filled message: {message}"),
            related_lead=obj if kind == "lead" else None,
            related_account=obj.account if kind == "contact" else None,
            user=request.user)
        audit(request, "WHATSAPP", kind.title(), obj.id, TEMPLATE_LABELS[key])
        return redirect(url)
    return render(request, "crm/whatsapp.html", ctx)

@login_required
def lead_whatsapp(request, pk):
    lead = get_object_or_404(tenant_qs(request, Lead), pk=pk)
    return _whatsapp_picker(request, lead, "lead")

@login_required
def contact_whatsapp(request, pk):
    contact = get_object_or_404(tenant_qs(request, Contact), pk=pk)
    return _whatsapp_picker(request, contact, "contact")

# ---------- sales ----------
@login_required
def deals_list(request):
    return _generic_list(request, Deal, "crm/deals.html", DealForm, ("title","territory"), ("stage",))
@login_required
def deal_create(request):
    form = DealForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        d = form.save(commit=False); d.tenant = user_tenant(request); d.owner = request.user
        d.probability = ai.conversion_probability(d); d.save()
        audit(request,"CREATE","Deal",d.id,d.title); messages.success(request, f"Deal {d.title} created."); return redirect("deals")
    return render(request, "crm/form.html", {"form": form, "title": "New Deal"})
@login_required
@require_POST
def deal_stage(request, pk):
    d = get_object_or_404(tenant_qs(request, Deal), pk=pk)
    stage = request.POST.get("stage")
    if stage in dict(PIPELINE_STAGES):
        d.stage = stage; d.probability = ai.conversion_probability(d); d.save()
        if stage == "closed_won": run_workflows(d.tenant, "deal_won", d)
        messages.success(request, f"Deal moved to {d.get_stage_display()}.")
    return redirect("deals")
@login_required
def pipeline_view(request):
    stages = [(s, tenant_qs(request, Deal).filter(stage=s)) for s, _ in PIPELINE_STAGES]
    return render(request, "crm/pipeline.html", {"stages": stages})
@login_required
def activities_list(request):
    return _generic_list(request, Activity, "crm/activities.html", None, ("subject","body"), ("kind",))
@login_required
def targets_list(request):
    qs = tenant_qs(request, SalesTarget).order_by("-month")
    if request.method == "POST":
        SalesTarget.objects.create(tenant=user_tenant(request), user=request.user, month=request.POST.get("month","2026-11"), target=request.POST.get("target") or 0)
        messages.success(request, "Target saved."); return redirect("targets")
    return render(request, "crm/targets.html", {"objects": _paginate(request, qs)})

# ---------- products / quotations ----------
@login_required
def products_list(request):
    return _generic_list(request, Product, "crm/products.html", ProductForm, ("name","sku"), ())
@login_required
def product_create(request):
    form = ProductForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        p = form.save(commit=False); p.tenant = user_tenant(request); p.save()
        messages.success(request, f"Product {p.name} created."); return redirect("products")
    return render(request, "crm/form.html", {"form": form, "title": "New Product"})
@login_required
def quotations_list(request):
    return _generic_list(request, Quotation, "crm/quotations.html", QuotationForm, ("number",), ("status",))
@login_required
def quotation_create(request):
    form = QuotationForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        q = form.save(commit=False); q.tenant = user_tenant(request); q.save()
        messages.success(request, f"Quotation {q.number} created — add items from its detail page."); return redirect("quotation_detail", pk=q.pk)
    return render(request, "crm/form.html", {"form": form, "title": "New Quotation"})
@login_required
def quotation_detail(request, pk):
    q = get_object_or_404(tenant_qs(request, Quotation), pk=pk)
    if request.method == "POST" and request.POST.get("add_item"):
        prod = get_object_or_404(tenant_qs(request, Product), pk=request.POST.get("product"))
        QuotationItem.objects.create(quotation=q, product=prod, qty=int(request.POST.get("qty") or 1), unit_price=prod.price)
        messages.success(request, "Item added."); return redirect("quotation_detail", pk=pk)
    if request.method == "POST" and request.POST.get("sign"):
        q.signed_by = request.POST.get("signed_by",""); q.signed_at = timezone.now()
        if q.signed_by: q.status = "accepted"
        q.save(); messages.success(request, f"E-signed by {q.signed_by} (typed signature + timestamp)."); return redirect("quotation_detail", pk=pk)
    if request.method == "POST" and request.POST.get("set_status"):
        q.status = request.POST.get("set_status"); q.save(); messages.success(request, f"Quotation {q.status}."); return redirect("quotation_detail", pk=pk)
    return render(request, "crm/quotation_detail.html", {"q": q, "products": tenant_qs(request, Product)})
@login_required
def quotation_pdf(request, pk):
    q = get_object_or_404(tenant_qs(request, Quotation), pk=pk)
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 18); c.drawString(50, 800, "NEXORA CRM — Quotation")
    branding = CompanyProfile.objects.filter(tenant=q.tenant).first()
    brand_line = q.tenant.name
    if branding:
        if branding.tagline: brand_line += f" — {branding.tagline}"
        if branding.gstin: brand_line += f"  |  GSTIN: {branding.gstin}"
    c.setFont("Helvetica", 9); c.drawString(50, 788, brand_line)
    c.setFont("Helvetica", 11); c.drawString(50, 775, f"Number: {q.number}   Status: {q.status}   Date: {q.created_at.date()}")
    c.drawString(50, 758, f"Customer: {q.account}"); y = 720
    for it in q.items.all():
        c.drawString(50, y, f"{it.product}  x{it.qty}  @ {it.unit_price}  = {it.line_total()}"); y -= 18
    c.drawString(50, y-10, f"Subtotal: {q.subtotal()}   Discount: {q.discount_pct}%   GST: {q.gst_pct}%")
    c.setFont("Helvetica-Bold", 12); c.drawString(50, y-32, f"TOTAL: {q.total()}")
    if q.signed_by: c.drawString(50, y-55, f"E-signed by {q.signed_by} on {q.signed_at}")
    c.showPage(); c.save(); buf.seek(0)
    r = HttpResponse(buf.read(), content_type="application/pdf"); r["Content-Disposition"] = f'attachment; filename="{q.number}.pdf"'
    return r

# ---------- orders / finance ----------
@login_required
def orders_list(request):
    return _generic_list(request, SalesOrder, "crm/orders.html", None, ("number",), ("status",))
@login_required
def invoices_list(request):
    return _generic_list(request, Invoice, "crm/invoices.html", InvoiceForm, ("number",), ("status",))
@login_required
def invoice_create(request):
    form = InvoiceForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        inv = form.save(commit=False); inv.tenant = user_tenant(request); inv.save()
        messages.success(request, f"Invoice {inv.number} created — total {inv.total()} (incl. GST {inv.gst_amount()})."); return redirect("invoices")
    return render(request, "crm/form.html", {"form": form, "title": "New Invoice"})
@login_required
def invoice_detail(request, pk):
    inv = get_object_or_404(tenant_qs(request, Invoice), pk=pk)
    if request.method == "POST" and (request.POST.get("pay") or request.POST.get("credit")) and inv.status == "cancelled":
        messages.error(request, "This invoice is cancelled — payments and credit notes are not accepted.")
    elif request.method == "POST" and request.POST.get("pay"):
        try: amt = Decimal(str(request.POST.get("amount") or "0"))
        except InvalidOperation: amt = Decimal("0")
        if amt <= 0: messages.error(request, "Payment amount must be greater than 0.")
        elif amt > inv.outstanding(): messages.error(request, f"Payment of {amt} exceeds outstanding {inv.outstanding()} — overpayment is not accepted.")
        else:
            with transaction.atomic():
                Payment.objects.create(tenant=inv.tenant, invoice=inv, amount=amt, method=request.POST.get("method","Bank Transfer"), reference=request.POST.get("reference",""))
                inv.recompute_status(); inv.save()
            messages.success(request, "Payment recorded."); return redirect("invoice_detail", pk=pk)
    elif request.method == "POST" and request.POST.get("credit"):
        try: amt = Decimal(str(request.POST.get("amount") or "0"))
        except InvalidOperation: amt = Decimal("0")
        if amt <= 0: messages.error(request, "Credit note amount must be greater than 0.")
        elif amt > inv.outstanding(): messages.error(request, f"Credit note of {amt} exceeds outstanding {inv.outstanding()}.")
        else:
            with transaction.atomic():
                CreditNote.objects.create(tenant=inv.tenant, invoice=inv, amount=amt, reason=request.POST.get("reason",""))
                inv.recompute_status(); inv.save()
            messages.success(request, "Credit note created."); return redirect("invoice_detail", pk=pk)
    share_url = request.build_absolute_uri(f"/share/invoice/{inv.share_token}/") if inv.share_token else None
    return render(request, "crm/invoice_detail.html", {"inv": inv, "share_url": share_url})

# ---------- invoice share link (weekly feature 2026-12-28) ----------
@login_required
@require_POST
def invoice_share_action(request, pk, action):
    """Create / regenerate / revoke the public share link for an invoice.

    The link is an unguessable token (secrets.token_urlsafe(32)); anyone with
    the link can view the invoice read-only without logging in. Revoking
    clears the token so the old URL returns 404; regenerating replaces it.
    """
    if _is_customer_role(request):
        return HttpResponse("Invoice share links are for workspace team members.", status=403)
    inv = get_object_or_404(tenant_qs(request, Invoice), pk=pk)
    if action == "create":
        if inv.share_token:
            messages.info(request, f"Share link for invoice {inv.number} is already active — copy it below.")
        else:
            inv.share_token = secrets.token_urlsafe(32); inv.save(update_fields=["share_token", "updated_at"])
            audit(request, "SHARE_CREATE", "Invoice", inv.id, f"Share link created for {inv.number}")
            messages.success(request, f"Share link created for invoice {inv.number}. Anyone with the link can view it — revoke it any time.")
    elif action == "regenerate":
        inv.share_token = secrets.token_urlsafe(32); inv.save(update_fields=["share_token", "updated_at"])
        audit(request, "SHARE_REGEN", "Invoice", inv.id, f"Share link regenerated for {inv.number}; old link invalidated")
        messages.success(request, f"New share link created for invoice {inv.number}. The old link no longer works.")
    elif action == "revoke":
        if inv.share_token:
            inv.share_token = None; inv.save(update_fields=["share_token", "updated_at"])
            audit(request, "SHARE_REVOKE", "Invoice", inv.id, f"Share link revoked for {inv.number}")
            messages.success(request, f"Share link revoked for invoice {inv.number}. The old link now shows 'not found'.")
        else:
            messages.info(request, f"Invoice {inv.number} has no active share link.")
    else:
        raise Http404
    return redirect("invoice_detail", pk=pk)

def invoice_share_public(request, token):
    """Public read-only invoice view — no login, token is the only key.

    Unknown or revoked tokens return a plain 404 so nothing about other
    invoices or workspaces is revealed. No edit actions, no internal notes.
    """
    if not token:
        raise Http404
    inv = get_object_or_404(Invoice.objects.select_related("tenant", "account", "order"), share_token=token)
    branding = getattr(inv.tenant, "branding", None)
    resp = render(request, "crm/invoice_share_public.html", {"inv": inv, "branding": branding})
    resp["X-Robots-Tag"] = "noindex, nofollow"
    resp["Cache-Control"] = "private, no-store"
    return resp
@login_required
def invoice_qr(request, pk):
    inv = get_object_or_404(tenant_qs(request, Invoice), pk=pk)
    import qrcode
    img = qrcode.make(f"NEXORA Invoice {inv.number} | Total {inv.total()} | {inv.account}")
    buf = io.BytesIO(); img.save(buf, format="PNG"); buf.seek(0)
    return HttpResponse(buf.read(), content_type="image/png")
@login_required
def finance_reports(request):
    invs = tenant_qs(request, Invoice)
    total_rev = sum((i.paid_total() - i.credit_total() for i in invs.filter(status="paid")), Decimal("0"))  # cash received, net of credits
    outstanding = sum((i.outstanding() for i in invs.prefetch_related("payments", "credit_notes")), Decimal("0"))
    expenses = tenant_qs(request, Expense).aggregate(s=Sum("amount"))["s"] or 0
    ageing = {"0-30d": 0, "31-60d": 0, "60+d": 0}
    for i in invs:
        if i.outstanding() > 0 and i.due_date:
            days = (timezone.now().date() - i.due_date).days
            k = "0-30d" if days <= 30 else ("31-60d" if days <= 60 else "60+d")
            ageing[k] += float(i.outstanding())
    return render(request, "crm/finance.html", {"total_rev": total_rev, "outstanding": outstanding, "expenses": expenses, "ageing": ageing, "invoices": invs.order_by("-created_at")[:20]})

# ---------- tasks ----------
@login_required
def tasks_list(request):
    return _generic_list(request, Task, "crm/tasks.html", TaskForm, ("title",), ("status",))
@login_required
def task_create(request):
    form = TaskForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        t = form.save(commit=False); t.tenant = user_tenant(request); t.assigned_to = request.user; t.save()
        messages.success(request, "Task created."); return redirect("tasks")
    return render(request, "crm/form.html", {"form": form, "title": "New Task"})
@login_required
@require_POST
def task_status(request, pk):
    t = get_object_or_404(tenant_qs(request, Task), pk=pk)
    s = request.POST.get("status")
    if s in dict(Task.STATUS): t.status = s; t.save(); messages.success(request, f"Task moved to {t.get_status_display()}.")
    return redirect("kanban")
@login_required
def kanban(request):
    cols = [(s, tenant_qs(request, Task).filter(status=s)) for s, _ in Task.STATUS]
    return render(request, "crm/kanban.html", {"cols": cols})
@login_required
def calendar_view(request):
    tasks = tenant_qs(request, Task).exclude(due_date__isnull=True).order_by("due_date")
    return render(request, "crm/calendar.html", {"tasks": tasks})
@login_required
def projects_list(request):
    if request.method == "POST":
        Project.objects.create(tenant=user_tenant(request), name=request.POST.get("name"), description=request.POST.get("description",""))
        messages.success(request, "Project created."); return redirect("projects")
    return render(request, "crm/projects.html", {"objects": _paginate(request, tenant_qs(request, Project))})

# ---------- comms / marketing ----------
@login_required
def campaigns_list(request):
    return _generic_list(request, Campaign, "crm/campaigns.html", CampaignForm, ("name",), ("status",))
@login_required
def campaign_create(request):
    form = CampaignForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False); c.tenant = user_tenant(request); c.save()
        messages.success(request, "Campaign created as draft."); return redirect("campaigns")
    return render(request, "crm/form.html", {"form": form, "title": "New Campaign"})
@login_required
@require_POST
def campaign_send(request, pk):
    c = get_object_or_404(tenant_qs(request, Campaign), pk=pk)
    if c.status == "sent":
        messages.info(request, "Campaign was already sent — create a new campaign to send again."); return redirect("campaigns")
    if c.audience not in ("all_leads", "all_customers"):
        messages.error(request, "Campaign audience is invalid — set it to all_leads or all_customers."); return redirect("campaigns")
    if c.template is None:
        messages.error(request, "Choose an email template before sending."); return redirect("campaigns")
    targets = tenant_qs(request, Lead) if c.audience == "all_leads" else tenant_qs(request, Contact)
    # NX-11: console backend only prints to server console — never claim delivery.
    is_console = "console" in (settings.EMAIL_BACKEND or "")
    sent = 0; attempted = 0; seen = set(); skipped = 0
    for tgt in targets:
        email = (getattr(tgt, "email", "") or "").strip().lower()
        if not email or email in seen: skipped += 1; continue
        seen.add(email)
        attempted += 1
        ok = send_mail(c.template.subject if c.template else c.name, c.template.body if c.template else c.name,
                  settings.DEFAULT_FROM_EMAIL, [email], fail_silently=True)
        status = "logged (console backend — not delivered by email)" if is_console else ("sent" if ok else "failed")
        CommunicationLog.objects.create(tenant=c.tenant, channel="email", to=email, subject=c.template.subject if c.template else c.name, status=status)
        if not is_console and ok: sent += 1
    c.status = "sent"; c.sent_count = sent; c.save()
    if is_console:
        messages.warning(request, f"Campaign attempted to {attempted} recipient(s) on the console email backend — messages were printed to the server console, NOT delivered. Configure SMTP to send real email.")
    else:
        messages.success(request, f"Campaign sent to {sent} of {attempted} recipient(s).")
    return redirect("campaigns")
@login_required
def templates_list(request):
    if request.method == "POST":
        EmailTemplate.objects.create(tenant=user_tenant(request), name=request.POST.get("name"), subject=request.POST.get("subject"), body=request.POST.get("body",""))
        messages.success(request, "Template saved."); return redirect("templates")
    return render(request, "crm/templates.html", {"objects": tenant_qs(request, EmailTemplate)})
@login_required
def integrations_view(request):
    return render(request, "crm/integrations.html", {})

# ---------- support ----------
@login_required
def tickets_list(request):
    return _generic_list(request, Ticket, "crm/tickets.html", TicketForm, ("title",), ("status","priority"))
@login_required
def ticket_create(request):
    form = TicketForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        tk = form.save(commit=False); tk.tenant = user_tenant(request)
        tk.sla_due = timezone.now() + timedelta(hours=24 if tk.priority in ("high","urgent") else 72); tk.save()
        notify_role(tk.tenant, "Support", f"New ticket: {tk.title} ({tk.priority})")
        run_workflows(tk.tenant, "ticket_created", tk)
        messages.success(request, f"Ticket created — SLA due {tk.sla_due}."); return redirect("tickets")
    return render(request, "crm/form.html", {"form": form, "title": "New Ticket"})
@login_required
@require_POST
def ticket_status(request, pk):
    tk = get_object_or_404(tenant_qs(request, Ticket), pk=pk)
    s = request.POST.get("status")
    if s in dict(Ticket.STATUS): tk.status = s; tk.save(); messages.success(request, f"Ticket {tk.status}.")
    return redirect("tickets")
@login_required
def knowledge_list(request):
    if request.method == "POST":
        KnowledgeArticle.objects.create(tenant=user_tenant(request), title=request.POST.get("title"), body=request.POST.get("body",""), category=request.POST.get("category",""))
        messages.success(request, "Article published."); return redirect("knowledge")
    return render(request, "crm/knowledge.html", {"objects": _paginate(request, tenant_qs(request, KnowledgeArticle))})
@login_required
def feedback_view(request):
    if request.method == "POST":
        Feedback.objects.create(tenant=user_tenant(request), csat=int(request.POST.get("csat") or 5), comment=request.POST.get("comment",""))
        messages.success(request, "Thank you — feedback recorded."); return redirect("feedback")
    fb = tenant_qs(request, Feedback)
    avg = round(sum(f.csat for f in fb)/max(1, fb.count()), 2) if fb.exists() else 0
    return render(request, "crm/feedback.html", {"objects": fb, "avg": avg})

# ---------- HR ----------
@login_required
def hr_view(request):
    emps = tenant_qs(request, Employee); leaves = tenant_qs(request, LeaveRequest)
    if request.method == "POST" and request.POST.get("checkin"):
        emp = emps.first()
        if emp:
            Attendance.objects.create(tenant=user_tenant(request), employee=emp, check_in=timezone.now().time())
            messages.success(request, f"Checked in at {timezone.now().strftime('%H:%M')}.")
        else: messages.warning(request, "No employee record yet — create one below.")
        return redirect("hr")
    if request.method == "POST" and request.POST.get("new_employee"):
        Employee.objects.create(tenant=user_tenant(request), user=request.user, name=request.POST.get("name"), designation=request.POST.get("designation",""))
        messages.success(request, "Employee added."); return redirect("hr")
    return render(request, "crm/hr.html", {"employees": emps, "leaves": leaves, "leave_form": LeaveForm(tenant=user_tenant(request)), "attendance": tenant_qs(request, Attendance).order_by("-date")[:10]})
@login_required
@require_POST
def leave_decide(request, pk):
    lv = get_object_or_404(tenant_qs(request, LeaveRequest), pk=pk)
    lv.status = request.POST.get("decision"); lv.save(); messages.success(request, f"Leave {lv.status}.")
    return redirect("hr")
@login_required
def leave_create(request):
    form = LeaveForm(request.POST or None, tenant=user_tenant(request))
    if request.method == "POST" and form.is_valid():
        lv = form.save(commit=False); lv.tenant = user_tenant(request); lv.save()
        messages.success(request, "Leave request submitted."); return redirect("hr")
    return render(request, "crm/form.html", {"form": form, "title": "Leave Request"})

# ---------- automation / audit / docs ----------
@login_required
def workflows_list(request):
    if request.method == "POST":
        form = WorkflowForm(request.POST, tenant=user_tenant(request))
        if form.is_valid():
            w = form.save(commit=False); w.tenant = user_tenant(request); w.save(); messages.success(request, "Workflow rule created and active."); return redirect("workflows")
    return render(request, "crm/workflows.html", {"objects": _paginate(request, tenant_qs(request, WorkflowRule)), "form": WorkflowForm(tenant=user_tenant(request))})
@login_required
@require_POST
def webhook_ping(request, pk):
    """Manual ping only (admin-only via permission matrix). No event
    delivery exists yet, so nothing here claims a webhook was delivered."""
    wh = get_object_or_404(tenant_qs(request, Webhook), pk=pk)
    try:
        wh.last_status = ping_webhook(wh)
        messages.info(request, f"Webhook ping attempted — HTTP {wh.last_status} (0 = unreachable). Ping only: event delivery is not implemented yet.")
    except WebhookURLError as exc:
        wh.last_status = 0
        messages.error(request, f"Webhook ping blocked: {exc}")
    except Exception:
        wh.last_status = 0
        messages.info(request, "Webhook ping attempted — HTTP 0 (unreachable).")
    wh.last_ping = timezone.now(); wh.save()
    return redirect("workflows")
@login_required
def webhooks_create(request):
    if request.method == "POST":
        url = request.POST.get("url", "")
        try:
            validate_webhook_url(url)
        except WebhookURLError as exc:
            messages.error(request, str(exc))
            return redirect("workflows")
        Webhook.objects.create(tenant=user_tenant(request), url=url, event=request.POST.get("event","lead_created"))
        messages.success(request, "Webhook added (ping-only; event delivery is not implemented yet).")
        return redirect("workflows")
    return redirect("workflows")
@login_required
def audit_view(request):
    t = user_tenant(request)
    if t:
        logs = AuditLog.objects.filter(tenant=t).order_by("-created_at")
    elif request.user.is_superuser:
        logs = AuditLog.objects.all().order_by("-created_at")
    else:
        logs = AuditLog.objects.none()  # NX-03: no tenant, no logs
    return render(request, "crm/audit.html", {"objects": _paginate(request, logs)})
@login_required
def documents_list(request):
    if request.method == "POST":
        form = DocumentForm(request.POST, request.FILES, tenant=user_tenant(request))
        if form.is_valid():
            d = form.save(commit=False); d.tenant = user_tenant(request); d.save()
            messages.success(request, f"Document '{d.title}' uploaded to media/attachments/."); return redirect("documents")
    return render(request, "crm/documents.html", {"objects": _paginate(request, tenant_qs(request, Document)), "form": DocumentForm(tenant=user_tenant(request))})

# ---------- documents download (NX-12) ----------
@login_required
def document_download(request, pk):
    d = get_object_or_404(tenant_qs(request, Document), pk=pk)
    from django.http import FileResponse
    resp = FileResponse(d.file.open("rb"), as_attachment=True, filename=d.file.name.split("/")[-1])
    resp["X-Content-Type-Options"] = "nosniff"
    return resp

# ---------- AI ----------
@login_required
def ai_hub(request):
    leads = tenant_qs(request, Lead)
    scored = [(l, *ai.score_lead(l)) for l in leads]
    deals = tenant_qs(request, Deal)
    forecast, fnote = ai.forecast_next_month(deals)
    draft = ""
    if request.method == "POST" and request.POST.get("draft_for"):
        draft = ai.draft_email(request.POST.get("draft_for"), request.POST.get("purpose","follow-up"))
    if request.method == "POST" and request.POST.get("nlq"):
        parsed = ai.parse_natural_query(request.POST.get("nlq"))
        return render(request, "crm/ai.html", {"scored": scored, "forecast": forecast, "forecast_note": fnote,
            "draft": draft, "parsed": parsed, "nlq": request.POST.get("nlq")})
    return render(request, "crm/ai.html", {"scored": scored, "forecast": forecast, "forecast_note": fnote, "draft": draft})
@login_required
def ai_sentiment(request):
    result = None
    if request.method == "POST":
        result = ai.sentiment(request.POST.get("text",""))
    return render(request, "crm/ai_sentiment.html", {"result": result})

# ---------- reports / SaaS ----------
@login_required
def reports_view(request):
    deals = tenant_qs(request, Deal); leads = tenant_qs(request, Lead)
    monthly = {}
    for d in deals.filter(stage="closed_won"):
        k = d.created_at.strftime("%Y-%m"); monthly[k] = monthly.get(k, 0) + float(d.value)
    if request.method == "POST" and request.POST.get("schedule"):
        ScheduledReport.objects.create(tenant=user_tenant(request), name=request.POST.get("name"), report_type=request.POST.get("report_type","revenue"), frequency=request.POST.get("frequency","weekly"), email_to=request.POST.get("email_to",""))
        messages.warning(request, "Report request saved. Scheduled email delivery is not implemented yet — nothing will be emailed. Use Reports export for the report now."); return redirect("reports")
    return render(request, "crm/reports.html", {"monthly_labels": list(monthly.keys()), "monthly_values": list(monthly.values()),
        "funnel": {s: deals.filter(stage=s).count() for s,_ in PIPELINE_STAGES},
        "conversion": round(100*leads.filter(status="converted").count()/max(1,leads.count()),1),
        "scheduled": tenant_qs(request, ScheduledReport)})
@login_required
def reports_export(request, kind):
    if kind == "revenue":
        rows = [(d.title, d.stage, str(d.value), d.created_at.date()) for d in tenant_qs(request, Deal)]
        return _csv_response("revenue.csv", ["Deal","Stage","Value","Date"], rows)
    if kind == "excel":
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active; ws.title = "Deals"
        ws.append(["Deal","Stage","Value","Date"])
        for d in tenant_qs(request, Deal): ws.append([_csv_cell(d.title), _csv_cell(d.stage), float(d.value), str(d.created_at.date())])
        buf = io.BytesIO(); wb.save(buf); buf.seek(0)
        r = HttpResponse(buf.read(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = 'attachment; filename="deals.xlsx"'; return r
    raise Http404

@login_required
def saas_admin(request):
    if not (request.user.is_superuser or user_role(request) in ("SuperAdmin","CompanyAdmin")):
        messages.error(request, "Admin role required."); return redirect("dashboard")
    t = user_tenant(request)
    plans = SubscriptionPlan.objects.all()
    if request.method == "POST" and request.POST.get("new_key"):
        raw, h = APIKey.make_key()
        APIKey.objects.create(tenant=t, name=request.POST.get("name","API key"), key_hash=h, prefix=raw[:10])
        messages.success(request, f"API key created — copy it now, it is shown only once: {raw}")
        return redirect("saas")
    if request.method == "POST" and request.POST.get("toggle_flag"):
        f, _ = FeatureFlag.objects.get_or_create(tenant=t, key=request.POST.get("toggle_flag"))
        f.enabled = not f.enabled; f.save(); messages.success(request, f"Feature {f.key} {'enabled' if f.enabled else 'disabled'}.")
        return redirect("saas")
    return render(request, "crm/saas.html", {"plans": plans, "keys": APIKey.objects.filter(tenant=t),
        "flags": FeatureFlag.objects.filter(tenant=t), "members": Membership.objects.filter(tenant=t).select_related("user"),
        "subscription": Subscription.objects.filter(tenant=t).first()})
@login_required
@require_POST
def api_key_revoke(request, pk):
    k = get_object_or_404(APIKey, pk=pk, tenant=user_tenant(request))
    k.revoked = True; k.save(); messages.success(request, "API key revoked."); return redirect("saas")

def api_docs(request):
    return render(request, "crm/api_docs.html", {})

# ================= v2 =================
# ---------- health ----------
def health_view(request):
    """Public health endpoint for Render / uptime checks: JSON ok + live DB check."""
    from django.db import connection
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        db = "ok"
    except Exception:
        db = "error"
    return JsonResponse({"status": "ok" if db == "ok" else "error", "service": "NEXORA CRM", "db": db})

# ---------- Nexora AI agent ----------
@login_required
def ai_agent_view(request):
    from .agent import run_agent, llm_available
    t = user_tenant(request)
    if not t:
        messages.warning(request, "No workspace — register a company first.")
        return redirect("dashboard")
    conv = AgentConversation.objects.filter(tenant=t, user=request.user).order_by("-created_at").first()
    if not conv:
        conv = AgentConversation.objects.create(tenant=t, user=request.user, title="Nexora AI chat")
    if request.method == "POST":
        msg = request.POST.get("message", "").strip()
        if msg:
            AgentMessage.objects.create(conversation=conv, role="user", text=msg)
            reply, created = run_agent(t, request.user, msg, conv)
            AgentMessage.objects.create(conversation=conv, role="agent", text=reply)
            if created:
                messages.success(request, "Nexora AI created: " + ", ".join(c["label"] for c in created))
            return redirect("ai_agent")
    return render(request, "crm/ai_agent.html", {
        "conversation": conv, "messages_list": conv.messages.all(),
        "llm_configured": llm_available(),
        "conversations": AgentConversation.objects.filter(tenant=t, user=request.user).order_by("-created_at")[:10]})

# ---------- notifications centre ----------
@login_required
def notifications_list(request):
    notes = Notification.objects.filter(user=request.user).order_by("-created_at")
    return render(request, "crm/notifications.html", {"objects": _paginate(request, notes)})

@login_required
@require_POST
def notification_read(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    n.read = True; n.save()
    return redirect("notifications")

@login_required
@require_POST
def notifications_read_all(request):
    Notification.objects.filter(user=request.user, read=False).update(read=True)
    messages.success(request, "All notifications marked as read.")
    return redirect("notifications")

# ---------- company settings / branding ----------
@login_required
def company_settings(request):
    t = user_tenant(request)
    if not t:
        messages.warning(request, "No workspace — register a company first.")
        return redirect("dashboard")
    profile, _ = CompanyProfile.objects.get_or_create(tenant=t)
    if request.method == "POST":
        form = CompanyProfileForm(request.POST, request.FILES, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "Company settings saved — branding now appears on your landing, invoices and quotations.")
            return redirect("settings")
    else:
        form = CompanyProfileForm(instance=profile)
    capture_url = request.build_absolute_uri(f"/capture/{t.slug}/")
    embed = f'<iframe src="{capture_url}" width="100%" height="520" frameborder="0"></iframe>'
    return render(request, "crm/settings.html", {"form": form, "profile": profile, "capture_url": capture_url, "embed": embed})

# ---------- public lead capture ----------
@xframe_options_exempt
def capture_lead(request, slug):
    tenant = get_object_or_404(Tenant, slug=slug)
    if request.method == "POST" and rate_limit_hit(request, "capture", slug):
        return HttpResponse("Too many submissions. Please try again later.", status=429)
    if request.method == "POST":
        form = CaptureForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            if d["email"] and Lead.objects.filter(tenant=tenant, email__iexact=d["email"]).exists():
                return render(request, "crm/capture.html", {"form": form, "tenant": tenant, "duplicate": True})
            Lead.objects.create(tenant=tenant, name=d["name"], email=d["email"], phone=d["phone"],
                                company=d["company"], source="Website", notes=f"Public capture form: {d['message']}")
            notify_role(tenant, "CompanyAdmin", f"New lead from public capture form: {d['name']}")
            return render(request, "crm/capture.html", {"form": CaptureForm(), "tenant": tenant, "success": True})
    else:
        form = CaptureForm()
    return render(request, "crm/capture.html", {"form": form, "tenant": tenant})

# ---------- customer portal ----------
@login_required
def customer_portal(request):
    accounts = _portal_accounts_qs(request)
    invoices = tenant_qs(request, Invoice).filter(account__in=accounts)
    tickets = tenant_qs(request, Ticket).filter(account__in=accounts)
    if request.method == "POST" and request.POST.get("raise_ticket"):
        acc = accounts.first()
        if acc:
            tk = Ticket.objects.create(tenant=user_tenant(request), account=acc, title=request.POST.get("title", "Support request"),
                                       description=request.POST.get("description", ""), priority="medium",
                                       sla_due=timezone.now() + timedelta(hours=72))
            notify_role(user_tenant(request), "Support", f"Portal ticket from {acc.name}: {tk.title}")
            messages.success(request, f"Ticket raised — SLA due {tk.sla_due}.")
            return redirect("customer_portal")
        messages.error(request, "No customer account is linked to your user yet — ask your admin to link it.")
    return render(request, "crm/portal.html", {"accounts": accounts, "invoices": invoices, "tickets": tickets})

# customers Excel/CSV import lives with leads import above (weekly feature 2026-12-21)

# ---------- lead duplicate merge ----------
@login_required
@require_POST
def lead_merge(request, pk):
    survivor = get_object_or_404(tenant_qs(request, Lead), pk=pk)
    dup_id = request.POST.get("duplicate_id")
    dup = get_object_or_404(tenant_qs(request, Lead), pk=dup_id) if dup_id else None
    if not dup or dup.pk == survivor.pk:
        messages.error(request, "Pick a different duplicate lead to merge.")
        return redirect("lead_detail", pk=pk)
    Activity.objects.filter(related_lead=dup).update(related_lead=survivor)
    Deal.objects.filter(lead=dup).update(lead=survivor)
    Document.objects.filter(related_lead=dup).update(related_lead=survivor)
    if not survivor.email and dup.email: survivor.email = dup.email
    if not survivor.phone and dup.phone: survivor.phone = dup.phone
    if not survivor.company and dup.company: survivor.company = dup.company
    survivor.save()
    dup_name = dup.name
    dup.delete()
    audit(request, "UPDATE", "Lead", survivor.id, f"merged duplicate '{dup_name}' into '{survivor.name}'")
    messages.success(request, f"Merged '{dup_name}' into '{survivor.name}' — activities, deals and documents moved over.")
    return redirect("lead_detail", pk=pk)

