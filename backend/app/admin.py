from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AuditLog, Company, DailyLog, Milestone, Placement, Submission, User


@admin.register(User)
class OjtUserAdmin(UserAdmin):
    list_display = ("username", "email", "first_name", "last_name", "role", "is_active")
    list_filter = ("role", "is_active", "is_staff")
    fieldsets = UserAdmin.fieldsets + (("OJT", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("OJT", {"fields": ("role", "email")}),)


@admin.register(Placement)
class PlacementAdmin(admin.ModelAdmin):
    list_display = ("student", "company", "advisor", "required_hours", "start_date", "end_date")
    list_filter = ("advisor", "company")


@admin.register(DailyLog)
class DailyLogAdmin(admin.ModelAdmin):
    list_display = ("placement", "log_date", "clock_in", "clock_out", "status")
    list_filter = ("status",)
    date_hierarchy = "log_date"


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "username", "ip_address", "action", "method", "path", "status_code")
    list_filter = ("action", "status_code")
    search_fields = ("username", "ip_address", "path")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


admin.site.register([Company, Milestone, Submission])
