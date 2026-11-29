from django.db import IntegrityError

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle

from .serializers import CompanyRegistrationSerializer
from rest_framework.parsers import (
    MultiPartParser,
    FormParser,
)

from .parsers import JSONObjectParser

from .permissions import IsActiveCompanyOwner
from .serializers import CompanyProfileSerializer
from datetime import timedelta
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers


class CompanyRegistrationView(APIView):

    permission_classes = [AllowAny]

    authentication_classes = []

    throttle_classes = [ScopedRateThrottle]

    throttle_scope = "company_register"


    def post(self, request):

        serializer = CompanyRegistrationSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        try:

            company = serializer.save()

        except IntegrityError:

            return Response(
                {
                    "detail": "Registration failed. Check if the email is already registered."
                },
                status=400,
            )


        return Response(
            {
                "success": True,

                "message": "Company registered successfully. Your 7-day free trial has started.",

                "company": {
                    "id": company.id,
                    "name": company.name,
                    "email": company.email,

                    "trial_started_at": company.trial_started_at,
                    "trial_ends_at": company.trial_ends_at,

                    "trial_days_remaining": company.trial_days_remaining,

                    "is_trial_active": company.is_trial_active,
                },
            },
            status=201,
        )


class CompanyProfileView(APIView):
    
    permission_classes = [IsActiveCompanyOwner]

    parser_classes = [
        MultiPartParser,
        FormParser,
        JSONObjectParser,
    ]

    def get(self, request):

        company = request.company

        serializer = CompanyProfileSerializer(
            company,
            context={"request": request}
        )

        return Response(serializer.data)

    def patch(self, request):

        company = request.company

        serializer = CompanyProfileSerializer(
            company,
            data=request.data,
            partial=True,
            context={"request": request}
        )

        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response({
            "message": "Company profile updated successfully.",
            "company": serializer.data
        })


