from .models import Membership
class TenantMiddleware:
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        request.tenant = None; request.membership = None
        if request.user.is_authenticated:
            m = Membership.objects.filter(user=request.user).select_related("tenant").first()
            if m: request.tenant, request.membership = m.tenant, m
        return self.get_response(request)
