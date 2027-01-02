from django.contrib.auth.models import User
from .models import AuditLog, Notification, WorkflowRule, Task, Membership
from django.utils import timezone
from datetime import timedelta

def user_tenant(request):
    return getattr(request, "tenant", None)

def user_role(request):
    m = getattr(request, "membership", None)
    return m.role if m else ("SuperAdmin" if request.user.is_superuser else None)

def require_role(request, *roles):
    return user_role(request) in roles or request.user.is_superuser

def audit(request, action, model, obj_id="", detail=""):
    AuditLog.objects.create(tenant=getattr(request, "tenant", None),
        user=request.user if request.user.is_authenticated else None,
        action=action, model=model, object_id=str(obj_id), detail=detail)

def notify(tenant, user, message):
    """Create a real notification for one user (no-op if user/tenant missing)."""
    if tenant and user:
        return Notification.objects.create(tenant=tenant, user=user, message=message)
    return None

def notify_role(tenant, role, message):
    """Notify every member with the given role in a tenant."""
    users = User.objects.filter(memberships__tenant=tenant, memberships__role=role)
    return [notify(tenant, u, message) for u in users]

def run_workflows(tenant, trigger, obj=None):
    """Execute active WorkflowRules for a trigger. Returns list of actions taken."""
    taken = []
    for rule in WorkflowRule.objects.filter(tenant=tenant, trigger=trigger, active=True):
        if rule.action == "create_task" and obj is not None:
            Task.objects.create(tenant=tenant, title=f"Follow up: {obj}", priority="High",
                due_date=timezone.now().date() + timedelta(days=2))
            taken.append("create_task")
        elif rule.action == "assign_lead" and obj is not None and hasattr(obj, "assigned_to"):
            mgr = Membership.objects.filter(tenant=tenant, role="Manager").first()
            if mgr:
                obj.assigned_to = mgr.user; obj.save(update_fields=["assigned_to"]); taken.append("assign_lead")
            else:
                taken.append("assign_lead (no Manager in workspace — lead left unassigned)")
        elif rule.action == "notify":
            users = User.objects.filter(memberships__tenant=tenant)
            for u in users[:5]:
                Notification.objects.create(tenant=tenant, user=u, message=f"Workflow '{rule.name}' fired on {trigger}: {obj}")
            taken.append("notify")
        elif rule.action == "escalate_ticket" and obj is not None and hasattr(obj, "priority"):
            obj.priority = "urgent"; obj.save(); taken.append("escalate_ticket")
    return taken
