from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .models import *

class TenantScopedFormMixin:
    """NX-01: scope every FK/M2M queryset to the request tenant.

    Forms must be constructed with tenant=<request tenant>. Without a
    tenant every related-object field is empty (fail closed), so a
    dropdown can never list another workspace's records and a crafted
    POST cannot link to them.
    """
    def __init__(self, *a, tenant=None, **k):
        self.tenant = tenant
        super().__init__(*a, **k)
        for field in self.fields.values():
            queryset = getattr(field, "queryset", None)
            if queryset is None:
                continue
            model = queryset.model
            if tenant is None:
                field.queryset = queryset.none()
            elif model is User:
                field.queryset = queryset.filter(memberships__tenant=tenant).distinct()
            elif any(f.name == "tenant" for f in model._meta.fields):
                field.queryset = queryset.filter(tenant=tenant)
            else:
                field.queryset = queryset.none()

def _cls(field):
    field.widget.attrs.setdefault("class", "input"); return field

class LeadForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta:
        model = Lead
        fields = ["name","email","phone","company","source","status","city","follow_up","notes","custom_fields"]
        widgets = {"follow_up": forms.DateInput(attrs={"type":"date"}), "notes": forms.Textarea(attrs={"rows":3})}
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class AccountForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Account; fields = ["name","type","industry","city","tags","segment"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class ContactForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Contact; fields = ["account","name","email","phone","role"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class DealForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Deal; fields = ["title","account","lead","stage","value","probability","expected_close","territory"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["expected_close"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class ProductForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Product; fields = ["name","sku","category","price","stock","warehouse","description"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class QuotationForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Quotation; fields = ["account","deal","status","discount_pct","gst_pct"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class InvoiceForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Invoice; fields = ["account","order","subtotal","gst_pct","status","due_date"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["due_date"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class TaskForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Task; fields = ["title","project","parent","status","priority","due_date"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["due_date"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class TicketForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Ticket; fields = ["title","account","status","priority","description"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class CampaignForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Campaign; fields = ["name","template","audience"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class EmailTemplateForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = EmailTemplate; fields = ["name","subject","body"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class DocumentForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = Document; fields = ["title","file","related_lead","related_deal"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
    def clean_file(self):
        # NX-12: 5 MB max, allowlist enforced also at model level.
        f = self.cleaned_data.get("file")
        if f and f.size > 5 * 1024 * 1024: raise ValidationError("File too large (max 5 MB).")
        return f

class WorkflowForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = WorkflowRule; fields = ["name","trigger","action","active"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class LeaveForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = LeaveRequest; fields = ["employee","start","end","reason"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["start"].widget = forms.DateInput(attrs={"type":"date","class":"input"})
        self.fields["end"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class RegisterForm(TenantScopedFormMixin, forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class":"input"}))
    company = forms.CharField(max_length=200, widget=forms.TextInput(attrs={"class":"input"}))
    class Meta: model = User; fields = ["username","email","first_name","last_name"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
    def clean_password(self):
        password = self.cleaned_data.get("password", "")
        # NX-10: run the configured AUTH_PASSWORD_VALIDATORS (previously
        # registration bypassed them entirely).
        candidate = User(username=self.cleaned_data.get("username", ""),
                         email=self.cleaned_data.get("email", ""),
                         first_name=self.cleaned_data.get("first_name", ""),
                         last_name=self.cleaned_data.get("last_name", ""))
        validate_password(password, user=candidate)
        return password

class CompanyProfileForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta: model = CompanyProfile; fields = ["tagline","logo","gstin","currency","address","timezone"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
    def clean_logo(self):
        f = self.cleaned_data.get("logo")
        if f and f.size > 2 * 1024 * 1024: raise ValidationError("Logo too large (max 2 MB).")
        return f

class CaptureForm(forms.Form):
    """Public lead-capture form (no login)."""
    name = forms.CharField(max_length=200, widget=forms.TextInput(attrs={"class":"input","placeholder":"Your name"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"class":"input","placeholder":"you@company.com"}))
    phone = forms.CharField(max_length=20, required=False, widget=forms.TextInput(attrs={"class":"input","placeholder":"Phone (optional)"}))
    company = forms.CharField(max_length=200, required=False, widget=forms.TextInput(attrs={"class":"input","placeholder":"Company (optional)"}))
    message = forms.CharField(required=False, widget=forms.Textarea(attrs={"class":"input","rows":3,"placeholder":"How can we help?"}))
