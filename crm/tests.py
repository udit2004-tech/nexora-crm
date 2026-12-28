"""NEXORA CRM test suite — 30+ tests, 0 failures target."""
from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework.authtoken.models import Token
from decimal import Decimal
from django.utils import timezone
from datetime import timedelta
from .models import *
from . import ai

def make_tenant_user(username="admin", role="CompanyAdmin"):
    t = Tenant.objects.create(name=f"T-{username}", slug=f"t-{username}")
    u = User.objects.create_user(username=username, password="Pass@1234", email=f"{username}@x.in")
    Membership.objects.create(user=u, tenant=t, role=role)
    return t, u

class AuthTests(TestCase):
    def test_landing_200(self): self.assertEqual(self.client.get("/").status_code, 200)
    def test_login_page_200(self): self.assertEqual(self.client.get("/login/").status_code, 200)
    def test_register_creates_tenant(self):
        r = self.client.post("/register/", {"username": "newco", "email": "n@x.in", "first_name": "N", "last_name": "C", "password": "StrongPass@1", "company": "NewCo"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Tenant.objects.filter(name="NewCo").exists())
    def test_dashboard_requires_login(self): self.assertEqual(self.client.get("/dashboard/").status_code, 302)
    def test_password_reset_page_200(self): self.assertEqual(self.client.get("/password-reset/").status_code, 200)

class LeadTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.client.force_login(self.u)
    def test_create_lead(self):
        r = self.client.post("/leads/new/", {"name": "Test Lead", "email": "t@x.in", "phone": "111", "company": "TC", "source": "Website", "status": "new", "city": "Mumbai", "notes": "", "custom_fields": "{}"})
        self.assertEqual(r.status_code, 302); self.assertTrue(Lead.objects.filter(email="t@x.in").exists())
    def test_duplicate_email_blocked(self):
        Lead.objects.create(tenant=self.t, name="A", email="dup@x.in")
        r = self.client.post("/leads/new/", {"name": "B", "email": "dup@x.in", "phone": "222", "company": "", "source": "Website", "status": "new", "city": "", "notes": "", "custom_fields": "{}"})
        self.assertEqual(Lead.objects.filter(email="dup@x.in").count(), 1)
        self.assertContains(r, "Duplicate blocked")
    def test_duplicate_phone_blocked_via_api(self):
        Lead.objects.create(tenant=self.t, name="A", phone="999")
        c = APIClient(); c.force_authenticate(user=self.u)
        r = c.post("/api/v1/leads/", {"name": "B", "phone": "999", "source": "Website", "status": "new"})
        self.assertEqual(r.status_code, 400)
    def test_lead_convert(self):
        l = Lead.objects.create(tenant=self.t, name="Conv", email="c@x.in", company="ConvCo")
        self.client.post(f"/leads/{l.pk}/convert/")
        l.refresh_from_db(); self.assertEqual(l.status, "converted")
        self.assertTrue(Account.objects.filter(name="ConvCo").exists()); self.assertTrue(Deal.objects.filter(lead=l).exists())
    def test_lead_export_csv(self):
        Lead.objects.create(tenant=self.t, name="E", email="e@x.in")
        r = self.client.get("/leads/export/"); self.assertEqual(r.status_code, 200); self.assertIn("text/csv", r["Content-Type"])
    def test_lead_import_csv(self):
        import io
        f = io.BytesIO(b"name,email,phone,company,city,source\nImp,imp@x.in,123,IC,Mumbai,Website\n")
        f.name = "leads.csv"
        r = self.client.post("/leads/import/", {"file": f}); self.assertEqual(r.status_code, 302)
        self.assertTrue(Lead.objects.filter(email="imp@x.in").exists())
    def test_bulk_status(self):
        l = Lead.objects.create(tenant=self.t, name="B1")
        r = self.client.post("/leads/bulk/", {"ids": [str(l.pk)], "action": "qualified"})
        l.refresh_from_db(); self.assertEqual(l.status, "qualified")

class TenantIsolationTests(TestCase):
    def test_api_tenant_isolation(self):
        t1, u1 = make_tenant_user("u1"); t2, u2 = make_tenant_user("u2")
        Lead.objects.create(tenant=t1, name="Secret Lead", email="s@x.in")
        c = APIClient(); c.force_authenticate(user=u2)
        r = c.get("/api/v1/leads/")
        self.assertEqual(r.status_code, 200)
        names = [x["name"] for x in r.json()["results"]]
        self.assertNotIn("Secret Lead", names)
        # direct detail also 404 for other tenant
        lid = Lead.objects.get(name="Secret Lead").pk
        self.assertEqual(c.get(f"/api/v1/leads/{lid}/").status_code, 404)
    def test_web_tenant_isolation(self):
        t1, u1 = make_tenant_user("w1"); t2, u2 = make_tenant_user("w2")
        l = Lead.objects.create(tenant=t1, name="WebSecret")
        self.client.force_login(u2)
        self.assertEqual(self.client.get(f"/leads/{l.pk}/").status_code, 404)

class DealFinanceTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.client.force_login(self.u)
    def test_deal_pipeline_stage_change(self):
        d = Deal.objects.create(tenant=self.t, title="D1", value=100000, stage="prospecting")
        self.client.post(f"/deals/{d.pk}/stage/", {"stage": "closed_won"})
        d.refresh_from_db(); self.assertEqual(d.stage, "closed_won"); self.assertEqual(d.probability, 100)
    def test_invoice_gst_math(self):
        inv = Invoice.objects.create(tenant=self.t, subtotal=Decimal("100000"), gst_pct=Decimal("18"))
        self.assertEqual(inv.gst_amount(), Decimal("18000")); self.assertEqual(inv.total(), Decimal("118000"))
        Payment.objects.create(tenant=self.t, invoice=inv, amount=Decimal("50000"))
        self.assertEqual(inv.outstanding(), Decimal("68000"))
    def test_quotation_totals(self):
        acc = Account.objects.create(tenant=self.t, name="QAcc")
        q = Quotation.objects.create(tenant=self.t, account=acc, discount_pct=10, gst_pct=18)
        p = Product.objects.create(tenant=self.t, name="P", price=1000)
        QuotationItem.objects.create(quotation=q, product=p, qty=2, unit_price=1000)
        self.assertEqual(q.subtotal(), Decimal("2000")); self.assertEqual(q.total(), Decimal("2124"))
    def test_forecast_math(self):
        Deal.objects.create(tenant=self.t, title="W1", value=100000, stage="closed_won")
        Deal.objects.create(tenant=self.t, title="W2", value=200000, stage="closed_won")
        f, note = ai.forecast_next_month(Deal.objects.filter(tenant=self.t))
        self.assertEqual(f, 150000.0)
    def test_quotation_pdf_200(self):
        acc = Account.objects.create(tenant=self.t, name="Q2")
        q = Quotation.objects.create(tenant=self.t, account=acc)
        r = self.client.get(f"/quotations/{q.pk}/pdf/"); self.assertEqual(r.status_code, 200); self.assertEqual(r["Content-Type"], "application/pdf")
    def test_invoice_qr_200(self):
        inv = Invoice.objects.create(tenant=self.t, subtotal=1000)
        self.assertEqual(self.client.get(f"/invoices/{inv.pk}/qr/").status_code, 200)

class AITests(TestCase):
    def test_score_range_and_breakdown(self):
        t, u = make_tenant_user("ai1")
        l = Lead(name="AI", email="a@x.in", phone="1", company="C", source="Referral", status="qualified")
        s, b = ai.score_lead(l); self.assertTrue(0 <= s <= 100); self.assertIn("source", b); self.assertGreater(b["source"], 0)
    def test_conversion_probability(self):
        d = Deal(stage="negotiation"); self.assertEqual(ai.conversion_probability(d), 75)
    def test_churn_high_no_activity(self):
        t, u = make_tenant_user("ai2"); acc = Account.objects.create(tenant=t, name="Ch")
        risk, _ = ai.churn_risk(acc, [], []); self.assertEqual(risk, "High")
    def test_sentiment(self):
        self.assertEqual(ai.sentiment("I love this great service")[0], "Positive")
        self.assertEqual(ai.sentiment("This is terrible, I want a refund")[0], "Negative")
    def test_nlq_parse(self):
        p = ai.parse_natural_query("leads from Mumbai"); self.assertEqual(p["filters"].get("city"), "Mumbai")
        self.assertEqual(ai.parse_natural_query("open deals")["module"], "deals")
    def test_next_best_action(self):
        self.assertIn("Call", ai.next_best_action(Lead(status="new")))

class SupportWorkflowTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.client.force_login(self.u)
    def test_ticket_sla_breach(self):
        tk = Ticket.objects.create(tenant=self.t, title="Old", sla_due=timezone.now() - timedelta(hours=1))
        self.assertTrue(tk.is_sla_breached())
        tk2 = Ticket.objects.create(tenant=self.t, title="New", sla_due=timezone.now() + timedelta(hours=5))
        self.assertFalse(tk2.is_sla_breached())
    def test_ticket_create_sets_sla(self):
        r = self.client.post("/tickets/new/", {"title": "T1", "status": "open", "priority": "high", "description": "x"})
        self.assertEqual(r.status_code, 302); self.assertIsNotNone(Ticket.objects.get(title="T1").sla_due)
    def test_workflow_creates_task_on_lead(self):
        WorkflowRule.objects.create(tenant=self.t, name="W", trigger="lead_created", action="create_task")
        self.client.post("/leads/new/", {"name": "WF", "email": "wf@x.in", "phone": "1", "company": "", "source": "Website", "status": "new", "city": "", "notes": "", "custom_fields": "{}"})
        self.assertTrue(Task.objects.filter(title__icontains="WF").exists())
    def test_task_status_move(self):
        task = Task.objects.create(tenant=self.t, title="MoveMe", status="todo")
        self.client.post(f"/tasks/{task.pk}/status/", {"status": "done"})
        task.refresh_from_db(); self.assertEqual(task.status, "done")

class ApiTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.c = APIClient(); self.c.force_authenticate(user=self.u)
    def test_api_health(self): self.assertEqual(self.c.get("/api/v1/health/").status_code, 200)
    def test_api_lead_crud(self):
        r = self.c.post("/api/v1/leads/", {"name": "API Lead", "email": "api@x.in", "source": "Website", "status": "new"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.c.get("/api/v1/leads/").status_code, 200)
        self.assertEqual(self.c.get("/api/v1/deals/").status_code, 200)
        self.assertEqual(self.c.get("/api/v1/invoices/").status_code, 200)
        self.assertEqual(self.c.get("/api/v1/tickets/").status_code, 200)
    def test_api_unauthenticated_401(self):
        self.assertEqual(APIClient().get("/api/v1/leads/").status_code, 403)
    def test_api_token_obtain(self):
        r = self.client.post("/api/v1/token/", {"username": "admin", "password": "Pass@1234"})
        self.assertEqual(r.status_code, 200); self.assertIn("token", r.json())

class PageTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.client.force_login(self.u)
    def test_pages_200(self):
        for url in ["/dashboard/", "/leads/", "/customers/", "/deals/", "/pipeline/", "/products/", "/quotations/",
                    "/orders/", "/invoices/", "/finance/", "/tasks/", "/kanban/", "/calendar/", "/campaigns/",
                    "/tickets/", "/knowledge/", "/hr/", "/workflows/", "/ai/", "/reports/", "/documents/",
                    "/audit/", "/integrations/", "/api-docs/", "/search/?q=test"]:
            r = self.client.get(url); self.assertEqual(r.status_code, 200, url)
    def test_reports_excel_export(self):
        r = self.client.get("/reports/export/excel/"); self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheet", r["Content-Type"])
    def test_document_upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        f = SimpleUploadedFile("test.txt", b"hello nexora")
        r = self.client.post("/documents/", {"title": "Doc1", "file": f})
        self.assertEqual(r.status_code, 302); self.assertTrue(Document.objects.filter(title="Doc1").exists())

# ================= v2 tests =================
from crm.agent import run_agent, llm_available
from crm.models import AgentConversation, AgentMessage, CompanyProfile

class HealthBrandingTests(TestCase):
    def test_health_endpoint_ok(self):
        r = self.client.get("/health/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok"); self.assertEqual(r.json()["db"], "ok")
    def test_logo_files_exist_and_landing_shows_logo(self):
        import os
        from django.conf import settings
        self.assertTrue(os.path.exists(settings.BASE_DIR / "crm" / "static" / "crm" / "logo.png"))
        self.assertTrue(os.path.exists(settings.BASE_DIR / "crm" / "static" / "crm" / "favicon.png"))
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "logo.png")
        self.assertContains(r, "NEXORA CRM")

class AgentTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.client.force_login(self.u)
    def test_agent_pipeline_summary(self):
        reply, created = run_agent(self.t, self.u, "pipeline value")
        self.assertIn("Pipeline", reply); self.assertEqual(created, [])
    def test_agent_create_lead_action(self):
        reply, created = run_agent(self.t, self.u, "create lead Priya Sharma priya@agent.in 9876500001")
        self.assertTrue(Lead.objects.filter(email="priya@agent.in").exists())
        self.assertEqual(created[0]["type"], "lead"); self.assertIn("/leads/", created[0]["url"])
    def test_agent_create_lead_duplicate_blocked(self):
        Lead.objects.create(tenant=self.t, name="Dup", email="dup@agent.in")
        reply, created = run_agent(self.t, self.u, "create lead Dup2 dup@agent.in 111")
        self.assertEqual(Lead.objects.filter(email="dup@agent.in").count(), 1)
        self.assertIn("already exists", reply)
    def test_agent_create_task_tomorrow(self):
        reply, created = run_agent(self.t, self.u, "create task Call Rahul tomorrow")
        task = Task.objects.get(title="Call Rahul")
        self.assertEqual(task.due_date, timezone.now().date() + timedelta(days=1))
    def test_agent_briefing_and_top_leads(self):
        Lead.objects.create(tenant=self.t, name="Top", email="top@x.in", source="Referral", status="qualified")
        reply, _ = run_agent(self.t, self.u, "daily briefing")
        self.assertIn("Top lead", reply)
        reply2, _ = run_agent(self.t, self.u, "show top leads")
        self.assertIn("Top", reply2)
    def test_agent_draft_email_and_customer_summary(self):
        acc = Account.objects.create(tenant=self.t, name="Acme Corp", city="Mumbai")
        reply, _ = run_agent(self.t, self.u, "summarise customer Acme")
        self.assertIn("Acme Corp", reply)
        reply2, _ = run_agent(self.t, self.u, "draft email to Acme about pricing")
        self.assertIn("Acme", reply2)
    def test_agent_history_tenant_isolated(self):
        t2, u2 = make_tenant_user("other2")
        run_agent(self.t, self.u, "pipeline value")
        c = APIClient(); c.force_authenticate(user=u2)
        r = c.get("/api/v1/ai-agent/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["messages"], [])
    def test_agent_page_and_api(self):
        r = self.client.get("/ai-agent/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Nexora AI")
        r = self.client.post("/ai-agent/", {"message": "create lead Web Agent web@agent.in 1234567890"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Lead.objects.filter(email="web@agent.in").exists())
        c = APIClient(); c.force_authenticate(user=self.u)
        r = c.post("/api/v1/ai-agent/", {"message": "pipeline value"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Pipeline", r.json()["reply"])
        self.assertFalse(r.json()["llm_configured"])  # no OPENAI_API_KEY in test env

class SignupCaptureTests(TestCase):
    def test_public_signup_creates_unique_tenant_and_admin(self):
        r = self.client.post("/register/", {"username": "acme1", "email": "a@acme.in", "first_name": "A", "last_name": "C", "password": "StrongPass@1", "company": "Acme Corp"})
        self.assertEqual(r.status_code, 302)
        t = Tenant.objects.get(name="Acme Corp")
        self.assertEqual(t.slug, "acme-corp")
        self.assertTrue(Membership.objects.filter(user__username="acme1", tenant=t, role="CompanyAdmin").exists())
        self.assertTrue(CompanyProfile.objects.filter(tenant=t).exists())
        # second company with same name gets a unique slug, not a crash
        self.client.logout()
        r = self.client.post("/register/", {"username": "acme2", "email": "a2@acme.in", "first_name": "A", "last_name": "C", "password": "StrongPass@1", "company": "Acme Corp"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Tenant.objects.filter(slug="acme-corp-2").exists())
    def test_capture_form_creates_lead_in_right_tenant(self):
        t1, u1 = make_tenant_user("cap1"); t2, u2 = make_tenant_user("cap2")
        r = self.client.post(f"/capture/{t1.slug}/", {"name": "Captured", "email": "cap@x.in", "phone": "555", "company": "CapCo", "message": "Interested"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Lead.objects.filter(tenant=t1, email="cap@x.in").exists())
        self.assertFalse(Lead.objects.filter(tenant=t2, email="cap@x.in").exists())
        self.assertContains(r, "Thank you")
    def test_capture_form_404_unknown_slug(self):
        self.assertEqual(self.client.get("/capture/no-such-tenant/").status_code, 404)

class NotificationPortalTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.client.force_login(self.u)
    def test_ticket_creates_notification_for_support(self):
        sup = User.objects.create_user(username="sup2", password="Pass@1234")
        Membership.objects.create(user=sup, tenant=self.t, role="Support")
        self.client.post("/tickets/new/", {"title": "Help!", "status": "open", "priority": "high", "description": "x"})
        self.assertTrue(Notification.objects.filter(user=sup, message__icontains="Help!").exists())
    def test_notifications_page_and_mark_read(self):
        n = Notification.objects.create(tenant=self.t, user=self.u, message="Hello notify")
        r = self.client.get("/notifications/")
        self.assertEqual(r.status_code, 200); self.assertContains(r, "Hello notify")
        self.client.post(f"/notifications/{n.pk}/read/")
        n.refresh_from_db(); self.assertTrue(n.read)
        Notification.objects.create(tenant=self.t, user=self.u, message="Second")
        self.client.post("/notifications/read-all/")
        self.assertEqual(Notification.objects.filter(user=self.u, read=False).count(), 0)
    def test_customer_portal_isolation(self):
        cust = User.objects.create_user(username="cust1", password="Pass@1234", email="cust1@x.in")
        Membership.objects.create(user=cust, tenant=self.t, role="Customer")
        mine = Account.objects.create(tenant=self.t, name="Mine Ltd", owner_user=cust)
        other = Account.objects.create(tenant=self.t, name="Other Ltd")
        Invoice.objects.create(tenant=self.t, account=other, subtotal=1000)
        self.client.force_login(cust)
        r = self.client.get("/portal/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Mine Ltd"); self.assertNotContains(r, "Other Ltd")
        self.assertEqual(self.client.get(f"/customers/{other.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/customers/{mine.pk}/").status_code, 200)
        # portal ticket raise works and is scoped to own account
        r = self.client.post("/portal/", {"raise_ticket": "1", "title": "Portal help", "description": "please help"})
        self.assertTrue(Ticket.objects.filter(account=mine, title="Portal help").exists())

class SettingsMergeImportTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user(); self.client.force_login(self.u)
    def test_settings_save_branding(self):
        r = self.client.post("/settings/", {"tagline": "We sell brilliantly", "gstin": "27ABCDE1234F1Z5", "currency": "INR", "address": "Mumbai", "timezone": "Asia/Kolkata"})
        self.assertEqual(r.status_code, 302)
        p = CompanyProfile.objects.get(tenant=self.t)
        self.assertEqual(p.tagline, "We sell brilliantly"); self.assertEqual(p.gstin, "27ABCDE1234F1Z5")
        r = self.client.get("/settings/")
        self.assertContains(r, "capture/" + self.t.slug)
    def test_settings_logo_upload(self):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        buf = io.BytesIO(); Image.new("RGB", (10, 10), (37, 99, 235)).save(buf, format="PNG")
        f = SimpleUploadedFile("logo.png", buf.getvalue(), content_type="image/png")
        r = self.client.post("/settings/", {"tagline": "T", "currency": "INR", "timezone": "Asia/Kolkata", "logo": f})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(CompanyProfile.objects.get(tenant=self.t).logo)
    def test_customers_csv_import(self):
        import io
        f = io.BytesIO(b"name,type,industry,city,tags,segment\nImpCo,company,Retail,Mumbai,,SMB\n")
        f.name = "customers.csv"
        r = self.client.post("/customers/import/", {"file": f})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Account.objects.filter(name="ImpCo").exists())
    def test_lead_merge_moves_deals_and_deletes_duplicate(self):
        a = Lead.objects.create(tenant=self.t, name="Keep Me", email="keep@x.in")
        b = Lead.objects.create(tenant=self.t, name="Dup Me", email="dup2@x.in", phone="777")
        Deal.objects.create(tenant=self.t, title="Dup deal", lead=b, value=1000)
        Activity.objects.create(tenant=self.t, kind="note", subject="Dup note", related_lead=b)
        r = self.client.post(f"/leads/{a.pk}/merge/", {"duplicate_id": str(b.pk)})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Lead.objects.filter(pk=b.pk).exists())
        self.assertTrue(Deal.objects.filter(lead=a).exists())
        self.assertTrue(Activity.objects.filter(related_lead=a).exists())
        a.refresh_from_db(); self.assertEqual(a.phone, "777")
    def test_dashboard_shows_insights_and_checklist(self):
        Lead.objects.create(tenant=self.t, name="Dash Lead", email="d@x.in", source="Referral", status="qualified")
        r = self.client.get("/dashboard/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Nexora AI insights")
        self.assertContains(r, "Getting started")

class WhatsAppClickToChatTests(TestCase):
    """Weekly feature 2026-12-19: WhatsApp click-to-chat via wa.me."""
    def setUp(self):
        self.t, self.u = make_tenant_user("wauser")
        self.client.force_login(self.u)
        self.lead = Lead.objects.create(tenant=self.t, name="Priya Sharma",
                                        phone="98765 43210", email="priya@x.in")

    # ---- phone normalization ----
    def test_normalize_10_digit_gets_india_code(self):
        from .whatsapp import normalize_phone
        self.assertEqual(normalize_phone("9876543210"), "919876543210")
    def test_normalize_spaces_dashes_parens(self):
        from .whatsapp import normalize_phone
        self.assertEqual(normalize_phone("(98765) 432-10"), "919876543210")
    def test_normalize_zero_prefixed_11_digit(self):
        from .whatsapp import normalize_phone
        self.assertEqual(normalize_phone("09876543210"), "919876543210")
    def test_normalize_plus91_kept(self):
        from .whatsapp import normalize_phone
        self.assertEqual(normalize_phone("+91 98765 43210"), "919876543210")
    def test_normalize_other_country_code_kept(self):
        from .whatsapp import normalize_phone
        self.assertEqual(normalize_phone("+1 415 555 0132"), "14155550132")
    def test_normalize_invalid_returns_none(self):
        from .whatsapp import normalize_phone
        for bad in ("", None, "12345", "abcdefghij", "98765", "+91 123"):
            self.assertIsNone(normalize_phone(bad), bad)
    def test_build_wa_url_encodes_text(self):
        from .whatsapp import build_wa_url
        url = build_wa_url("9876543210", "Hello Priya & team?")
        self.assertEqual(url, "https://wa.me/919876543210?text=Hello%20Priya%20%26%20team%3F")
        self.assertIsNone(build_wa_url("123", "hi"))

    # ---- templates ----
    def test_templates_filled_with_name_and_company(self):
        from .whatsapp import render_whatsapp_templates
        ts = render_whatsapp_templates("Priya Sharma", "T-wauser", "wauser")
        self.assertEqual([t["key"] for t in ts],
                         ["greeting", "follow_up", "quotation", "payment", "meeting"])
        for t in ts:
            self.assertIn("Priya Sharma", t["message"])
            self.assertIn("T-wauser", t["message"])
            self.assertNotIn("{name}", t["message"])

    # ---- picker page ----
    def test_picker_renders_templates_and_honesty_note(self):
        r = self.client.get(f"/leads/{self.lead.pk}/whatsapp/")
        self.assertEqual(r.status_code, 200)
        for label in ("General greeting", "Follow-up", "Quotation sent",
                      "Payment reminder", "Meeting reminder"):
            self.assertContains(r, label)
        self.assertContains(r, "Priya Sharma")
        self.assertContains(r, "not the WhatsApp Business API")
        self.assertContains(r, "+919876543210")
    def test_picker_no_phone_shows_clear_error(self):
        lead = Lead.objects.create(tenant=self.t, name="No Phone")
        r = self.client.get(f"/leads/{lead.pk}/whatsapp/")
        self.assertContains(r, "No phone number saved")
        self.assertNotContains(r, "Open WhatsApp chat")
    def test_picker_invalid_phone_shows_clear_error(self):
        lead = Lead.objects.create(tenant=self.t, name="Bad Phone", phone="12345")
        r = self.client.get(f"/leads/{lead.pk}/whatsapp/")
        self.assertContains(r, "cannot be used for WhatsApp")
        self.assertNotContains(r, "Open WhatsApp chat")

    # ---- send action: redirect + truthful activity log ----
    def test_post_redirects_to_wa_me_and_logs_activity(self):
        r = self.client.post(f"/leads/{self.lead.pk}/whatsapp/",
                             {"template": "follow_up", "message": "Hello Priya, following up!"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, "https://wa.me/919876543210?text=Hello%20Priya%2C%20following%20up%21")
        act = Activity.objects.get(related_lead=self.lead)
        self.assertEqual(act.tenant, self.t)
        self.assertEqual(act.user, self.u)
        self.assertIn("WhatsApp chat opened", act.subject)
        self.assertIn("Follow-up", act.subject)
        self.assertNotIn("sent", act.subject.lower().replace("quotation sent", ""))
    def test_post_empty_message_rejected_no_activity(self):
        r = self.client.post(f"/leads/{self.lead.pk}/whatsapp/",
                             {"template": "greeting", "message": "   "})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Message is empty")
        self.assertFalse(Activity.objects.filter(related_lead=self.lead).exists())
    def test_contact_post_logs_against_account(self):
        acc = Account.objects.create(tenant=self.t, name="Sharma Traders")
        c = Contact.objects.create(tenant=self.t, account=acc, name="Rahul",
                                   phone="098765 43211")
        r = self.client.post(f"/contacts/{c.pk}/whatsapp/",
                             {"template": "payment", "message": "Payment reminder"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.url.startswith("https://wa.me/919876543211?text="))
        act = Activity.objects.get(related_account=acc)
        self.assertIn("WhatsApp chat opened", act.subject)
        self.assertIn("Payment reminder", act.subject)

    # ---- tenant isolation / permissions ----
    def test_cross_tenant_lead_whatsapp_404(self):
        t2, u2 = make_tenant_user("waother")
        self.client.force_login(u2)
        self.assertEqual(self.client.get(f"/leads/{self.lead.pk}/whatsapp/").status_code, 404)
        self.assertEqual(self.client.post(f"/leads/{self.lead.pk}/whatsapp/",
                                          {"template": "greeting", "message": "hi"}).status_code, 404)
        self.assertFalse(Activity.objects.filter(related_lead=self.lead).exists())
    def test_customer_role_forbidden(self):
        t3, u3 = make_tenant_user("wacust", role="Customer")
        lead3 = Lead.objects.create(tenant=t3, name="Cust Lead", phone="9876543210")
        self.client.force_login(u3)
        self.assertEqual(self.client.get(f"/leads/{lead3.pk}/whatsapp/").status_code, 403)
    def test_whatsapp_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(f"/leads/{self.lead.pk}/whatsapp/").status_code, 302)

    # ---- buttons on pages ----
    def test_button_on_lead_detail_and_list(self):
        r = self.client.get(f"/leads/{self.lead.pk}/")
        self.assertContains(r, f'href="/leads/{self.lead.pk}/whatsapp/"')
        r = self.client.get("/leads/")
        self.assertContains(r, f'href="/leads/{self.lead.pk}/whatsapp/"')
    def test_no_phone_lead_shows_disabled_state(self):
        lead = Lead.objects.create(tenant=self.t, name="Phoneless")
        r = self.client.get(f"/leads/{lead.pk}/")
        self.assertContains(r, "WhatsApp (no phone)")
        self.assertNotContains(r, f'href="/leads/{lead.pk}/whatsapp/"')
    def test_button_on_customer_detail_and_list(self):
        acc = Account.objects.create(tenant=self.t, name="Acme Retail")
        c = Contact.objects.create(tenant=self.t, account=acc, name="Meera",
                                   phone="9876543212")
        r = self.client.get(f"/customers/{acc.pk}/")
        self.assertContains(r, f'href="/contacts/{c.pk}/whatsapp/"')
        r = self.client.get("/customers/")
        self.assertContains(r, f'href="/contacts/{c.pk}/whatsapp/"')
    def test_customer_without_contact_phone_shows_disabled(self):
        Account.objects.create(tenant=self.t, name="No Contact Co")
        r = self.client.get("/customers/")
        self.assertContains(r, "WhatsApp (no phone)")

class ExcelImportTests(TestCase):
    """Weekly feature 2026-12-21: Excel (.xlsx) import for leads & customers."""
    def setUp(self):
        self.t, self.u = make_tenant_user("xluser"); self.client.force_login(self.u)

    def _xlsx(self, rows, name="import.xlsx"):
        import io
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active
        for row in rows: ws.append(row)
        buf = io.BytesIO(); wb.save(buf); buf.seek(0); buf.name = name
        return buf

    def test_xlsx_lead_import_happy_path(self):
        f = self._xlsx([["name", "email", "phone", "company", "city", "source"],
                        ["Asha Verma", "asha@x.in", "9876543210", "Asha Traders", "Delhi", "Referral"],
                        ["Ravi Kumar", "ravi@x.in", "9812345678", "", "Pune", "Website"]])
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "2 added")
        lead = Lead.objects.get(tenant=self.t, email="asha@x.in")
        self.assertEqual(lead.company, "Asha Traders"); self.assertEqual(lead.source, "Referral")
        self.assertTrue(AuditLog.objects.filter(tenant=self.t, action="IMPORT").exists())

    def test_xlsx_customer_import_with_contact(self):
        f = self._xlsx([["name", "type", "industry", "city", "contact_name", "contact_email", "contact_phone"],
                        ["Sharma Retail", "company", "Retail", "Jaipur", "Nitin Sharma", "nitin@sharma.in", "9829012345"]])
        r = self.client.post("/customers/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added")
        acc = Account.objects.get(tenant=self.t, name="Sharma Retail")
        contact = Contact.objects.get(tenant=self.t, account=acc)
        self.assertEqual(contact.email, "nitin@sharma.in"); self.assertEqual(contact.phone, "9829012345")

    def test_duplicates_skipped_existing_and_in_file(self):
        Lead.objects.create(tenant=self.t, name="Old", email="dup@x.in", phone="9000000001")
        f = self._xlsx([["name", "email", "phone"],
                        ["Existing Email", "DUP@x.in", "9000000002"],
                        ["Existing Phone", "other@x.in", "+91 90000 00001"],
                        ["Fresh", "fresh@x.in", "9000000003"],
                        ["Fresh Again", "fresh@x.in", "9000000004"]])
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added"); self.assertContains(r, "3 duplicates skipped")
        self.assertEqual(Lead.objects.filter(tenant=self.t).count(), 2)

    def test_customer_duplicate_name_skipped(self):
        Account.objects.create(tenant=self.t, name="Acme")
        f = self._xlsx([["name", "city"], ["acme", "Delhi"], ["Beta", "Goa"], ["Beta", "Goa"]])
        r = self.client.post("/customers/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added"); self.assertContains(r, "2 duplicates skipped")
        self.assertEqual(Account.objects.filter(tenant=self.t).count(), 2)

    def test_bad_rows_reported_with_row_numbers(self):
        f = self._xlsx([["name", "email", "phone"],
                        ["", "noname@x.in", "9876543210"],
                        ["Bad Email", "not-an-email", "9876543211"],
                        ["Bad Phone", "bp@x.in", "call-me"],
                        ["Good", "good@x.in", "9876543212"]])
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added"); self.assertContains(r, "3 bad rows")
        self.assertContains(r, "Row 2: name is required")
        self.assertContains(r, "Row 3: invalid email")
        self.assertContains(r, "Row 4: invalid phone")
        self.assertEqual(Lead.objects.filter(tenant=self.t).count(), 1)

    def test_header_aliases_case_and_numeric_phone(self):
        f = self._xlsx([["Full Name", "Email Address", "Mobile Number", "Company Name", "Location", "Lead Source"],
                        ["  Meera Joshi  ", "MEERA@x.in", 9876501234, "Joshi Foods", "Nagpur", "referral"]])
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added")
        lead = Lead.objects.get(tenant=self.t, email="meera@x.in")
        self.assertEqual(lead.name, "Meera Joshi"); self.assertEqual(lead.phone, "9876501234")
        self.assertEqual(lead.city, "Nagpur"); self.assertEqual(lead.source, "Referral")

    def test_empty_rows_ignored_and_value_followup(self):
        from datetime import date
        f = self._xlsx([["name", "email", "follow_up", "value"],
                        ["Dated", "dated@x.in", date(2027, 1, 5), 75000],
                        [None, None, None, None],
                        ["", "", "", ""]])
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added"); self.assertContains(r, "of 1 rows")
        lead = Lead.objects.get(tenant=self.t, email="dated@x.in")
        self.assertEqual(str(lead.follow_up), "2027-01-05")
        self.assertEqual(lead.custom_fields.get("value"), "75000")

    def test_corrupt_and_wrong_extension_rejected(self):
        import io
        bad = io.BytesIO(b"this is not a spreadsheet"); bad.name = "broken.xlsx"
        r = self.client.post("/leads/import/", {"file": bad}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "could not be read")
        wrong = io.BytesIO(b"hello"); wrong.name = "notes.txt"
        r = self.client.post("/leads/import/", {"file": wrong}, follow=True)
        self.assertContains(r, "Excel (.xlsx) or CSV (.csv)")
        self.assertEqual(Lead.objects.filter(tenant=self.t).count(), 0)

    def test_missing_name_column_rejected(self):
        f = self._xlsx([["email", "phone"], ["a@x.in", "9876543210"]])
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertContains(r, "Could not find a &#x27;name&#x27; column")
        self.assertEqual(Lead.objects.filter(tenant=self.t).count(), 0)

    def test_customer_role_cannot_import(self):
        t2, cust = make_tenant_user("xlcust", role="Customer")
        self.client.force_login(cust)
        f = self._xlsx([["name", "email"], ["Nope", "nope@x.in"]])
        self.assertEqual(self.client.post("/leads/import/", {"file": f}).status_code, 403)
        self.assertEqual(self.client.get("/customers/import/").status_code, 403)
        self.assertEqual(self.client.get("/leads/import/template/").status_code, 403)
        self.assertFalse(Lead.objects.filter(email="nope@x.in").exists())

    def test_tenant_isolation_same_email_other_tenant(self):
        t2, u2 = make_tenant_user("xlother")
        Lead.objects.create(tenant=t2, name="Theirs", email="shared@x.in")
        f = self._xlsx([["name", "email"], ["Mine", "shared@x.in"]])
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added")
        self.assertTrue(Lead.objects.filter(tenant=self.t, email="shared@x.in").exists())
        self.assertEqual(Lead.objects.filter(email="shared@x.in").count(), 2)

    def test_sample_templates_download_valid_xlsx(self):
        import io
        from openpyxl import load_workbook
        for url, first_header in [("/leads/import/template/", "name"),
                                  ("/customers/import/template/", "name")]:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertIn("spreadsheetml", r["Content-Type"])
            self.assertIn("attachment", r["Content-Disposition"])
            ws = load_workbook(io.BytesIO(r.content)).active
            headers = [c.value for c in ws[1]]
            self.assertEqual(headers[0], first_header)
            self.assertIn("EXAMPLE", str(ws[2][0].value))

    def test_import_pages_render_with_template_button(self):
        r = self.client.get("/leads/import/")
        self.assertContains(r, "Download sample Excel template")
        self.assertContains(r, 'accept=".xlsx,.csv"')
        r = self.client.get("/customers/import/")
        self.assertContains(r, "Import Customers from Excel")
        self.assertContains(self.client.get("/customers/"), "Import Excel / CSV")

    def test_csv_import_still_works_with_report(self):
        import io
        f = io.BytesIO(b"name,email,phone,company\nCsv Lead,csv@x.in,9876543219,CsvCo\nCsv Lead 2,csv@x.in,9876543220,CsvCo\n")
        f.name = "leads.csv"
        r = self.client.post("/leads/import/", {"file": f}, follow=True)
        self.assertContains(r, "1 added"); self.assertContains(r, "1 duplicates skipped")
        self.assertTrue(Lead.objects.filter(tenant=self.t, email="csv@x.in").exists())

    def test_row_limit_rejected(self):
        from . import excel_import
        rows = [["name", "email"]] + [[f"L{i}", f"l{i}@x.in"] for i in range(excel_import.MAX_ROWS + 1)]
        r = self.client.post("/leads/import/", {"file": self._xlsx(rows)}, follow=True)
        self.assertContains(r, "Too many rows")
        self.assertEqual(Lead.objects.filter(tenant=self.t).count(), 0)

class InvoiceShareLinkTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user()
        self.client.force_login(self.u)
        self.acc = Account.objects.create(tenant=self.t, name="ShareCo", city="Bareilly")
        self.inv = Invoice.objects.create(tenant=self.t, account=self.acc, subtotal=Decimal("1000"),
                                          gst_pct=Decimal("18"), status="sent")

    def _create(self):
        r = self.client.post(f"/invoices/{self.inv.pk}/share/create/")
        self.assertEqual(r.status_code, 302)
        self.inv.refresh_from_db()
        return self.inv.share_token

    def test_create_and_public_view_without_login(self):
        token = self._create()
        self.assertTrue(token); self.assertGreaterEqual(len(token), 32)
        self.client.logout()
        r = self.client.get(f"/share/invoice/{token}/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.inv.number)
        self.assertContains(r, "1180")  # total incl. GST
        self.assertContains(r, "ShareCo")
        self.assertContains(r, "read-only")

    def test_unknown_token_404(self):
        self.client.logout()
        self.assertEqual(self.client.get("/share/invoice/not-a-real-token/").status_code, 404)

    def test_revoked_token_404(self):
        token = self._create()
        self.client.post(f"/invoices/{self.inv.pk}/share/revoke/")
        self.inv.refresh_from_db(); self.assertIsNone(self.inv.share_token)
        self.client.logout()
        self.assertEqual(self.client.get(f"/share/invoice/{token}/").status_code, 404)

    def test_regenerate_invalidates_old_token(self):
        old = self._create()
        self.client.post(f"/invoices/{self.inv.pk}/share/regenerate/")
        self.inv.refresh_from_db(); new = self.inv.share_token
        self.assertNotEqual(old, new)
        self.client.logout()
        self.assertEqual(self.client.get(f"/share/invoice/{old}/").status_code, 404)
        self.assertEqual(self.client.get(f"/share/invoice/{new}/").status_code, 200)

    def test_create_is_idempotent_and_audited(self):
        token = self._create()
        self.assertEqual(self._create(), token)
        self.assertTrue(AuditLog.objects.filter(action="SHARE_CREATE", object_id=str(self.inv.id)).exists())
        self.client.post(f"/invoices/{self.inv.pk}/share/revoke/")
        self.assertTrue(AuditLog.objects.filter(action="SHARE_REVOKE", object_id=str(self.inv.id)).exists())

    def test_cross_tenant_cannot_share_or_revoke(self):
        token = self._create()
        t2, u2 = make_tenant_user("other")
        c2 = Client(); c2.force_login(u2)
        self.assertEqual(c2.post(f"/invoices/{self.inv.pk}/share/create/").status_code, 404)
        self.assertEqual(c2.post(f"/invoices/{self.inv.pk}/share/revoke/").status_code, 404)
        self.assertEqual(c2.post(f"/invoices/{self.inv.pk}/share/regenerate/").status_code, 404)
        self.inv.refresh_from_db(); self.assertEqual(self.inv.share_token, token)

    def test_customer_role_403(self):
        t3, u3 = make_tenant_user("cust", role="Customer")
        # same tenant, customer role
        Membership.objects.create(user=u3, tenant=self.t, role="Customer")
        c = Client(); c.force_login(u3)
        # membership picked may be either tenant; force single membership in self.t
        Membership.objects.filter(user=u3).exclude(tenant=self.t).delete()
        self.assertEqual(c.post(f"/invoices/{self.inv.pk}/share/create/").status_code, 403)
        self.inv.refresh_from_db(); self.assertIsNone(self.inv.share_token)

    def test_unauthenticated_cannot_create_share(self):
        self.client.logout()
        r = self.client.post(f"/invoices/{self.inv.pk}/share/create/")
        self.assertEqual(r.status_code, 302)  # redirect to login
        self.inv.refresh_from_db(); self.assertIsNone(self.inv.share_token)

    def test_detail_and_list_show_share_controls(self):
        r = self.client.get(f"/invoices/{self.inv.pk}/")
        self.assertContains(r, "Create share link")
        token = self._create()
        r = self.client.get(f"/invoices/{self.inv.pk}/")
        self.assertContains(r, "Copy share link")
        self.assertContains(r, f"/share/invoice/{token}/")
        self.assertContains(self.client.get("/invoices/"), "Copy share link")
