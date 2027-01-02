"""NEXORA CRM models — multi-tenant, all modules in one well-organised app."""
from __future__ import annotations
from decimal import Decimal, ROUND_HALF_UP
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.validators import FileExtensionValidator
import uuid, hashlib

def _qnum(): return f"Q-{uuid.uuid4().hex[:8].upper()}"
def _sonum(): return f"SO-{uuid.uuid4().hex[:8].upper()}"
def _ponum(): return f"PO-{uuid.uuid4().hex[:8].upper()}"
def _invnum(): return f"INV-{uuid.uuid4().hex[:8].upper()}"

ROLES = [("SuperAdmin","SuperAdmin"),("CompanyAdmin","CompanyAdmin"),("Manager","Manager"),
         ("Sales","Sales"),("Support","Support"),("Employee","Employee"),("Customer","Customer")]

class Tenant(models.Model):
    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    plan = models.CharField(max_length=50, default="Free")
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name

class Branch(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="branches")
    name = models.CharField(max_length=200); city = models.CharField(max_length=100, blank=True)
    def __str__(self): return f"{self.name} ({self.tenant})"

class Department(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="departments")
    name = models.CharField(max_length=200)
    def __str__(self): return self.name

class Team(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="teams")
    name = models.CharField(max_length=200); department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL)
    def __str__(self): return self.name

class Membership(models.Model):
    """User <-> Tenant with a role. Tenant isolation is enforced via this table."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, choices=ROLES, default="Employee")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL)
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=models.SET_NULL)
    mfa_enabled = models.BooleanField(default=False)
    class Meta: unique_together = ("user","tenant")
    def __str__(self): return f"{self.user} @ {self.tenant} ({self.role})"

class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField(max_length=20, blank=True)
    designation = models.CharField(max_length=100, blank=True)
    otp_secret = models.CharField(max_length=32, blank=True)
    # P6-S-06: new registrations start unverified; migration 0005
    # grandfathers existing users as verified so nobody is locked out.
    email_verified = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    def __str__(self): return str(self.user)

class TenantScoped(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta: abstract = True

# ---- Leads / Customers ----
LEAD_SOURCES = [("Website","Website"),("Referral","Referral"),("Cold Call","Cold Call"),("Email","Email"),
                ("Social Media","Social Media"),("Event","Event"),("Partner","Partner"),("Other","Other")]
LEAD_STATUS = [("new","New"),("contacted","Contacted"),("qualified","Qualified"),("converted","Converted"),("lost","Lost")]
class Lead(TenantScoped):
    name = models.CharField(max_length=200); email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True); company = models.CharField(max_length=200, blank=True)
    source = models.CharField(max_length=20, choices=LEAD_SOURCES, default="Website")
    status = models.CharField(max_length=20, choices=LEAD_STATUS, default="new")
    score = models.IntegerField(default=0)
    city = models.CharField(max_length=100, blank=True)
    assigned_to = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_leads")
    follow_up = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    custom_fields = models.JSONField(default=dict, blank=True)
    def __str__(self): return self.name
    class Meta:
        indexes = [models.Index(fields=["tenant", "status"]), models.Index(fields=["tenant", "email"])]

class Account(TenantScoped):
    TYPE = [("company","Company"),("individual","Individual")]
    name = models.CharField(max_length=200); type = models.CharField(max_length=20, choices=TYPE, default="company")
    industry = models.CharField(max_length=100, blank=True); city = models.CharField(max_length=100, blank=True)
    tags = models.CharField(max_length=300, blank=True, help_text="Comma-separated tags")
    segment = models.CharField(max_length=100, blank=True)
    # Customer-portal owner: a Customer-role user linked to this account sees only this account.
    owner_user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="portal_accounts")
    def __str__(self): return self.name

class Contact(TenantScoped):
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.SET_NULL, related_name="contacts")
    name = models.CharField(max_length=200); email = models.EmailField(blank=True); phone = models.CharField(max_length=20, blank=True)
    role = models.CharField(max_length=100, blank=True)
    def __str__(self): return self.name

# ---- Sales ----
PIPELINE_STAGES = [("prospecting","Prospecting"),("qualification","Qualification"),("proposal","Proposal"),
                   ("negotiation","Negotiation"),("closed_won","Closed Won"),("closed_lost","Closed Lost")]
class Deal(TenantScoped):
    title = models.CharField(max_length=200); account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.SET_NULL)
    lead = models.ForeignKey(Lead, null=True, blank=True, on_delete=models.SET_NULL)
    stage = models.CharField(max_length=20, choices=PIPELINE_STAGES, default="prospecting")
    value = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    probability = models.IntegerField(default=10)
    expected_close = models.DateField(null=True, blank=True)
    territory = models.CharField(max_length=100, blank=True)
    owner = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="deals")
    def __str__(self): return self.title
    class Meta:
        indexes = [models.Index(fields=["tenant", "stage"])]

class SalesTarget(TenantScoped):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    month = models.CharField(max_length=7, help_text="YYYY-MM")
    target = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    def __str__(self): return f"{self.user} {self.month} {self.target}"

class Activity(TenantScoped):
    KIND = [("call","Call"),("meeting","Meeting"),("note","Note"),("email","Email"),("task","Task")]
    kind = models.CharField(max_length=20, choices=KIND, default="note")
    subject = models.CharField(max_length=300); body = models.TextField(blank=True)
    related_lead = models.ForeignKey(Lead, null=True, blank=True, on_delete=models.SET_NULL)
    related_deal = models.ForeignKey(Deal, null=True, blank=True, on_delete=models.SET_NULL)
    related_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.SET_NULL)
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    due = models.DateTimeField(null=True, blank=True)
    def __str__(self): return self.subject

# ---- Products / Inventory / Quotations ----
class Category(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=200)
    def __str__(self): return self.name

class Warehouse(TenantScoped):
    name = models.CharField(max_length=200); location = models.CharField(max_length=200, blank=True)
    def __str__(self): return self.name

class Product(TenantScoped):
    name = models.CharField(max_length=200); sku = models.CharField(max_length=100, blank=True)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL)
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    stock = models.IntegerField(default=0); warehouse = models.ForeignKey(Warehouse, null=True, blank=True, on_delete=models.SET_NULL)
    description = models.TextField(blank=True)
    def __str__(self): return self.name

class Variant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    name = models.CharField(max_length=200); price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    stock = models.IntegerField(default=0)
    def __str__(self): return f"{self.product} - {self.name}"

class Quotation(TenantScoped):
    STATUS = [("draft","Draft"),("sent","Sent"),("approved","Approved"),("rejected","Rejected"),("accepted","Accepted")]
    number = models.CharField(max_length=50, unique=True, default=_qnum)
    account = models.ForeignKey(Account, null=True, on_delete=models.SET_NULL)
    deal = models.ForeignKey(Deal, null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=20, choices=STATUS, default="draft")
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0), MaxValueValidator(100)])
    gst_pct = models.DecimalField(max_digits=5, decimal_places=2, default=18, validators=[MinValueValidator(0), MaxValueValidator(100)])
    signed_by = models.CharField(max_length=200, blank=True, help_text="Typed e-signature name")
    signed_at = models.DateTimeField(null=True, blank=True)
    def subtotal(self):
        return sum((i.line_total() for i in self.items.all()), Decimal("0"))
    def total(self):
        sub = self.subtotal(); disc = sub * self.discount_pct / Decimal("100")
        taxable = sub - disc; return taxable + taxable * self.gst_pct / Decimal("100")
    def __str__(self): return self.number

class QuotationItem(models.Model):
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, null=True, on_delete=models.SET_NULL)
    qty = models.IntegerField(default=1); unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    def line_total(self): return self.qty * self.unit_price

# ---- Orders / Finance ----
class SalesOrder(TenantScoped):
    STATUS = [("draft","Draft"),("confirmed","Confirmed"),("shipped","Shipped"),("delivered","Delivered"),("cancelled","Cancelled")]
    number = models.CharField(max_length=50, unique=True, default=_sonum)
    account = models.ForeignKey(Account, null=True, on_delete=models.SET_NULL)
    deal = models.ForeignKey(Deal, null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=20, choices=STATUS, default="draft")
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    def __str__(self): return self.number

class PurchaseOrder(TenantScoped):
    number = models.CharField(max_length=50, unique=True, default=_ponum)
    supplier = models.CharField(max_length=200); total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, default="draft")
    def __str__(self): return self.number

class Invoice(TenantScoped):
    STATUS = [("draft","Draft"),("sent","Sent"),("paid","Paid"),("overdue","Overdue"),("cancelled","Cancelled")]
    number = models.CharField(max_length=50, unique=True, default=_invnum)
    account = models.ForeignKey(Account, null=True, on_delete=models.SET_NULL)
    order = models.ForeignKey(SalesOrder, null=True, blank=True, on_delete=models.SET_NULL)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gst_pct = models.DecimalField(max_digits=5, decimal_places=2, default=18, validators=[MinValueValidator(0), MaxValueValidator(100)])
    status = models.CharField(max_length=20, choices=STATUS, default="draft")
    due_date = models.DateField(null=True, blank=True)
    # Public share link: presence of an unguessable token = sharing enabled.
    # Revoking clears it (public URL then 404s); regenerating replaces it.
    share_token = models.CharField(max_length=64, null=True, blank=True, unique=True, db_index=True)
    def gst_amount(self): return (self.subtotal * self.gst_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    def total(self): return (self.subtotal + self.gst_amount()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    def paid_total(self): return sum((p.amount for p in self.payments.all()), Decimal("0"))
    def credit_total(self): return sum((c.amount for c in self.credit_notes.all()), Decimal("0"))
    def outstanding(self): return self.total() - self.paid_total() - self.credit_total()
    def recompute_status(self):
        # NX-09: status follows money, not the last button pressed.
        if self.status in ("cancelled",): return
        if self.outstanding() <= 0 and self.total() > 0: self.status = "paid"
        elif self.status == "paid": self.status = "sent"
    class Meta:
        unique_together = ("tenant", "number")
        indexes = [models.Index(fields=["tenant", "status"])]
    def __str__(self): return self.number

class Payment(TenantScoped):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField(max_length=50, default="Bank Transfer")
    reference = models.CharField(max_length=100, blank=True)
    def __str__(self): return f"{self.invoice} {self.amount}"

class CreditNote(TenantScoped):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="credit_notes")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]); reason = models.CharField(max_length=300, blank=True)
    def __str__(self): return f"CN {self.invoice} {self.amount}"

class Expense(TenantScoped):
    title = models.CharField(max_length=200); amount = models.DecimalField(max_digits=12, decimal_places=2)
    category = models.CharField(max_length=100, blank=True); date = models.DateField(default=timezone.now)
    def __str__(self): return self.title

# ---- Tasks / Projects ----
class Project(TenantScoped):
    name = models.CharField(max_length=200); description = models.TextField(blank=True)
    def __str__(self): return self.name

class Task(TenantScoped):
    STATUS = [("todo","To Do"),("in_progress","In Progress"),("done","Done")]
    title = models.CharField(max_length=300); project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.SET_NULL)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="subtasks")
    status = models.CharField(max_length=20, choices=STATUS, default="todo")
    priority = models.CharField(max_length=20, default="Medium")
    assigned_to = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    due_date = models.DateField(null=True, blank=True)
    def __str__(self): return self.title

# ---- Comms / Marketing ----
class EmailTemplate(TenantScoped):
    name = models.CharField(max_length=200); subject = models.CharField(max_length=300); body = models.TextField()
    def __str__(self): return self.name

class Campaign(TenantScoped):
    STATUS = [("draft","Draft"),("sent","Sent")]
    name = models.CharField(max_length=200); template = models.ForeignKey(EmailTemplate, null=True, blank=True, on_delete=models.SET_NULL)
    audience = models.CharField(max_length=100, default="all_leads", help_text="all_leads / all_customers")
    status = models.CharField(max_length=20, choices=STATUS, default="draft")
    sent_count = models.IntegerField(default=0)
    def __str__(self): return self.name

class CommunicationLog(TenantScoped):
    CHANNEL = [("email","Email"),("sms","SMS"),("whatsapp","WhatsApp"),("call","Call"),("push","Push")]
    channel = models.CharField(max_length=20, choices=CHANNEL)
    to = models.CharField(max_length=200); subject = models.CharField(max_length=300, blank=True)
    body = models.TextField(blank=True); status = models.CharField(max_length=50, default="queued")
    def __str__(self): return f"{self.channel} -> {self.to}"

# ---- Support ----
class Ticket(TenantScoped):
    STATUS = [("open","Open"),("in_progress","In Progress"),("resolved","Resolved"),("closed","Closed")]
    PRIORITY = [("low","Low"),("medium","Medium"),("high","High"),("urgent","Urgent")]
    title = models.CharField(max_length=300); account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=20, choices=STATUS, default="open")
    priority = models.CharField(max_length=20, choices=PRIORITY, default="medium")
    sla_due = models.DateTimeField(null=True, blank=True)
    assigned_to = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    description = models.TextField(blank=True)
    def is_sla_breached(self):
        return bool(self.sla_due and timezone.now() > self.sla_due and self.status not in ("resolved","closed"))
    def __str__(self): return self.title

class KnowledgeArticle(TenantScoped):
    title = models.CharField(max_length=300); body = models.TextField(); category = models.CharField(max_length=100, blank=True)
    def __str__(self): return self.title

class Feedback(TenantScoped):
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.SET_NULL)
    csat = models.IntegerField(default=5, help_text="1-5"); comment = models.TextField(blank=True)
    def __str__(self): return f"CSAT {self.csat}"

# ---- HR ----
class Employee(TenantScoped):
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    name = models.CharField(max_length=200); department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL)
    designation = models.CharField(max_length=100, blank=True); salary = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    def __str__(self): return self.name

class Attendance(TenantScoped):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE)
    date = models.DateField(default=timezone.now); check_in = models.TimeField(null=True, blank=True); check_out = models.TimeField(null=True, blank=True)
    def __str__(self): return f"{self.employee} {self.date}"

class LeaveRequest(TenantScoped):
    STATUS = [("pending","Pending"),("approved","Approved"),("rejected","Rejected")]
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE)
    start = models.DateField(); end = models.DateField(); reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="pending")
    def __str__(self): return f"{self.employee} {self.start}-{self.end}"

# ---- Automation / SaaS / Audit ----
class WorkflowRule(TenantScoped):
    TRIGGER = [("lead_created","Lead created"),("deal_won","Deal won"),("ticket_created","Ticket created"),("invoice_overdue","Invoice overdue")]
    ACTION = [("assign_lead","Assign lead to manager"),("create_task","Create follow-up task"),("notify","Create notification"),("escalate_ticket","Escalate ticket to urgent")]
    name = models.CharField(max_length=200); trigger = models.CharField(max_length=30, choices=TRIGGER)
    action = models.CharField(max_length=30, choices=ACTION); active = models.BooleanField(default=True)
    def __str__(self): return self.name

class Webhook(TenantScoped):
    url = models.URLField(); event = models.CharField(max_length=50, default="lead_created")
    last_status = models.IntegerField(null=True, blank=True); last_ping = models.DateTimeField(null=True, blank=True)
    def __str__(self): return self.url

class AuditLog(models.Model):
    tenant = models.ForeignKey(Tenant, null=True, on_delete=models.SET_NULL)
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=20); model = models.CharField(max_length=100); object_id = models.CharField(max_length=100, blank=True)
    detail = models.TextField(blank=True); created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return f"{self.action} {self.model} {self.object_id}"
    class Meta:
        indexes = [models.Index(fields=["tenant", "-created_at"])]

class Document(TenantScoped):
    title = models.CharField(max_length=300); file = models.FileField(upload_to="attachments/", validators=[FileExtensionValidator(["pdf","png","jpg","jpeg","docx","xlsx","csv","txt"])])
    related_lead = models.ForeignKey(Lead, null=True, blank=True, on_delete=models.SET_NULL)
    related_deal = models.ForeignKey(Deal, null=True, blank=True, on_delete=models.SET_NULL)
    version = models.IntegerField(default=1)
    def __str__(self): return self.title

class SubscriptionPlan(models.Model):
    name = models.CharField(max_length=100); price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    max_users = models.IntegerField(default=5); max_leads = models.IntegerField(default=1000)
    def __str__(self): return self.name

class Subscription(models.Model):
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE)
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT)
    active = models.BooleanField(default=True); renews_on = models.DateField(null=True, blank=True)
    def __str__(self): return f"{self.tenant} {self.plan}"

class FeatureFlag(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    key = models.CharField(max_length=100); enabled = models.BooleanField(default=True)
    class Meta: unique_together = ("tenant","key")
    def __str__(self): return f"{self.tenant}:{self.key}={self.enabled}"

class APIKey(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    name = models.CharField(max_length=100); key_hash = models.CharField(max_length=64, unique=True)
    prefix = models.CharField(max_length=12); created_at = models.DateTimeField(auto_now_add=True)
    revoked = models.BooleanField(default=False)
    @staticmethod
    def make_key():
        raw = "nx_" + uuid.uuid4().hex
        return raw, hashlib.sha256(raw.encode()).hexdigest()
    def __str__(self): return f"{self.name} ({self.prefix}...)"

class SystemSetting(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    key = models.CharField(max_length=100); value = models.TextField(blank=True)
    class Meta: unique_together = ("tenant","key")

class Notification(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    message = models.CharField(max_length=500); read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.message[:80]

class ScheduledReport(TenantScoped):
    name = models.CharField(max_length=200); report_type = models.CharField(max_length=50, default="revenue")
    frequency = models.CharField(max_length=20, default="weekly"); email_to = models.EmailField(blank=True)
    active = models.BooleanField(default=True)
    def __str__(self): return self.name

class SavedView(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE); name = models.CharField(max_length=100)
    module = models.CharField(max_length=50, default="leads"); filters = models.JSONField(default=dict, blank=True)
    def __str__(self): return self.name

# ---- v2: Company branding, Nexora AI agent ----
class CompanyProfile(models.Model):
    """Per-tenant branding shown on landing, invoices, quotations and emails."""
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="branding")
    tagline = models.CharField(max_length=200, default="Sell smarter. Serve better.")
    logo = models.ImageField(upload_to="branding/", null=True, blank=True, validators=[FileExtensionValidator(["png","jpg","jpeg","svg"])])
    gstin = models.CharField(max_length=20, blank=True)
    currency = models.CharField(max_length=10, default="INR")
    address = models.TextField(blank=True)
    timezone = models.CharField(max_length=50, default="Asia/Kolkata")
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self): return f"Branding: {self.tenant}"

    def logo_url(self):
        if self.logo:
            return self.logo.url
        return "/static/crm/logo.png"

class AgentConversation(TenantScoped):
    """One Nexora AI chat thread per user (tenant-isolated)."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="agent_conversations")
    title = models.CharField(max_length=200, default="Nexora AI chat")
    def __str__(self): return f"{self.title} ({self.user})"

class AgentMessage(models.Model):
    conversation = models.ForeignKey(AgentConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=[("user", "User"), ("agent", "Nexora AI")])
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta: ordering = ["created_at"]
    def __str__(self): return f"{self.role}: {self.text[:60]}"
