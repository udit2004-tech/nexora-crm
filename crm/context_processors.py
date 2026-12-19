from django.conf import settings
from .models import CompanyProfile, Notification

def nexora_context(request):
    tenant = getattr(request, "tenant", None)
    branding = None
    if tenant:
        branding = CompanyProfile.objects.filter(tenant=tenant).first()
    unread = 0
    if request.user.is_authenticated:
        unread = Notification.objects.filter(user=request.user, read=False).count()
    return {
        "tenant": tenant,
        "membership": getattr(request, "membership", None),
        "branding": branding,
        "unread_notifications": unread,
        "llm_configured": bool(settings.OPENAI_API_KEY),
        "sms_configured": settings.SMS_PROVIDER["configured"],
        "whatsapp_configured": settings.WHATSAPP_PROVIDER["configured"],
        "lang": request.GET.get("lang") or request.session.get("lang", "en"),
        "theme": request.session.get("theme", "dark"),
    }
