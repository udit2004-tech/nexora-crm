"""Seed DEMO data — local development only (NX-05).

Refuses to run unless DEBUG is on or NEXORA_ALLOW_DEMO_SEED=true is set
explicitly. Demo passwords come from DEMO_<USER>_PASSWORD env vars or are
generated randomly and printed once in this local command output; no
known demo password is baked into the code any more.
"""
import os
import secrets

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import User
from django.utils import timezone
from decimal import Decimal
from datetime import timedelta
from crm.models import *

class Command(BaseCommand):
    help = "Seed Nexora Demo tenant + users + DEMO data"
    def handle(self, *args, **o):
        if not settings.DEBUG and os.environ.get("NEXORA_ALLOW_DEMO_SEED", "").lower() != "true":
            raise CommandError(
                "seed_demo is local-only: set DEBUG=True or "
                "NEXORA_ALLOW_DEMO_SEED=true explicitly to run it.")
        generated = {}
        tenant, _ = Tenant.objects.get_or_create(name="Nexora Demo", slug="nexora-demo", defaults={"plan": "Pro"})
        users = {}
        for uname, email, role in [
            ("admin", "admin@nexora.in", "CompanyAdmin"),
            ("manager", "manager@nexora.in", "Manager"),
            ("sales", "sales@nexora.in", "Sales"),
            ("support", "support@nexora.in", "Support")]:
            u, created = User.objects.get_or_create(username=uname, defaults={"email": email, "first_name": uname.title()})
            if created:
                pw = os.environ.get(f"DEMO_{uname.upper()}_PASSWORD") or secrets.token_urlsafe(12)
                generated[uname] = pw
                u.set_password(pw); u.save()
            Profile.objects.get_or_create(user=u)
            Membership.objects.get_or_create(user=u, tenant=tenant, defaults={"role": role})
            users[uname] = u
        dept, _ = Department.objects.get_or_create(tenant=tenant, name="DEMO Sales")
        branch, _ = Branch.objects.get_or_create(tenant=tenant, name="DEMO Mumbai HQ", defaults={"city": "Mumbai"})
        cat, _ = Category.objects.get_or_create(tenant=tenant, name="DEMO Software")
        wh, _ = Warehouse.objects.get_or_create(tenant=tenant, name="DEMO Warehouse")
        if Lead.objects.filter(tenant=tenant).exists():
            self.stdout.write("Demo data already present — skipping reseed.")
            for uname, pw in generated.items():
                self.stdout.write(f"  demo login {uname} / {pw}  (shown once — store it safely)")
            return
        for name, email, city, src, status in [
            ("DEMO Aarav Sharma", "aarav@demo.in", "Mumbai", "Website", "qualified"),
            ("DEMO Priya Nair", "priya@demo.in", "Delhi", "Referral", "contacted"),
            ("DEMO Rohan Gupta", "rohan@demo.in", "Mumbai", "Event", "new"),
            ("DEMO Sneha Iyer", "sneha@demo.in", "Bengaluru", "Social Media", "converted"),
            ("DEMO Vikram Rao", "vikram@demo.in", "Pune", "Cold Call", "lost")]:
            Lead.objects.create(tenant=tenant, name=name, email=email, phone="9876500000", company=name.split()[-1] + " Enterprises",
                city=city, source=src, status=status, follow_up=timezone.now().date() + timedelta(days=3), notes="DEMO lead")
        acc, _ = Account.objects.get_or_create(tenant=tenant, name="DEMO Acme Corp", defaults={"type": "company", "industry": "Retail", "city": "Mumbai", "tags": "demo,vip", "segment": "Enterprise"})
        Contact.objects.get_or_create(tenant=tenant, account=acc, name="DEMO Ananya Acme", defaults={"email": "ananya@acme.demo", "phone": "9876500001", "role": "CTO"})
        p1 = Product.objects.create(tenant=tenant, name="DEMO Nexora Pro Licence", sku="NX-PRO-001", category=cat, price=49999, stock=100, warehouse=wh)
        Product.objects.create(tenant=tenant, name="DEMO Onboarding Pack", sku="NX-ONB-001", category=cat, price=9999, stock=50, warehouse=wh)
        d1 = Deal.objects.create(tenant=tenant, title="DEMO Acme — Annual Licence", account=acc, stage="negotiation", value=250000, probability=75, expected_close=timezone.now().date() + timedelta(days=15), territory="West", owner=users["sales"])
        Deal.objects.create(tenant=tenant, title="DEMO Beta Corp — Pilot", account=acc, stage="closed_won", value=120000, probability=100, owner=users["sales"])
        Deal.objects.create(tenant=tenant, title="DEMO Gamma — Proposal", account=acc, stage="proposal", value=80000, probability=50, owner=users["sales"])
        q = Quotation.objects.create(tenant=tenant, account=acc, deal=d1, status="sent", discount_pct=5, gst_pct=18)
        QuotationItem.objects.create(quotation=q, product=p1, qty=2, unit_price=p1.price)
        so = SalesOrder.objects.create(tenant=tenant, account=acc, deal=d1, status="confirmed", total=120000)
        inv = Invoice.objects.create(tenant=tenant, account=acc, order=so, subtotal=100000, gst_pct=18, status="sent", due_date=timezone.now().date() + timedelta(days=30))
        Payment.objects.create(tenant=tenant, invoice=inv, amount=50000, method="UPI", reference="DEMO-UPI-001")
        Expense.objects.create(tenant=tenant, title="DEMO Travel — Mumbai", amount=4500, category="Travel")
        Task.objects.create(tenant=tenant, title="DEMO Call Acme CTO", status="todo", priority="High", assigned_to=users["sales"], due_date=timezone.now().date() + timedelta(days=1))
        Task.objects.create(tenant=tenant, title="DEMO Send proposal to Gamma", status="in_progress", priority="Medium", assigned_to=users["sales"], due_date=timezone.now().date() + timedelta(days=2))
        Project.objects.create(tenant=tenant, name="DEMO Acme Rollout", description="DEMO project")
        Ticket.objects.create(tenant=tenant, title="DEMO Login issue", account=acc, priority="high", sla_due=timezone.now() + timedelta(hours=24), assigned_to=users["support"], description="DEMO ticket")
        KnowledgeArticle.objects.create(tenant=tenant, title="DEMO How to reset password", body="DEMO article body.", category="Getting Started")
        EmailTemplate.objects.create(tenant=tenant, name="DEMO Welcome", subject="Welcome to Nexora", body="Hi {{name}}, welcome!")
        Campaign.objects.create(tenant=tenant, name="DEMO November Newsletter", audience="all_leads")
        WorkflowRule.objects.create(tenant=tenant, name="DEMO Auto follow-up task", trigger="lead_created", action="create_task")
        emp = Employee.objects.create(tenant=tenant, user=users["sales"], name="DEMO Sales Rep", designation="Sales Executive", department=dept, salary=60000)
        Attendance.objects.create(tenant=tenant, employee=emp, check_in=timezone.now().time())
        SubscriptionPlan.objects.get_or_create(name="Pro", defaults={"price": 1999, "max_users": 25, "max_leads": 10000})
        plan = SubscriptionPlan.objects.get(name="Pro")
        Subscription.objects.get_or_create(tenant=tenant, defaults={"plan": plan, "renews_on": timezone.now().date() + timedelta(days=30)})
        FeatureFlag.objects.get_or_create(tenant=tenant, key="ai_hub", defaults={"enabled": True})
        self.stdout.write(self.style.SUCCESS("Seeded Nexora Demo (local only)."))
        for uname, pw in generated.items():
            self.stdout.write(f"  demo login {uname} / {pw}  (shown once — store it safely)")
