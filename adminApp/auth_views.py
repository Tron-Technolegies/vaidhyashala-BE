from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from rest_framework_simplejwt.token_blacklist.models import (
    OutstandingToken,
    BlacklistedToken,
)


class LoginView(TokenObtainPairView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


class CurrentUserView(APIView):
    
    permission_classes = [IsAuthenticated]

    def get(self, request):

        user = request.user

        membership = getattr(
            user,
            "company_membership",
            None,
        )

        company_data = None

        role = (
            "platform_admin"
            if user.is_superuser
            else None
        )

        if membership:

            company = membership.company

            role = membership.role

            company_data = {
                "id": company.id,

                "name": company.name,

                "email": company.email,

                "phone": company.phone,
                "location": company.location,
                "address": company.address,
                "logo": (
                    company.logo.url
                    if company.logo
                    else None
                ),

                "is_active": company.is_active,

                "subscription_status":
                    company.subscription_status,

                "trial_started_at":
                    company.trial_started_at,

                "trial_ends_at":
                    company.trial_ends_at,

                "trial_days_remaining":
                    company.trial_days_remaining,

                "is_trial_active":
                    company.is_trial_active,

                "has_access": (
                    membership.is_active
                    and company.has_access
                ),
            }

        return Response({
            "id": user.id,

            "username": user.username,

            "email": user.email,

            "first_name": user.first_name,

            "last_name": user.last_name,

            "is_superuser": user.is_superuser,

            "is_staff": user.is_staff,

            "role": role,

            "company": company_data,
        })


class ChangePasswordView(APIView):
    
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):

        user = get_user_model().objects.select_for_update().get(
            pk=request.user.pk
        )

        old_password = request.data.get("old_password")
        new_password = request.data.get("new_password")
        confirm_password = request.data.get("confirm_password")

        # Validate required fields
        if not all(
            isinstance(value, str) and value
            for value in (
                old_password,
                new_password,
                confirm_password,
            )
        ):
            return Response(
                {"detail": "All password fields are required."},
                status=400,
            )

        # Check current password
        if not user.check_password(old_password):
            return Response(
                {"detail": "Current password is incorrect."},
                status=400,
            )

        # Check password confirmation
        if new_password != confirm_password:
            return Response(
                {"detail": "New passwords do not match."},
                status=400,
            )

        # Prevent using the same password
        if old_password == new_password:
            return Response(
                {"detail": "New password must be different."},
                status=400,
            )

        # Validate password strength
        try:
            validate_password(new_password, user=user)

        except ValidationError as error:
            return Response(
                {"detail": " ".join(error.messages)},
                status=400,
            )

        # Update password
        user.set_password(new_password)
        user.save(update_fields=["password"])

        # Revoke existing refresh tokens
        tokens = OutstandingToken.objects.filter(
            user=user,
            expires_at__gt=timezone.now(),
        )

        for token in tokens:
            BlacklistedToken.objects.get_or_create(token=token)

        return Response(
            {
                "success": True,
                "message": "Password changed successfully. Please login again."
            },
            status=200,
        )