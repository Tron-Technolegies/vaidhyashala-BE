from django.contrib import admin

from .models import Company, CompanyMember


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "name",
        "email",
        "subscription_status",
        "trial_ends_at",
        "is_active",
    )

    list_filter = (
        "subscription_status",
        "is_active",
    )

    search_fields = (
        "name",
        "email",
    )


@admin.register(CompanyMember)
class CompanyMemberAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "user",
        "company",
        "role",
        "is_active",
    )

    list_filter = (
        "company",
        "role",
        "is_active",
    )

    search_fields = (
        "user__username",
        "user__email",
        "company__name",
    )