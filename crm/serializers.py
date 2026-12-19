from rest_framework import serializers
from .models import *

class LeadSerializer(serializers.ModelSerializer):
    class Meta: model = Lead; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
    def validate(self, data):
        # Duplicate detection also enforced at API level
        tenant = getattr(self.context["request"], "tenant", None) or Membership.objects.filter(user=self.context["request"].user).select_related("tenant").first().tenant
        email = data.get("email"); phone = data.get("phone")
        qs = Lead.objects.filter(tenant=tenant)
        if self.instance: qs = qs.exclude(pk=self.instance.pk)
        if email and qs.filter(email__iexact=email).exists():
            raise serializers.ValidationError({"email": "A lead with this email already exists in this tenant."})
        if phone and qs.filter(phone=phone).exists():
            raise serializers.ValidationError({"phone": "A lead with this phone already exists in this tenant."})
        return data

class AccountSerializer(serializers.ModelSerializer):
    class Meta: model = Account; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
class ContactSerializer(serializers.ModelSerializer):
    class Meta: model = Contact; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
class DealSerializer(serializers.ModelSerializer):
    class Meta: model = Deal; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
class ProductSerializer(serializers.ModelSerializer):
    class Meta: model = Product; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
class SalesOrderSerializer(serializers.ModelSerializer):
    class Meta: model = SalesOrder; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
class InvoiceSerializer(serializers.ModelSerializer):
    total = serializers.SerializerMethodField(); outstanding = serializers.SerializerMethodField()
    class Meta: model = Invoice; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
    def get_total(self, o): return str(o.total())
    def get_outstanding(self, o): return str(o.outstanding())
class TaskSerializer(serializers.ModelSerializer):
    class Meta: model = Task; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
class TicketSerializer(serializers.ModelSerializer):
    class Meta: model = Ticket; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
class CampaignSerializer(serializers.ModelSerializer):
    class Meta: model = Campaign; fields = "__all__"; extra_kwargs={"tenant":{"read_only":True}}
