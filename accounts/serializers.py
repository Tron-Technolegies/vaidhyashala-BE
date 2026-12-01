from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import (
    validate_password,
)
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from rest_framework import serializers

from .models import Company, CompanyMember
from .image_utils import validate_and_clean_image
import re

User = get_user_model()


class CompanyRegistrationSerializer(serializers.Serializer):

    company_name = serializers.CharField(max_length=255)

    owner_name = serializers.CharField(max_length=150)

    email = serializers.EmailField(max_length=150)

    phone = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
    )

    password = serializers.CharField(
        write_only=True,
        max_length=128,
        trim_whitespace=False,
    )

    confirm_password = serializers.CharField(
        write_only=True,
        max_length=128,
        trim_whitespace=False,
    )

    def validate_phone(self, value):
        value = value.strip()
        if value and not re.fullmatch(r"[0-9]{10}", value):
            raise serializers.ValidationError(
                "Phone number must contain exactly 10 digits."
            )
        return value


    def validate_email(self, value):

        email = value.strip().lower()

        if Company.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                "This email is already registered."
            )

        if User.objects.filter(username__iexact=email).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )

        return email


    def validate(self, data):

        if data["password"] != data["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })

        candidate = User(
            username=data["email"],
            email=data["email"],
            first_name=data["owner_name"],
        )

        try:
            validate_password(
                data["password"],
                user=candidate,
            )

        except ValidationError as error:
            raise serializers.ValidationError({
                "password": error.messages
            })

        return data


    @transaction.atomic
    def create(self, validated_data):

        email = validated_data["email"]

        trial_start = timezone.now()

        # Create user account

        user = User.objects.create_user(
            username=email,
            email=email,
            first_name=validated_data["owner_name"],
            password=validated_data["password"],
            is_staff=False,
            is_superuser=False,
        )


        # Create company

        company = Company.objects.create(
            name=validated_data["company_name"],
            email=email,
            phone=validated_data.get("phone", ""),

            subscription_status=Company.SubscriptionStatus.TRIAL,

            trial_started_at=trial_start,

            trial_ends_at=trial_start + timedelta(days=7),

            is_active=True,
        )


        # Assign company owner

        CompanyMember.objects.create(
            user=user,
            company=company,
            role=CompanyMember.Role.OWNER,
            is_active=True,
        )

        return company



class CompanyProfileSerializer(serializers.ModelSerializer):
    logo = serializers.FileField(
        required=False,
        allow_null=True
    )
    
    class Meta:
        model = Company

        fields = [
            "id",
            "name",
            "email",
            "phone",
            "location",
            "address",
            "logo",
            "subscription_status",
            "trial_started_at",
            "trial_ends_at",
            "trial_days_remaining",
            "is_trial_active",
        ]

        read_only_fields = [
            "id",
            "email",
            "subscription_status",
            "trial_started_at",
            "trial_ends_at",
            "trial_days_remaining",
            "is_trial_active",
        ]

    def validate_logo(self, value):
    
        return validate_and_clean_image(value)


class CompanyStatusSerializer(serializers.Serializer):
    
    is_active = serializers.BooleanField()


class ExtendTrialSerializer(serializers.Serializer):

    days = serializers.IntegerField(
        min_value=1,
        max_value=365
    )

class AdjustTrialSerializer(serializers.Serializer):
    
    action = serializers.ChoiceField(
        choices=["reduce", "end"]
    )

    days = serializers.IntegerField(
        min_value=1,
        max_value=365,
        required=False
    )

    def validate(self, data):

        action = data["action"]

        if action == "reduce" and "days" not in data:

            raise serializers.ValidationError({
                "days": "Enter the number of days to reduce."
            })

        if action == "end" and "days" in data:

            raise serializers.ValidationError({
                "days": "Days are not required to end a trial."
            })

        return data