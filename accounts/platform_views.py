from django.db.models import Q, Count
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination

from .models import Company, CompanyMember
from .permissions import IsPlatformAdmin
from datetime import timedelta

from django.db import transaction
from django.db.models import Q, Count
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination

from .models import Company, CompanyMember
from .permissions import IsPlatformAdmin

from .serializers import (
    CompanyStatusSerializer,
    ExtendTrialSerializer,
    AdjustTrialSerializer
)


# COMPANY ACCESS STATUS FILTERS

def get_company_status_filters():

    now = timezone.now()

    active = Q(is_active=True)

    return {
        "active_trial": (
            active
            & Q(
                subscription_status=Company.SubscriptionStatus.TRIAL,
                trial_ends_at__gt=now,
            )
        ),

        "expired_trial": (
            active
            & Q(
                subscription_status=Company.SubscriptionStatus.TRIAL,
                trial_ends_at__lte=now,
            )
        ),

        "active_subscription": (
            active
            & Q(
                subscription_status=Company.SubscriptionStatus.ACTIVE,
                subscription_ends_at__gt=now,
            )
        ),

        "expired_subscription": (
            active
            & Q(
                subscription_status=Company.SubscriptionStatus.ACTIVE
            )
            & (
                Q(subscription_ends_at__lte=now)
                | Q(subscription_ends_at__isnull=True)
            )
        ),

        "suspended": (
            Q(is_active=False)
            | Q(
                subscription_status=Company.SubscriptionStatus.SUSPENDED
            )
        ),
    }


# COMPANY DATA

def serialize_company(company):

    return {
        "id": company.id,
        "name": company.name,
        "email": company.email,
        "phone": company.phone,
        "location": company.location,
        "address": company.address,

        "is_active": company.is_active,

        "subscription_status": company.subscription_status,

        "trial_started_at": company.trial_started_at,
        "trial_ends_at": company.trial_ends_at,

        "trial_days_remaining": company.trial_days_remaining,
        "is_trial_active": company.is_trial_active,

        "subscription_ends_at": company.subscription_ends_at,

        "has_access": company.has_access,

        "created_at": company.created_at,
    }


# PLATFORM ADMIN DASHBOARD

class PlatformDashboardView(APIView):

    permission_classes = [IsPlatformAdmin]

    def get(self, request):

        status_filters = get_company_status_filters()

        stats = Company.objects.aggregate(

            total_companies=Count("id"),

            active_trials=Count(
                "id",
                filter=status_filters["active_trial"]
            ),

            expired_trials=Count(
                "id",
                filter=status_filters["expired_trial"]
            ),

            active_subscriptions=Count(
                "id",
                filter=status_filters["active_subscription"]
            ),

            expired_subscriptions=Count(
                "id",
                filter=status_filters["expired_subscription"]
            ),

            suspended_companies=Count(
                "id",
                filter=status_filters["suspended"]
            ),
        )

        stats["total_users"] = (
            CompanyMember.objects.count()
        )

        stats["active_users"] = (
            CompanyMember.objects.filter(
                is_active=True,
                user__is_active=True
            ).count()
        )

        stats["total_active_companies"] = (
            stats["active_trials"]
            + stats["active_subscriptions"]
        )

        stats["registrations_today"] = (
            Company.objects.filter(
                created_at__date=timezone.localdate()
            ).count()
        )

        recent_companies = Company.objects.order_by(
            "-created_at"
        )[:5]

        return Response({

            **stats,

            "recent_companies": [
                serialize_company(company)
                for company in recent_companies
            ],

        })


# PAGINATION

class PlatformCompanyPagination(PageNumberPagination):

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


# ALL REGISTERED COMPANIES

class PlatformCompanyListView(APIView):

    permission_classes = [IsPlatformAdmin]

    def get(self, request):

        companies = Company.objects.all()

        search = request.query_params.get(
            "search", ""
        ).strip()

        status = request.query_params.get(
            "status", ""
        ).strip().lower()

        if search:

            companies = companies.filter(
                Q(name__icontains=search)
                | Q(email__icontains=search)
                | Q(phone__icontains=search)
            )

        status_filters = get_company_status_filters()

        if status and status != "all":

            if status not in status_filters:

                return Response(
                    {
                        "detail": "Invalid company status."
                    },
                    status=400
                )

            companies = companies.filter(
                status_filters[status]
            )

        companies = companies.order_by(
            "-created_at"
        )

        paginator = PlatformCompanyPagination()

        page = paginator.paginate_queryset(
            companies,
            request,
            view=self
        )

        data = [
            serialize_company(company)
            for company in page
        ]

        return paginator.get_paginated_response(data)


class PlatformCompanyDetailView(APIView):
    
    permission_classes = [IsPlatformAdmin]

    def get(self, request, company_id):

        company = get_object_or_404(
            Company,
            id=company_id
        )

        members = CompanyMember.objects.filter(
            company=company
        ).select_related("user")

        return Response({

            **serialize_company(company),

            "members": [
                {
                    "id": member.id,
                    "user_id": member.user.id,
                    "username": member.user.username,
                    "email": member.user.email,
                    "name": member.user.get_full_name(),
                    "role": member.role,
                    "is_active": (
                        member.is_active
                        and member.user.is_active
                    ),
                    "joined_at": member.created_at,
                }
                for member in members
            ],

            "total_members": len(members),

        })



class PlatformCompanyStatusView(APIView):

    permission_classes = [IsPlatformAdmin]

    @transaction.atomic
    def patch(self, request, company_id):

        company = get_object_or_404(
            Company.objects.select_for_update(),
            id=company_id
        )

        serializer = CompanyStatusSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        is_active = serializer.validated_data["is_active"]

        if (
            is_active
            and company.subscription_status
            == Company.SubscriptionStatus.SUSPENDED
        ):

            return Response(
                {
                    "detail": (
                        "Assign a valid trial or subscription "
                        "before activating this company."
                    )
                },
                status=400
            )

        company.is_active = is_active

        company.save(
            update_fields=[
                "is_active",
                "updated_at"
            ]
        )

        return Response({

            "success": True,

            "message": (
                "Company activated successfully."
                if is_active
                else "Company suspended successfully."
            ),

            "company": serialize_company(company)

        })




class PlatformExtendTrialView(APIView):

    permission_classes = [IsPlatformAdmin]

    @transaction.atomic
    def post(self, request, company_id):

        company = get_object_or_404(
            Company.objects.select_for_update(),
            id=company_id
        )

        serializer = ExtendTrialSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        days = serializer.validated_data["days"]

        if (
            company.subscription_status
            != Company.SubscriptionStatus.TRIAL
        ):

            return Response(
                {
                    "detail": (
                        "Only trial companies are eligible "
                        "for trial extension."
                    )
                },
                status=400
            )

        now = timezone.now()

        base_date = max(
            company.trial_ends_at,
            now
        )

        company.trial_ends_at = (
            base_date + timedelta(days=days)
        )

        company.save(
            update_fields=[
                "trial_ends_at",
                "updated_at"
            ]
        )

        return Response({

            "success": True,

            "message": (
                f"Trial extended by {days} day(s)."
            ),

            "company": serialize_company(company),

        })


class PlatformAdjustTrialView(APIView):
    
    permission_classes = [IsPlatformAdmin]

    @transaction.atomic
    def post(self, request, company_id):

        company = get_object_or_404(
            Company.objects.select_for_update(),
            id=company_id
        )

        serializer = AdjustTrialSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        action = serializer.validated_data["action"]

        if (
            company.subscription_status
            != Company.SubscriptionStatus.TRIAL
        ):

            return Response(
                {
                    "detail": "Only trial companies can use this action."
                },
                status=400
            )

        now = timezone.now()

        if company.trial_ends_at <= now:

            return Response(
                {
                    "detail": "This trial has already expired."
                },
                status=400
            )

        # REDUCE TRIAL

        if action == "reduce":

            days = serializer.validated_data["days"]

            new_expiry = (
                company.trial_ends_at
                - timedelta(days=days)
            )

            company.trial_ends_at = max(
                new_expiry,
                now
            )

            if company.trial_ends_at <= now:

                message = "Trial reduced and has now expired."

            else:

                message = f"Trial reduced by {days} day(s)."

        # END TRIAL IMMEDIATELY

        else:

            company.trial_ends_at = now

            message = "Free trial ended successfully."

        company.save(
            update_fields=[
                "trial_ends_at",
                "updated_at"
            ]
        )

        return Response({

            "success": True,

            "message": message,

            "company": serialize_company(company),

        })