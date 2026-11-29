from rest_framework.permissions import BasePermission


class IsPlatformAdmin(BasePermission):

    message = "Only platform administrators can access this API."

    def has_permission(self, request, view):

        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_superuser
        )


from rest_framework.permissions import BasePermission
from rest_framework.exceptions import PermissionDenied

from .models import CompanyMember


class IsActiveCompanyOwner(BasePermission):

    def has_permission(self, request, view):

        if not request.user.is_authenticated:
            return False

        membership = CompanyMember.objects.select_related(
            "company"
        ).filter(
            user=request.user,
            is_active=True,
            role=CompanyMember.Role.OWNER,
        ).first()

        if not membership:
            raise PermissionDenied({
                "detail": "Company account not found.",
                "code": "company_not_found",
            })

        company = membership.company

        if not company.is_active:
            raise PermissionDenied({
                "detail": "Your company account is inactive.",
                "code": "company_inactive",
            })

        if not company.has_access:
            raise PermissionDenied({
                "detail": "Your trial or access period has ended.",
                "code": "access_expired",
            })

        request.company = company

        request.company_membership = membership

        return True