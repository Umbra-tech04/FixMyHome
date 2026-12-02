from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.utils.translation import gettext_lazy as _

from accounts.forms import AdminEmailAuthenticationForm
from accounts.models import MasterProfession, MasterProfile, User, mark_email_verified
from listings.audit import LoggedDeleteAdminMixin

# The /admin/ login refuses unverified accounts too (staff accounts are verified by default).
admin.site.login_form = AdminEmailAuthenticationForm


@admin.register(User)
class UserAdmin(LoggedDeleteAdminMixin, DjangoUserAdmin):
    ordering = ("email",)
    list_display = ("email", "name", "role", "email_verified", "is_staff")
    list_filter = ("role", "email_verified", "is_staff", "is_active")
    actions = ["mark_email_verified"]
    search_fields = ("email", "name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Adatok", {"fields": ("name", "phone", "role", "email_verified")}),
        ("Jogosultságok", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dátumok", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "name", "role", "password1", "password2")}),
    )

    @admin.action(description="Kijelöltek e-mail-címének megerősítése")
    def mark_email_verified(self, request, queryset):
        changed = mark_email_verified(queryset.values_list("pk", flat=True))
        self.message_user(request, f"{changed} fiók e-mail-címe megerősítve.", messages.SUCCESS)


class MasterProfessionInline(admin.TabularInline):
    model = MasterProfession
    min_num = 1  # legalább egy szakma
    extra = 0


@admin.register(MasterProfile)
class MasterProfileAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("user", "trades", "service_area")
    search_fields = ("user__email", "user__name")
    inlines = [MasterProfessionInline]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("professions")

    @admin.display(description=_("szakmák"))
    def trades(self, obj):
        return ", ".join(map(str, obj.professions.all()))