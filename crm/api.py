"""DRF v1 API — tenant-scoped, token/session auth, paginated, filtered."""
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from .models import *
from .serializers import *
from .utils import audit

@api_view(["GET", "POST"])
@permission_classes([permissions.IsAuthenticated])
def ai_agent_api(request):
    """Nexora AI agent over the API: POST {"message": "..."} -> reply + created records.
    GET -> recent agent messages in this tenant for this user (tenant-isolated)."""
    from .agent import run_agent, llm_available
    t = getattr(request, "tenant", None)
    if not t:
        m = Membership.objects.filter(user=request.user).select_related("tenant").first()
        t = m.tenant if m else None
    if not t:
        return Response({"detail": "No workspace."}, status=status.HTTP_400_BAD_REQUEST)
    if request.method == "GET":
        conv = AgentConversation.objects.filter(tenant=t, user=request.user).order_by("-created_at").first()
        msgs = conv.messages.all().order_by("-created_at")[:20] if conv else []
        return Response({"llm_configured": llm_available(),
                         "messages": [{"role": m.role, "text": m.text, "at": str(m.created_at)} for m in reversed(msgs)]})
    message = (request.data.get("message") or "").strip()
    if not message:
        return Response({"detail": "message is required."}, status=status.HTTP_400_BAD_REQUEST)
    conv = AgentConversation.objects.filter(tenant=t, user=request.user).order_by("-created_at").first()
    if not conv:
        conv = AgentConversation.objects.create(tenant=t, user=request.user, title="Nexora AI chat (API)")
    AgentMessage.objects.create(conversation=conv, role="user", text=message)
    reply, created = run_agent(t, request.user, message, conv)
    AgentMessage.objects.create(conversation=conv, role="agent", text=reply)
    return Response({"reply": reply, "created": created, "llm_configured": llm_available()})


class TenantScopedViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    def _tenant(self):
        t = getattr(self.request, "tenant", None)
        if t: return t
        m = Membership.objects.filter(user=self.request.user).select_related("tenant").first()
        return m.tenant if m else None
    def get_queryset(self):
        t = self._tenant()
        qs = self.queryset
        if self.request.user.is_superuser and not t: return qs
        if not t: return qs.none()
        return qs.filter(tenant=t)
    def perform_create(self, serializer):
        obj = serializer.save(tenant=self._tenant())
        audit(self.request, "CREATE", obj.__class__.__name__, getattr(obj, "id", ""), str(obj))
    def perform_update(self, serializer):
        obj = serializer.save()
        audit(self.request, "UPDATE", obj.__class__.__name__, getattr(obj, "id", ""), str(obj))
    def perform_destroy(self, instance):
        audit(self.request, "DELETE", instance.__class__.__name__, getattr(instance, "id", ""), str(instance))
        instance.delete()

class LeadViewSet(TenantScopedViewSet):
    queryset = Lead.objects.all().order_by("-created_at"); serializer_class = LeadSerializer
    filterset_fields = ["status","source","city"]; search_fields = ["name","email","company"]
class AccountViewSet(TenantScopedViewSet):
    queryset = Account.objects.all().order_by("-created_at"); serializer_class = AccountSerializer
    filterset_fields = ["type","segment"]; search_fields = ["name","industry"]
class ContactViewSet(TenantScopedViewSet):
    queryset = Contact.objects.all().order_by("-created_at"); serializer_class = ContactSerializer
    search_fields = ["name","email"]
class DealViewSet(TenantScopedViewSet):
    queryset = Deal.objects.all().order_by("-created_at"); serializer_class = DealSerializer
    filterset_fields = ["stage","territory"]; search_fields = ["title"]
class ProductViewSet(TenantScopedViewSet):
    queryset = Product.objects.all().order_by("-created_at"); serializer_class = ProductSerializer
    search_fields = ["name","sku"]
class SalesOrderViewSet(TenantScopedViewSet):
    queryset = SalesOrder.objects.all().order_by("-created_at"); serializer_class = SalesOrderSerializer
    filterset_fields = ["status"]
class InvoiceViewSet(TenantScopedViewSet):
    queryset = Invoice.objects.all().order_by("-created_at"); serializer_class = InvoiceSerializer
    filterset_fields = ["status"]
class TaskViewSet(TenantScopedViewSet):
    queryset = Task.objects.all().order_by("-created_at"); serializer_class = TaskSerializer
    filterset_fields = ["status","priority"]
class TicketViewSet(TenantScopedViewSet):
    queryset = Ticket.objects.all().order_by("-created_at"); serializer_class = TicketSerializer
    filterset_fields = ["status","priority"]
class CampaignViewSet(TenantScopedViewSet):
    queryset = Campaign.objects.all().order_by("-created_at"); serializer_class = CampaignSerializer

@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def api_health(request):
    return Response({"status": "ok", "service": "NEXORA CRM API v1", "tenant": str(getattr(request, "tenant", None))})
