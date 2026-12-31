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
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
from rest_framework_simplejwt.token_blacklist.models import (
    OutstandingToken,
    BlacklistedToken,
)
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import (
    urlsafe_base64_encode,
    urlsafe_base64_decode,
)

from accounts.email_service import send_email
from rest_framework.permissions import AllowAny, IsAuthenticated
class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    
    email = serializers.EmailField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields.pop(self.username_field, None)

    def validate(self, attrs):
        email = attrs.pop("email")

        attrs[self.username_field] = email

        return super().validate(attrs)
class LoginView(TokenObtainPairView):
    serializer_class = EmailTokenObtainPairSerializer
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


class LogoutView(APIView):
    
    permission_classes = [IsAuthenticated]

    def post(self, request):

        refresh_token = request.data.get("refresh")

        if not refresh_token:
            return Response(
                {"detail": "Refresh token is required."},
                status=400,
            )

        try:
            token = RefreshToken(refresh_token)

            # Ensure the refresh token belongs to the logged-in user
            if str(token["user_id"]) != str(request.user.id):
                return Response(
                    {"detail": "Invalid refresh token."},
                    status=401,
                )

            token.blacklist()

            return Response(
                {
                    "success": True,
                    "message": "Logged out successfully."
                },
                status=200,
            )

        except (TokenError, InvalidToken):
            return Response(
                {"detail": "Invalid or expired refresh token."},
                status=400,
            )



class ForgotPasswordView(APIView):

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):

        email = request.data.get("email", "").strip().lower()

        generic_response = {
            "success": True,
            "message": (
                "If an account exists with this email, "
                "a password reset link will be sent."
            ),
        }

        if not email:
            return Response(
                {"detail": "Email is required."},
                status=400,
            )

        User = get_user_model()

        user = User.objects.filter(
            email__iexact=email,
            is_active=True,
        ).first()

        if not user:
            return Response(generic_response, status=200)

        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)

        reset_link = (
            f"{settings.FRONTEND_URL}/reset-password/"
            f"{uid}/{token}/"
        )

        html_content = f"""
        <div style="font-family: Arial, sans-serif; padding: 20px;">
            <h2>Password Reset Request</h2>
            <p>Hello {user.first_name or user.username},</p>
            <p>We received a request to reset your Mangalodayam password.</p>
            <p>
                <a href="{reset_link}"
                   style="background:#1677ff;color:white;
                   padding:12px 20px;text-decoration:none;
                   border-radius:5px;">
                    Reset Password
                </a>
            </p>
            <p>This link expires in 24 hours.</p>
            <p>If you did not request this, please ignore this email.</p>
        </div>
        """

        try:
            send_email(
                to_email=user.email,
                subject="Mangalodayam - Reset Your Password",
                html_content=html_content,
            )

        except Exception:
            logging.exception("Password reset email failed")

        return Response(generic_response, status=200)



class ResetPasswordView(APIView):

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @transaction.atomic
    def post(self, request):

        uid = request.data.get("uid")
        token = request.data.get("token")
        new_password = request.data.get("new_password")
        confirm_password = request.data.get("confirm_password")

        if not all(
            isinstance(value, str) and value
            for value in (
                uid,
                token,
                new_password,
                confirm_password,
            )
        ):
            return Response(
                {"detail": "All fields are required."},
                status=400,
            )

        if new_password != confirm_password:
            return Response(
                {"detail": "Passwords do not match."},
                status=400,
            )

        User = get_user_model()

        try:
            user_id = force_str(urlsafe_base64_decode(uid))

            user = User.objects.select_for_update().get(
                pk=user_id,
                is_active=True,
            )

        except (ValueError, TypeError, OverflowError, User.DoesNotExist):
            return Response(
                {"detail": "Invalid or expired reset link."},
                status=400,
            )

        # Verify token
        if not default_token_generator.check_token(user, token):
            return Response(
                {"detail": "Invalid or expired reset link."},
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

        # Invalidate existing refresh tokens
        tokens = OutstandingToken.objects.filter(
            user=user,
            expires_at__gt=timezone.now(),
        )

        for outstanding_token in tokens:
            BlacklistedToken.objects.get_or_create(
                token=outstanding_token
            )

        return Response(
            {
                "success": True,
                "message": "Password reset successfully. Please login again.",
            },
            status=200,
        )
