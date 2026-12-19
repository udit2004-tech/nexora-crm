from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework.authtoken.views import obtain_auth_token
from . import api
router = DefaultRouter()
router.register("leads", api.LeadViewSet, basename="lead")
router.register("customers", api.AccountViewSet, basename="account")
router.register("contacts", api.ContactViewSet, basename="contact")
router.register("deals", api.DealViewSet, basename="deal")
router.register("products", api.ProductViewSet, basename="product")
router.register("orders", api.SalesOrderViewSet, basename="order")
router.register("invoices", api.InvoiceViewSet, basename="invoice")
router.register("tasks", api.TaskViewSet, basename="task")
router.register("tickets", api.TicketViewSet, basename="ticket")
router.register("campaigns", api.CampaignViewSet, basename="campaign")
urlpatterns = [path("", include(router.urls)), path("health/", api.api_health), path("token/", obtain_auth_token), path("ai-agent/", api.ai_agent_api)]
