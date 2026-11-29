from django.urls import path

from .views import (
    CompanyRegistrationView,
    CompanyProfileView,
)

from .platform_views import (
    PlatformDashboardView,
    PlatformCompanyListView,
    PlatformCompanyDetailView,
    PlatformCompanyStatusView,
    PlatformExtendTrialView,
    PlatformAdjustTrialView
)


urlpatterns = [

    # COMPANY REGISTRATION

    path("register/",CompanyRegistrationView.as_view(),name="company_register"),

    path("profile/",CompanyProfileView.as_view(),name="company_profile"),

    # PLATFORM ADMIN DASHBOARD
    path("platform/dashboard/",PlatformDashboardView.as_view(),name="platform_dashboard"),

    # COMPANY LIST
    path("platform/companies/",PlatformCompanyListView.as_view(),name="platform_companies"),

    # COMPANY DETAILS
    path("platform/companies/<int:company_id>/",PlatformCompanyDetailView.as_view(),name="platform_company_detail"),
    # ACTIVATE / SUSPEND
    path("platform/companies/<int:company_id>/status/", PlatformCompanyStatusView.as_view(), name="platform_company_status"),

    # EXTEND FREE TRIAL
    path("platform/companies/<int:company_id>/extend-trial/",PlatformExtendTrialView.as_view(),name="platform_extend_trial"),
    path("platform/companies/<int:company_id>/adjust-trial/",PlatformAdjustTrialView.as_view(),name="platform_adjust_trial"),

]