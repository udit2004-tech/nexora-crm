"""P0 security regression tests (NX-01..NX-10, 2027-01-01).

Covers cross-tenant FK scoping (web + API), the backend role matrix,
no-membership audit log, share-token API exclusion, webhook SSRF guard,
password validators, login/register rate limiting, demo-OTP MFA flag,
demo-seed guard and production fail-safe settings.
"""
import os
import subprocess
import sys

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .forms import (CampaignForm, DealForm, DocumentForm, InvoiceForm,
                    LeaveForm, ProductForm, TaskForm)
from .models import (Account, AuditLog, Campaign, Category, Deal, Document,
                     EmailTemplate, Employee, Invoice, Lead, Membership,
                     Product, Project, SalesOrder, Task, Tenant, Warehouse,
                     Webhook)
from .security import WebhookURLError, validate_webhook_url


def make_user(tenant, username, role):
    user = User.objects.create_user(username=username, password="Pass@1234",
                                    email=f"{username}@x.in")
    Membership.objects.create(user=user, tenant=tenant, role=role)
    return user


class P0Base(TestCase):
    def setUp(self):
        cache.clear()
        self.t1 = Tenant.objects.create(name="Alpha", slug="alpha")
        self.t2 = Tenant.objects.create(name="Beta", slug="beta")
        self.admin = make_user(self.t1, "p0admin", "CompanyAdmin")
        self.other_admin = make_user(self.t2, "p0other", "CompanyAdmin")

    def tearDown(self):
        cache.clear()


class CrossTenantFKTests(P0Base):
    def test_web_form_querysets_scoped(self):
        mine = Account.objects.create(tenant=self.t1, name="Mine Co")
        theirs = Account.objects.create(tenant=self.t2, name="Theirs Co")
        their_lead = Lead.objects.create(tenant=self.t2, name="Their Lead")
        their_order = SalesOrder.objects.create(tenant=self.t2)
        their_project = Project.objects.create(tenant=self.t2, name="Their Project")
        their_task = Task.objects.create(tenant=self.t2, title="Their Task")
        their_cat = Category.objects.create(tenant=self.t2, name="Their Cat")
        their_wh = Warehouse.objects.create(tenant=self.t2, name="Their WH")
        their_tpl = EmailTemplate.objects.create(tenant=self.t2, name="Their Tpl",
                                                 subject="s", body="b")
        their_emp = Employee.objects.create(tenant=self.t2, name="Their Emp")
        deal_form = DealForm(tenant=self.t1)
        self.assertIn(mine, deal_form.fields["account"].queryset)
        self.assertNotIn(theirs, deal_form.fields["account"].queryset)
        self.assertNotIn(their_lead, deal_form.fields["lead"].queryset)
        self.assertNotIn(their_order, InvoiceForm(tenant=self.t1).fields["order"].queryset)
        self.assertNotIn(theirs, InvoiceForm(tenant=self.t1).fields["account"].queryset)
        task_form = TaskForm(tenant=self.t1)
        self.assertNotIn(their_project, task_form.fields["project"].queryset)
        self.assertNotIn(their_task, task_form.fields["parent"].queryset)
        product_form = ProductForm(tenant=self.t1)
        self.assertNotIn(their_cat, product_form.fields["category"].queryset)
        self.assertNotIn(their_wh, product_form.fields["warehouse"].queryset)
        self.assertNotIn(their_tpl, CampaignForm(tenant=self.t1).fields["template"].queryset)
        self.assertNotIn(their_emp, LeaveForm(tenant=self.t1).fields["employee"].queryset)
        self.assertNotIn(their_lead, DocumentForm(tenant=self.t1).fields["related_lead"].queryset)
        # No tenant -> fail closed (empty querysets).
        self.assertEqual(DealForm().fields["account"].queryset.count(), 0)

    def test_web_crafted_post_cannot_link_other_tenant(self):
        theirs = Account.objects.create(tenant=self.t2, name="Theirs Co")
        self.client.force_login(self.admin)
        response = self.client.get("/deals/new/")
        self.assertNotContains(response, "Theirs Co")
        response = self.client.post("/deals/new/", {
            "title": "Crafted", "account": theirs.pk, "stage": "prospecting",
            "value": "1000", "probability": "10", "territory": ""})
        self.assertEqual(response.status_code, 200)  # form re-rendered with error
        self.assertFalse(Deal.objects.filter(title="Crafted").exists())

    def test_api_crafted_write_cannot_link_other_tenant(self):
        theirs = Account.objects.create(tenant=self.t2, name="Theirs Co")
        their_order = SalesOrder.objects.create(tenant=self.t2)
        client = APIClient()
        client.force_authenticate(user=self.admin)
        r = client.post("/api/v1/deals/", {"title": "X", "account": theirs.pk,
                                           "stage": "prospecting", "value": "10"})
        self.assertEqual(r.status_code, 400)
        r = client.post("/api/v1/contacts/", {"name": "X", "account": theirs.pk})
        self.assertEqual(r.status_code, 400)
        r = client.post("/api/v1/invoices/", {"account": theirs.pk, "subtotal": "100"})
        self.assertEqual(r.status_code, 400)
        mine = Account.objects.create(tenant=self.t1, name="Mine Co")
        r = client.post("/api/v1/invoices/", {"account": mine.pk,
                                              "order": their_order.pk, "subtotal": "100"})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Deal.objects.filter(title="X").exists())


class ShareTokenApiTests(P0Base):
    def test_share_token_not_exposed_or_writable_via_api(self):
        inv = Invoice.objects.create(tenant=self.t1, subtotal=1000,
                                     share_token="secret-token-value-123")
        client = APIClient()
        client.force_authenticate(user=self.admin)
        r = client.get(f"/api/v1/invoices/{inv.pk}/")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("share_token", r.json())
        self.assertNotIn("secret-token-value-123", r.content.decode())
        r = client.get("/api/v1/invoices/")
        self.assertNotIn("secret-token-value-123", r.content.decode())
        r = client.patch(f"/api/v1/invoices/{inv.pk}/",
                         {"share_token": "attacker-set"}, format="json")
        inv.refresh_from_db()
        self.assertEqual(inv.share_token, "secret-token-value-123")
        r = client.post("/api/v1/invoices/", {"subtotal": "500",
                                              "share_token": "attacker-set"})
        self.assertEqual(r.status_code, 201)
        created = Invoice.objects.get(pk=r.json()["id"])
        self.assertFalse(created.share_token)


class RoleMatrixWebTests(P0Base):
    def setUp(self):
        super().setUp()
        self.users = {role: make_user(self.t1, f"web{role.lower()}", role)
                      for role in ("Manager", "Sales", "Support", "Employee", "Customer")}
        Account.objects.create(tenant=self.t1, name="Portal Co",
                               owner_user=self.users["Customer"])

    def assert_status(self, role, url, expected):
        self.client.force_login(self.users[role])
        self.assertEqual(self.client.get(url).status_code, expected, f"{role} {url}")

    def test_customer_confined_to_portal(self):
        for url in ("/leads/", "/deals/", "/invoices/", "/finance/", "/hr/",
                    "/audit/", "/settings/", "/saas/", "/workflows/", "/campaigns/"):
            self.assert_status("Customer", url, 403)
        self.assert_status("Customer", "/portal/", 200)
        self.client.force_login(self.users["Customer"])
        r = self.client.get("/dashboard/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/portal/", r["Location"])

    def test_employee_limited(self):
        for url in ("/leads/", "/deals/", "/finance/", "/hr/", "/invoices/"):
            self.assert_status("Employee", url, 403)
        for url in ("/tasks/", "/tickets/", "/knowledge/", "/dashboard/"):
            self.assert_status("Employee", url, 200)

    def test_sales_scope(self):
        for url in ("/leads/", "/deals/", "/invoices/", "/quotations/", "/customers/"):
            self.assert_status("Sales", url, 200)
        for url in ("/finance/", "/hr/", "/audit/", "/settings/", "/saas/",
                    "/invoices/new/", "/campaigns/new/"):
            self.assert_status("Sales", url, 403)

    def test_support_scope(self):
        for url in ("/tickets/", "/customers/", "/knowledge/"):
            self.assert_status("Support", url, 200)
        for url in ("/leads/", "/deals/", "/finance/", "/hr/", "/campaigns/"):
            self.assert_status("Support", url, 403)

    def test_manager_and_admin_scope(self):
        for url in ("/finance/", "/hr/", "/audit/", "/leads/", "/invoices/new/"):
            self.assert_status("Manager", url, 200)
        for url in ("/saas/", "/settings/"):
            self.assert_status("Manager", url, 403)
        self.client.force_login(self.admin)
        for url in ("/saas/", "/settings/", "/finance/", "/hr/", "/audit/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class RoleMatrixApiTests(P0Base):
    def setUp(self):
        super().setUp()
        self.users = {role: make_user(self.t1, f"api{role.lower()}", role)
                      for role in ("Manager", "Sales", "Support", "Employee", "Customer")}

    def api(self, role):
        client = APIClient()
        client.force_authenticate(user=self.users[role])
        return client

    def test_customer_api_default_deny(self):
        client = self.api("Customer")
        for url in ("/api/v1/leads/", "/api/v1/invoices/", "/api/v1/tickets/",
                    "/api/v1/customers/", "/api/v1/deals/"):
            self.assertEqual(client.get(url).status_code, 403, url)
        self.assertEqual(client.post("/api/v1/leads/", {"name": "X"}).status_code, 403)
        self.assertEqual(client.post("/api/v1/ai-agent/", {"message": "pipeline"},
                                     format="json").status_code, 403)

    def test_employee_sales_support_api(self):
        self.assertEqual(self.api("Employee").get("/api/v1/leads/").status_code, 403)
        self.assertEqual(self.api("Employee").get("/api/v1/invoices/").status_code, 403)
        self.assertEqual(self.api("Employee").post(
            "/api/v1/tasks/", {"title": "Emp task", "status": "todo"}).status_code, 201)
        sales = self.api("Sales")
        self.assertEqual(sales.post("/api/v1/leads/", {"name": "Sales Lead"}).status_code, 201)
        self.assertEqual(sales.get("/api/v1/invoices/").status_code, 200)
        self.assertEqual(sales.post("/api/v1/invoices/", {"subtotal": "10"}).status_code, 403)
        self.assertEqual(sales.post("/api/v1/campaigns/", {"name": "C"}).status_code, 403)
        support = self.api("Support")
        self.assertEqual(support.get("/api/v1/leads/").status_code, 403)
        self.assertEqual(support.post("/api/v1/tickets/",
                                      {"title": "Help", "status": "open"}).status_code, 201)

    def test_manager_admin_api_and_delete_gate(self):
        lead = Lead.objects.create(tenant=self.t1, name="Delete Me")
        self.assertEqual(self.api("Sales").delete(f"/api/v1/leads/{lead.pk}/").status_code, 403)
        self.assertTrue(Lead.objects.filter(pk=lead.pk).exists())
        self.assertEqual(self.api("Manager").post(
            "/api/v1/invoices/", {"subtotal": "10"}).status_code, 201)
        self.assertEqual(self.api("Manager").delete(f"/api/v1/leads/{lead.pk}/").status_code, 204)
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        self.assertEqual(admin_client.post("/api/v1/campaigns/", {"name": "Admin C"}).status_code, 201)


class NoMembershipTests(P0Base):
    def test_no_membership_sees_no_audit_logs_or_modules(self):
        AuditLog.objects.create(tenant=self.t2, action="CREATE", model="Lead",
                                detail="beta-secret-detail")
        outsider = User.objects.create_user(username="outsider", password="Pass@1234")
        self.client.force_login(outsider)
        r = self.client.get("/audit/")
        self.assertEqual(r.status_code, 403)
        self.assertNotContains(r, "beta-secret-detail", status_code=403)
        self.assertEqual(self.client.get("/leads/").status_code, 403)
        self.assertEqual(self.client.get("/profile/").status_code, 200)
        client = APIClient()
        client.force_authenticate(user=outsider)
        self.assertEqual(client.get("/api/v1/leads/").status_code, 403)


class WebhookGuardTests(P0Base):
    def test_validate_blocks_private_metadata_and_bad_urls(self):
        for url in ("https://127.0.0.1/hook", "https://10.0.0.5/hook",
                    "https://192.168.1.1/hook", "https://169.254.169.254/latest/meta-data/",
                    "https://[::1]/hook", "https://localhost/hook",
                    "http://8.8.8.8/hook", "https://user:pass@8.8.8.8/hook",
                    "https://8.8.8.8:8443/hook", "ftp://8.8.8.8/hook",
                    "https://service.internal/hook", "not-a-url"):
            with self.assertRaises(WebhookURLError, msg=url):
                validate_webhook_url(url)
        validate_webhook_url("https://8.8.8.8/hook")  # public literal passes

    def test_webhook_admin_only_and_create_validates(self):
        sales = make_user(self.t1, "whsales", "Sales")
        self.client.force_login(sales)
        r = self.client.post("/webhooks/new/", {"url": "https://8.8.8.8/hook"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Webhook.objects.exists())
        self.client.force_login(self.admin)
        self.client.post("/webhooks/new/", {"url": "https://169.254.169.254/hook"})
        self.assertFalse(Webhook.objects.exists())
        self.client.post("/webhooks/new/", {"url": "https://8.8.8.8/hook",
                                            "event": "lead_created"})
        self.assertTrue(Webhook.objects.filter(url="https://8.8.8.8/hook").exists())

    def test_ping_revalidates_and_blocks_private(self):
        wh = Webhook.objects.create(tenant=self.t1, url="https://127.0.0.1/hook")
        self.client.force_login(self.admin)
        r = self.client.post(f"/webhooks/{wh.pk}/ping/", follow=True)
        self.assertContains(r, "blocked")
        wh.refresh_from_db()
        self.assertEqual(wh.last_status, 0)


class AuthHardeningTests(P0Base):
    def test_weak_passwords_rejected_on_register(self):
        for weak in ("password", "12345678", "short"):
            r = self.client.post("/register/", {
                "username": f"weak{weak}", "email": "w@x.in", "first_name": "W",
                "last_name": "K", "password": weak, "company": "WeakCo"})
            self.assertEqual(r.status_code, 200, weak)
            self.assertFalse(User.objects.filter(username=f"weak{weak}").exists())

    @override_settings(RATE_LIMITS={"login": (3, 300), "register": (2, 3600),
                                    "capture": (20, 3600)})
    def test_login_and_register_rate_limits(self):
        make_user(self.t1, "ratelimited", "Sales")
        for _ in range(3):
            r = self.client.post("/login/", {"username": "ratelimited",
                                             "password": "wrong-password"})
            self.assertEqual(r.status_code, 200)
        r = self.client.post("/login/", {"username": "ratelimited",
                                         "password": "Pass@1234"})
        self.assertEqual(r.status_code, 429)
        cache.clear()
        for i in range(2):
            self.client.post("/register/", {
                "username": f"reg{i}", "email": f"r{i}@x.in", "first_name": "R",
                "last_name": "G", "password": "StrongPass@1", "company": f"RegCo{i}"})
            self.client.logout()
        r = self.client.post("/register/", {
            "username": "reg3", "email": "r3@x.in", "first_name": "R",
            "last_name": "G", "password": "StrongPass@1", "company": "RegCo3"})
        self.assertEqual(r.status_code, 429)

    def test_demo_otp_never_sets_mfa(self):
        membership = Membership.objects.get(user=self.admin)
        self.assertFalse(membership.mfa_enabled)
        self.assertEqual(self.client.get("/otp/").status_code, 302)  # login required
        self.client.force_login(self.admin)
        r = self.client.get("/otp/")
        code = r.context["code"]
        self.client.post("/otp/", {"code": code})
        membership.refresh_from_db()
        self.assertFalse(membership.mfa_enabled)


class DemoAndSettingsTests(P0Base):
    def test_landing_and_login_have_no_demo_credentials(self):
        for url in ("/", "/login/"):
            r = self.client.get(url)
            self.assertNotContains(r, "Admin@123")
            self.assertNotContains(r, "seed_demo")

    @override_settings(DEBUG=False)
    def test_seed_demo_refuses_in_production(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo", verbosity=0)

    def test_csp_header_present(self):
        r = self.client.get("/")
        self.assertIn("Content-Security-Policy", r.headers)
        self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])
        r = self.client.get(f"/capture/{self.t1.slug}/")
        self.assertIn("frame-ancestors *", r.headers["Content-Security-Policy"])

    def test_production_settings_fail_closed(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("SECRET_KEY", "ALLOWED_HOSTS", "DEBUG")}
        env["DEBUG"] = "False"
        proc = subprocess.run(
            [sys.executable, "manage.py", "check"], capture_output=True,
            text=True, env=env, timeout=60,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("SECRET_KEY", proc.stderr + proc.stdout)
