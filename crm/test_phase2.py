"""Phase 2 tests — money, GET mutations, campaign honesty, CSV, uploads, workflows."""
from decimal import Decimal
from django.test import TestCase, Client
from django.contrib.auth.models import User
from rest_framework.test import APIClient
from .models import *
from .tests import make_tenant_user
from .utils import run_workflows

class MoneyTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user("m1"); self.client.force_login(self.u)
        self.inv = Invoice.objects.create(tenant=self.t, subtotal=Decimal("1000"), gst_pct=Decimal("18"), status="sent")
    def test_outstanding_includes_credit_notes(self):
        Payment.objects.create(tenant=self.t, invoice=self.inv, amount=Decimal("500"))
        CreditNote.objects.create(tenant=self.t, invoice=self.inv, amount=Decimal("200"))
        self.assertEqual(self.inv.outstanding(), Decimal("480"))  # 1180-500-200
    def test_payment_capped_at_outstanding(self):
        r = self.client.post(f"/invoices/{self.inv.pk}/", {"pay": "1", "amount": "99999"})
        self.assertEqual(Payment.objects.count(), 0)
        self.assertContains(r, "exceeds outstanding")
    def test_negative_payment_rejected(self):
        r = self.client.post(f"/invoices/{self.inv.pk}/", {"pay": "1", "amount": "-5"})
        self.assertEqual(Payment.objects.count(), 0)
    def test_full_payment_marks_paid_and_credit_recomputes(self):
        self.client.post(f"/invoices/{self.inv.pk}/", {"pay": "1", "amount": "1180"})
        self.inv.refresh_from_db(); self.assertEqual(self.inv.status, "paid")
        # credit after paid would exceed outstanding (0) -> rejected
        r = self.client.post(f"/invoices/{self.inv.pk}/", {"credit": "1", "amount": "10"})
        self.assertEqual(CreditNote.objects.count(), 0)
    def test_gst_pct_bounded(self):
        inv = Invoice(tenant=self.t, subtotal=Decimal("100"), gst_pct=Decimal("150"))
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError): inv.full_clean()

class GetMutationTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user("g1"); self.client.force_login(self.u)
    def test_logout_get_is_405(self):
        self.assertEqual(self.client.get("/logout/").status_code, 405)
    def test_lead_convert_get_is_405_and_no_duplicate(self):
        lead = Lead.objects.create(tenant=self.t, name="C", company="Co")
        self.assertEqual(self.client.get(f"/leads/{lead.pk}/convert/").status_code, 405)
        self.client.post(f"/leads/{lead.pk}/convert/")
        self.client.post(f"/leads/{lead.pk}/convert/")
        self.assertEqual(Deal.objects.filter(lead=lead).count(), 1)
        self.assertEqual(Deal.objects.get(lead=lead).value, Decimal("0"))

class CampaignHonestyTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user("c1"); self.client.force_login(self.u)
    def test_console_campaign_does_not_claim_delivery(self):
        from django.test import override_settings
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend"):
            return self._run_console_campaign()
    def _run_console_campaign(self):
        Lead.objects.create(tenant=self.t, name="L", email="l@x.in")
        tpl = EmailTemplate.objects.create(tenant=self.t, name="T", subject="S", body="B")
        camp = Campaign.objects.create(tenant=self.t, name="C", template=tpl, audience="all_leads")
        r = self.client.post(f"/campaigns/{camp.pk}/send/")
        camp.refresh_from_db()
        self.assertEqual(camp.sent_count, 0)
        self.assertIn("not delivered", str(list(r.wsgi_request._messages)[0]).lower())
        log = CommunicationLog.objects.get()
        self.assertIn("not delivered", log.status)

class CsvAndUploadTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user("x1"); self.client.force_login(self.u)
    def test_csv_formula_neutralised(self):
        Lead.objects.create(tenant=self.t, name="=cmd|' /C calc'!A0", email="e@x.in")
        r = self.client.get("/leads/export/")
        self.assertNotIn(b"\n=cmd", r.content)
        self.assertIn(b"'=cmd", r.content)
    def test_document_exe_rejected(self):
        import io
        f = io.BytesIO(b"MZ"); f.name = "bad.exe"
        r = self.client.post("/documents/", {"title": "Bad", "file": f})
        self.assertEqual(Document.objects.count(), 0)
    def test_api_key_does_not_authenticate(self):
        raw, h = APIKey.make_key()
        APIKey.objects.create(tenant=self.t, name="k", key_hash=h, prefix=raw[:10])
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Token {raw}")
        self.assertIn(c.get("/api/v1/leads/").status_code, (401, 403))

class WorkflowTests(TestCase):
    def test_assign_lead_assigns_manager(self):
        t, u = make_tenant_user("w1")
        mgr = User.objects.create_user(username="mgr", password="x")
        Membership.objects.create(user=mgr, tenant=t, role="Manager")
        lead = Lead.objects.create(tenant=t, name="L")
        WorkflowRule.objects.create(tenant=t, name="R", trigger="lead_created", action="assign_lead", active=True)
        taken = run_workflows(t, "lead_created", lead)
        self.assertIn("assign_lead", taken)
        lead.refresh_from_db(); self.assertEqual(lead.assigned_to, mgr)

class HonestyLabelTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user("h1"); self.client.force_login(self.u)
    def test_integrations_no_connected_claim(self):
        r = self.client.get("/integrations/")
        self.assertContains(r, "NOT_CONNECTED")
        self.assertNotContains(r, "KEY SET")
    def test_scheduled_report_message_honest(self):
        r = self.client.post("/reports/", {"schedule": "1", "name": "R", "report_type": "revenue", "frequency": "weekly", "email_to": "a@x.in"}, follow=True)
        msgs = [str(m) for m in r.context["messages"]]
        self.assertTrue(any("not implemented" in m for m in msgs))

class Phase2FollowUpTests(TestCase):
    def setUp(self):
        self.t, self.u = make_tenant_user("f1"); self.client.force_login(self.u)
    def test_cancelled_invoice_rejects_payment(self):
        inv = Invoice.objects.create(tenant=self.t, subtotal=Decimal("100"), gst_pct=Decimal("18"), status="cancelled")
        self.client.post(f"/invoices/{inv.pk}/", {"pay": "1", "amount": "10"})
        self.assertEqual(Payment.objects.count(), 0)
    def test_gst_rounding(self):
        inv = Invoice.objects.create(tenant=self.t, subtotal=Decimal("333.33"), gst_pct=Decimal("18"))
        self.assertEqual(inv.gst_amount(), Decimal("60.00")); self.assertEqual(inv.total(), Decimal("393.33"))
    def test_campaign_resend_blocked_and_dedupe(self):
        Lead.objects.create(tenant=self.t, name="A", email="dup@x.in")
        Lead.objects.create(tenant=self.t, name="B", email="DUP@x.in")
        tpl = EmailTemplate.objects.create(tenant=self.t, name="T", subject="S", body="B")
        camp = Campaign.objects.create(tenant=self.t, name="C", template=tpl, audience="all_leads")
        self.client.post(f"/campaigns/{camp.pk}/send/")
        camp.refresh_from_db(); self.assertEqual(camp.sent_count, 1)
        self.client.post(f"/campaigns/{camp.pk}/send/")
        self.assertEqual(CommunicationLog.objects.count(), 1)
    def test_campaign_bad_audience_rejected(self):
        tpl = EmailTemplate.objects.create(tenant=self.t, name="T", subject="S", body="B")
        camp = Campaign.objects.create(tenant=self.t, name="C", template=tpl, audience="all_customer")
        self.client.post(f"/campaigns/{camp.pk}/send/")
        self.assertEqual(CommunicationLog.objects.count(), 0)
    def test_document_download_tenant_scoped(self):
        import io
        f = io.BytesIO(b"hello"); f.name = "a.txt"
        self.client.post("/documents/", {"title": "Doc", "file": f})
        d = Document.objects.get()
        self.assertEqual(self.client.get(f"/documents/{d.pk}/download/").status_code, 200)
        t2, u2 = make_tenant_user("f2"); self.client.force_login(u2)
        self.assertEqual(self.client.get(f"/documents/{d.pk}/download/").status_code, 404)
    def test_documents_list_get_works(self):
        self.assertEqual(self.client.get("/documents/").status_code, 200)
