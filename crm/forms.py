from django import forms
from .models import *
from django.contrib.auth.models import User

def _cls(field):
    field.widget.attrs.setdefault("class", "input"); return field

class LeadForm(forms.ModelForm):
    class Meta:
        model = Lead
        fields = ["name","email","phone","company","source","status","city","follow_up","notes","custom_fields"]
        widgets = {"follow_up": forms.DateInput(attrs={"type":"date"}), "notes": forms.Textarea(attrs={"rows":3})}
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class AccountForm(forms.ModelForm):
    class Meta: model = Account; fields = ["name","type","industry","city","tags","segment"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class ContactForm(forms.ModelForm):
    class Meta: model = Contact; fields = ["account","name","email","phone","role"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class DealForm(forms.ModelForm):
    class Meta: model = Deal; fields = ["title","account","lead","stage","value","probability","expected_close","territory"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["expected_close"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class ProductForm(forms.ModelForm):
    class Meta: model = Product; fields = ["name","sku","category","price","stock","warehouse","description"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class QuotationForm(forms.ModelForm):
    class Meta: model = Quotation; fields = ["account","deal","status","discount_pct","gst_pct"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class InvoiceForm(forms.ModelForm):
    class Meta: model = Invoice; fields = ["account","order","subtotal","gst_pct","status","due_date"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["due_date"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class TaskForm(forms.ModelForm):
    class Meta: model = Task; fields = ["title","project","parent","status","priority","due_date"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["due_date"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class TicketForm(forms.ModelForm):
    class Meta: model = Ticket; fields = ["title","account","status","priority","description"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class CampaignForm(forms.ModelForm):
    class Meta: model = Campaign; fields = ["name","template","audience"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class EmailTemplateForm(forms.ModelForm):
    class Meta: model = EmailTemplate; fields = ["name","subject","body"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class DocumentForm(forms.ModelForm):
    class Meta: model = Document; fields = ["title","file","related_lead","related_deal"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class WorkflowForm(forms.ModelForm):
    class Meta: model = WorkflowRule; fields = ["name","trigger","action","active"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class LeaveForm(forms.ModelForm):
    class Meta: model = LeaveRequest; fields = ["employee","start","end","reason"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)
        self.fields["start"].widget = forms.DateInput(attrs={"type":"date","class":"input"})
        self.fields["end"].widget = forms.DateInput(attrs={"type":"date","class":"input"})

class RegisterForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class":"input"}))
    company = forms.CharField(max_length=200, widget=forms.TextInput(attrs={"class":"input"}))
    class Meta: model = User; fields = ["username","email","first_name","last_name"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class CompanyProfileForm(forms.ModelForm):
    class Meta: model = CompanyProfile; fields = ["tagline","logo","gstin","currency","address","timezone"]
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values(): _cls(f)

class CaptureForm(forms.Form):
    """Public lead-capture form (no login)."""
    name = forms.CharField(max_length=200, widget=forms.TextInput(attrs={"class":"input","placeholder":"Your name"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"class":"input","placeholder":"you@company.com"}))
    phone = forms.CharField(max_length=20, required=False, widget=forms.TextInput(attrs={"class":"input","placeholder":"Phone (optional)"}))
    company = forms.CharField(max_length=200, required=False, widget=forms.TextInput(attrs={"class":"input","placeholder":"Company (optional)"}))
    message = forms.CharField(required=False, widget=forms.Textarea(attrs={"class":"input","rows":3,"placeholder":"How can we help?"}))
