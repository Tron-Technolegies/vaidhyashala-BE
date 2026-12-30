from django.db import models

# Create your models here.
import math

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


def default_trial_end():
    return timezone.now() + timedelta(days=7)


# COMPANY MODEL

class Company(models.Model):

    class SubscriptionStatus(models.TextChoices):
        TRIAL = "trial", "Free Trial"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    name = models.CharField(max_length=255)

    email = models.EmailField(unique=True)

    phone = models.CharField(
        max_length=20,
        blank=True,
    )
    location = models.CharField(max_length=150,blank=True,default="",)
    address = models.TextField(
        blank=True,
    )

    logo = models.ImageField(
        upload_to="company_logos/",
        null=True,
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
    )

    subscription_status = models.CharField(
        max_length=20,
        choices=SubscriptionStatus.choices,
        default=SubscriptionStatus.TRIAL,
    )


        # GST SETTINGS

    gst_enabled = models.BooleanField(
        default=False,
    )

    gstin = models.CharField(
        max_length=15,
        blank=True,
        default="",
    )

    gst_state_code = models.CharField(
        max_length=2,
        blank=True,
        default="",
    )
    # FREE TRIAL

    trial_started_at = models.DateTimeField(
        default=timezone.now,
    )

    trial_ends_at = models.DateTimeField(
        default=default_trial_end,
    )

    # FUTURE SUBSCRIPTION

    subscription_ends_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )


    @property
    def is_trial_active(self):

        return (
            self.is_active
            and self.subscription_status == self.SubscriptionStatus.TRIAL
            and timezone.now() < self.trial_ends_at
        )


    @property
    def trial_days_remaining(self):

        if not self.is_trial_active:
            return 0

        remaining = self.trial_ends_at - timezone.now()

        return max(
            0,
            math.ceil(
                remaining.total_seconds() / 86400
            ),
        )


    @property
    def has_access(self):

        if not self.is_active:
            return False

        if self.subscription_status == self.SubscriptionStatus.TRIAL:
            return self.is_trial_active

        if self.subscription_status == self.SubscriptionStatus.ACTIVE:
            return (
                self.subscription_ends_at is not None
                and timezone.now() < self.subscription_ends_at
            )

        return False


    def __str__(self):
        return self.name


# COMPANY USER MODEL

class CompanyMember(models.Model):

    class Role(models.TextChoices):

        OWNER = "owner", "Company Owner"
        ADMIN = "admin", "Company Admin"
        STAFF = "staff", "Staff"
        ACCOUNTANT = "accountant", "Accountant"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="company_membership",
    )

    company = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        related_name="members",
    )

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.STAFF,
    )

    is_active = models.BooleanField(
        default=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )


    def __str__(self):
        return (
            f"{self.user.username} - "
            f"{self.company.name} - "
            f"{self.role}"
        )