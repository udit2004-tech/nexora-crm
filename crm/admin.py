from django.contrib import admin
from .models import *
for m in [Tenant, Branch, Department, Team, Membership, Profile, Lead, Account, Contact, Deal,
          SalesTarget, Activity, Category, Warehouse, Product, Variant, Quotation, QuotationItem,
          SalesOrder, PurchaseOrder, Invoice, Payment, CreditNote, Expense, Project, Task,
          EmailTemplate, Campaign, CommunicationLog, Ticket, KnowledgeArticle, Feedback,
          Employee, Attendance, LeaveRequest, WorkflowRule, Webhook, AuditLog, Document,
          SubscriptionPlan, Subscription, FeatureFlag, APIKey, SystemSetting, Notification,
          ScheduledReport, SavedView, CompanyProfile, AgentConversation, AgentMessage]:
    admin.site.register(m)
