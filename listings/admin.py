from django.contrib import admin

from listings.audit import LoggedDeleteAdminMixin
from listings.models import Ad, AdImage, Application, Category, Job, JobPhoto, Rating, ReferenceImage, Report, ServiceListing


@admin.register(Category)
class CategoryAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Ad)
class AdAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("title", "owner", "category", "status", "created_at")
    list_filter = ("status", "category")
    search_fields = ("title", "owner__email")


@admin.register(AdImage)
class AdImageAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("ad", "image")


@admin.register(JobPhoto)
class JobPhotoAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("job", "created_at")
    search_fields = ("job__ad__title", "job__master__email")


@admin.register(ReferenceImage)
class ReferenceImageAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("caption", "master", "created_at")
    search_fields = ("caption", "master__email")


@admin.register(Application)
class ApplicationAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("ad", "master", "wants_more_images", "created_at")
    list_filter = ("wants_more_images",)


@admin.register(ServiceListing)
class ServiceListingAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("title", "master", "category", "price_amount", "price_unit", "price_from", "is_active")
    list_filter = ("is_active", "category", "price_unit")


@admin.register(Report)
class ReportAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "ad", "image", "reason", "reporter")
    list_filter = ("reason",)
    search_fields = ("ad__title", "reporter__email")


@admin.register(Job)
class JobAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("ad", "master", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("ad__title", "master__email")

@admin.register(Rating)
class RatingAdmin(LoggedDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("job", "stars", "created_at")
    list_filter = ("stars",)
    raw_id_fields = ("job",)
