"""Central backend permission matrix (NX-02).

Every web view (via PermissionMiddleware, keyed by URL name) and every API
viewset (via TenantScopedViewSet) is authorised here. Frontend hiding is
never the mechanism. Default is deny: a module/action/role combination not
listed below is refused, and the Customer role is confined to the portal
(plus own profile/notifications and its portal-scoped account page).
"""
from functools import wraps

from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse

ADMINS = {"SuperAdmin", "CompanyAdmin"}
MANAGER = ADMINS | {"Manager"}
SALES = MANAGER | {"Sales"}
SUPPORT = MANAGER | {"Support"}
STAFF = MANAGER | {"Sales", "Support", "Employee"}

# module -> action -> roles allowed. Actions: view, write, delete.
PERMISSIONS = {
    "dashboard": {"view": STAFF},
    "search": {"view": STAFF},
    "leads": {"view": SALES, "write": SALES, "delete": MANAGER},
    "customers": {"view": SALES | {"Support"}, "write": SALES, "delete": MANAGER},
    "contacts": {"view": SALES | {"Support"}, "write": SALES, "delete": MANAGER},
    "deals": {"view": SALES, "write": SALES, "delete": MANAGER},
    "pipeline": {"view": SALES},
    "activities": {"view": STAFF, "write": STAFF},
    "targets": {"view": SALES, "write": MANAGER},
    "products": {"view": STAFF, "write": MANAGER, "delete": MANAGER},
    "quotations": {"view": SALES, "write": SALES, "delete": MANAGER},
    "orders": {"view": SALES, "write": MANAGER, "delete": MANAGER},
    "invoices": {"view": SALES, "write": MANAGER, "delete": MANAGER},
    "finance": {"view": MANAGER, "write": MANAGER},
    "tasks": {"view": STAFF, "write": STAFF, "delete": MANAGER},
    "projects": {"view": STAFF, "write": MANAGER},
    "campaigns": {"view": SALES, "write": MANAGER, "delete": MANAGER},
    "templates": {"view": SALES, "write": MANAGER},
    "integrations": {"view": MANAGER},
    "tickets": {"view": SUPPORT | {"Sales", "Employee"}, "write": SUPPORT | {"Sales", "Employee"}, "delete": MANAGER},
    "knowledge": {"view": STAFF, "write": SUPPORT},
    "feedback": {"view": SUPPORT | {"Sales"}, "write": SUPPORT | {"Sales"}},
    "hr": {"view": MANAGER, "write": MANAGER},
    "leave": {"view": STAFF, "write": STAFF},
    "workflows": {"view": MANAGER, "write": MANAGER},
    "webhooks": {"view": ADMINS, "write": ADMINS},
    "audit": {"view": MANAGER},
    "documents": {"view": STAFF, "write": STAFF, "delete": MANAGER},
    "ai": {"view": SALES, "write": SALES},
    "reports": {"view": SALES, "write": MANAGER},
    "saas": {"view": ADMINS, "write": ADMINS},
    "settings": {"view": ADMINS, "write": ADMINS},
    "portal": {"view": STAFF | {"Customer"}, "write": STAFF | {"Customer"}},
    "profile": {"view": STAFF | {"Customer"}, "write": STAFF | {"Customer"}},
    "notifications": {"view": STAFF | {"Customer"}, "write": STAFF | {"Customer"}},
    "api_docs": {"view": STAFF},
}

# URL name -> module. Anything authenticated and not listed here or in
# PUBLIC_URLS is denied (default-deny for new views until mapped).
URL_MODULES = {
    "dashboard": "dashboard", "search": "search",
    "leads": "leads", "lead_create": "leads", "lead_detail": "leads",
    "lead_convert": "leads", "lead_bulk": "leads", "leads_import": "leads",
    "leads_import_template": "leads", "leads_export": "leads",
    "lead_merge": "leads", "lead_whatsapp": "leads",
    "customers": "customers", "customer_create": "customers",
    "customer_detail": "customers", "customers_import": "customers",
    "customers_import_template": "customers", "contact_whatsapp": "contacts",
    "contacts": "contacts",
    "deals": "deals", "deal_create": "deals", "deal_stage": "deals",
    "pipeline": "pipeline", "activities": "activities", "targets": "targets",
    "products": "products", "product_create": "products",
    "quotations": "quotations", "quotation_create": "quotations",
    "quotation_detail": "quotations", "quotation_pdf": "quotations",
    "orders": "orders",
    "invoices": "invoices", "invoice_create": "invoices",
    "invoice_detail": "invoices", "invoice_qr": "invoices",
    "invoice_share_create": "invoices", "invoice_share_regenerate": "invoices",
    "invoice_share_revoke": "invoices",
    "finance": "finance",
    "tasks": "tasks", "task_create": "tasks", "task_status": "tasks",
    "kanban": "tasks", "calendar": "tasks", "projects": "projects",
    "campaigns": "campaigns", "campaign_create": "campaigns",
    "campaign_send": "campaigns", "templates": "templates",
    "integrations": "integrations",
    "tickets": "tickets", "ticket_create": "tickets", "ticket_status": "tickets",
    "knowledge": "knowledge", "feedback": "feedback",
    "hr": "hr", "leave_create": "leave", "leave_decide": "hr",
    "workflows": "workflows",
    "webhook_create": "webhooks", "webhook_ping": "webhooks",
    "audit": "audit", "documents": "documents", "document_download": "documents",
    "ai": "ai", "ai_sentiment": "ai", "ai_agent": "ai",
    "reports": "reports", "reports_export": "reports",
    "saas": "saas", "api_key_revoke": "saas", "settings": "settings",
    "customer_portal": "portal", "profile": "profile",
    "notifications": "notifications", "notification_read": "notifications",
    "notifications_read_all": "notifications",
    "api_docs": "api_docs", "otp": "profile",
}

PUBLIC_URLS = {
    "landing", "register", "login", "logout", "password_reset",
    "password_reset_done", "password_reset_confirm", "password_reset_complete",
    "health", "capture_lead", "invoice_share_public", "set_theme", "set_lang",
    "verify_email", "verify_email_sent", "verify_email_resend",
}

# POSTs that are reads/searches or own-account actions, not module writes.
WRITE_EXEMPT_URLS = {"search", "ai_sentiment"}

# Create/action pages require write permission even on GET (the form
# itself is part of the write workflow).
FORCE_WRITE_URLS = {
    "lead_create", "customer_create", "deal_create", "product_create",
    "quotation_create", "invoice_create", "task_create", "campaign_create",
    "campaign_send", "ticket_create", "leave_create", "leave_decide",
    "webhook_create", "webhook_ping", "api_key_revoke",
    "invoice_share_create", "invoice_share_regenerate", "invoice_share_revoke",
    "leads_import", "customers_import", "lead_convert", "lead_bulk",
    "lead_merge", "deal_stage", "task_status", "ticket_status",
}


def request_role(request):
    membership = getattr(request, "membership", None)
    if membership:
        return membership.role
    # DRF authentication (token/session) resolves after middleware, so an
    # API request may arrive here without request.membership set.
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and not user.is_superuser:
        from .models import Membership
        membership = (Membership.objects.filter(user=user)
                      .select_related("tenant").first())
        if membership:
            request.membership = membership
            if getattr(request, "tenant", None) is None:
                request.tenant = membership.tenant
            return membership.role
    if getattr(request, "user", None) is not None and request.user.is_superuser:
        return "SuperAdmin"
    return None  # no membership: no module access at all


def can(request, module, action="view"):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    role = request_role(request)
    if role is None:
        # Own-account pages stay available so a workspace-less user can
        # still see their profile/notifications; nothing tenant-scoped.
        return module in ("profile", "notifications")
    return role in PERMISSIONS.get(module, {}).get(action, set())


def require_permission(module, action="view"):
    """View decorator form of the matrix (middleware covers URL routes)."""
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not can(request, module, action):
                return HttpResponse("You do not have permission for this area.", status=403)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


class PermissionMiddleware:
    """Default-deny authorisation for every named web route (NX-02)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        # resolver_match is only populated by the time process_view runs.
        match = getattr(request, "resolver_match", None)
        url_name = match.url_name if match else None
        if url_name and url_name not in PUBLIC_URLS and request.user.is_authenticated:
            module = URL_MODULES.get(url_name)
            if module is None:
                return HttpResponse("You do not have permission for this area.", status=403)
            # Customer role lives in the portal, not the staff dashboard.
            if url_name == "dashboard" and request_role(request) == "Customer":
                return HttpResponseRedirect(reverse("customer_portal"))
            action = "view"
            if url_name in FORCE_WRITE_URLS:
                action = "write"
            elif request.method not in ("GET", "HEAD", "OPTIONS") and url_name not in WRITE_EXEMPT_URLS:
                action = "write"
            # Customer may view its own portal-scoped account page only;
            # the view itself scopes the queryset to linked accounts.
            if not (url_name == "customer_detail" and request_role(request) == "Customer"
                    and action == "view"):
                if not can(request, module, action):
                    return HttpResponse("You do not have permission for this area.", status=403)
        return None
