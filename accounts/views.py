
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import (
    MultiPartParser,
    FormParser,
)

from .parsers import JSONObjectParser
from .permissions import IsActiveCompanyOwner
from .serializers import CompanyProfileSerializer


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
