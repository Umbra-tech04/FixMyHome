from django.contrib import admin

from listings.audit import LoggedDeleteAdminMixin
from tickets.models import DisputeDecision, Ticket, TicketMessage, TicketStatusChange


class TicketMessageInline(admin.TabularInline):
    model = TicketMessage
    extra = 0
    fields = ("author", "body", "created_at")
    readonly_fields = ("created_at",)
    raw_id_fields = ("author",)


class TicketStatusChangeInline(admin.TabularInline):
    model = TicketStatusChange
    extra = 0
    fields = ("created_at", "old_status", "new_status", "changed_by", "reason")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class DisputeDecisionInline(admin.TabularInline):
    model = DisputeDecision
    extra = 0
    fields = ("created_at", "decision", "decided_by", "reason")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Ticket)
class TicketAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("pk", "subject", "author", "job", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("subject", "description", "author__email")
    raw_id_fields = ("author", "job")
    readonly_fields = ("created_at", "updated_at")
    inlines = [TicketMessageInline, TicketStatusChangeInline, DisputeDecisionInline]
