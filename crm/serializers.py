"""API serializers — explicit fields only, tenant-scoped relations.

NX-01/NX-08: no fields="__all__" (which exposed e.g. Invoice.share_token
for read/write), and every FK queryset is scoped to the request tenant so
the API can neither list nor link another workspace's records.
"""
from django.contrib.auth.models import User
from rest_framework import serializers

from .models import (Account, Campaign, Contact, Deal, Invoice, Lead,
                     Membership, Product, SalesOrder, Task, Ticket)

READ_ONLY = ("id", "tenant", "created_at", "updated_at")


class TenantScopedSerializer(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = self._request_tenant()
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

    def _request_tenant(self):
        request = self.context.get("request")
        if request is None:
            return None
        tenant = getattr(request, "tenant", None)
        if tenant is not None:
            return tenant
        membership = Membership.objects.filter(user=request.user).select_related("tenant").first()
        return membership.tenant if membership else None

    def validate(self, data):
        tenant = self._request_tenant()
        if tenant is not None:
            for name, value in data.items():
                value_tenant = getattr(value, "tenant_id", None)
                if value_tenant is not None and value_tenant != tenant.pk:
                    raise serializers.ValidationError(
                        {name: "Related record belongs to another workspace."})
        return data


class LeadSerializer(TenantScopedSerializer):
    class Meta:
        model = Lead
        fields = ["id", "tenant", "name", "email", "phone", "company", "source",
                  "status", "score", "city", "assigned_to", "follow_up", "notes",
                  "custom_fields", "created_at", "updated_at"]
        read_only_fields = READ_ONLY

    def validate(self, data):
        data = super().validate(data)
        tenant = self._request_tenant()
        if tenant is None:
            return data
        email, phone = data.get("email"), data.get("phone")
        qs = Lead.objects.filter(tenant=tenant)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if email and qs.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                {"email": "A lead with this email already exists in this tenant."})
        if phone and qs.filter(phone=phone).exists():
            raise serializers.ValidationError(
                {"phone": "A lead with this phone already exists in this tenant."})
        return data


class AccountSerializer(TenantScopedSerializer):
    class Meta:
        model = Account
        fields = ["id", "tenant", "name", "type", "industry", "city", "tags",
                  "segment", "owner_user", "created_at", "updated_at"]
        read_only_fields = READ_ONLY


class ContactSerializer(TenantScopedSerializer):
    class Meta:
        model = Contact
        fields = ["id", "tenant", "account", "name", "email", "phone", "role",
                  "created_at", "updated_at"]
        read_only_fields = READ_ONLY


class DealSerializer(TenantScopedSerializer):
    class Meta:
        model = Deal
        fields = ["id", "tenant", "title", "account", "lead", "stage", "value",
                  "probability", "expected_close", "territory", "owner",
                  "created_at", "updated_at"]
        read_only_fields = READ_ONLY


class ProductSerializer(TenantScopedSerializer):
    class Meta:
        model = Product
        fields = ["id", "tenant", "name", "sku", "category", "price", "stock",
                  "warehouse", "description", "created_at", "updated_at"]
        read_only_fields = READ_ONLY


class SalesOrderSerializer(TenantScopedSerializer):
    class Meta:
        model = SalesOrder
        fields = ["id", "tenant", "number", "account", "deal", "status", "total",
                  "created_at", "updated_at"]
        read_only_fields = READ_ONLY + ("number",)


class InvoiceSerializer(TenantScopedSerializer):
    total = serializers.SerializerMethodField()
    outstanding = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        # share_token deliberately absent: managed only through the
        # audited web share-link actions, never via the API (NX-08).
        fields = ["id", "tenant", "number", "account", "order", "subtotal",
                  "gst_pct", "status", "due_date", "total", "outstanding",
                  "created_at", "updated_at"]
        read_only_fields = READ_ONLY + ("number",)

    def get_total(self, obj):
        return str(obj.total())

    def get_outstanding(self, obj):
        return str(obj.outstanding())


class TaskSerializer(TenantScopedSerializer):
    class Meta:
        model = Task
        fields = ["id", "tenant", "title", "project", "parent", "status",
                  "priority", "assigned_to", "due_date", "created_at", "updated_at"]
        read_only_fields = READ_ONLY


class TicketSerializer(TenantScopedSerializer):
    class Meta:
        model = Ticket
        fields = ["id", "tenant", "title", "account", "status", "priority",
                  "sla_due", "assigned_to", "description", "created_at", "updated_at"]
        read_only_fields = READ_ONLY


class CampaignSerializer(TenantScopedSerializer):
    class Meta:
        model = Campaign
        fields = ["id", "tenant", "name", "template", "audience", "status",
                  "sent_count", "created_at", "updated_at"]
        read_only_fields = READ_ONLY + ("sent_count",)
