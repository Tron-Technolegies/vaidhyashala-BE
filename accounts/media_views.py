from pathlib import PurePosixPath

from django.http import FileResponse, JsonResponse

from rest_framework.decorators import (
    api_view,
    permission_classes
)

from .permissions import IsActiveCompanyOwner
from .models import Company

from adminApp.models import (
    Product,
    Accessory,
    Material
)


@api_view(["GET"])
@permission_classes([IsActiveCompanyOwner])
def serve_company_media(request, file_path):

    company = request.company

    path = PurePosixPath(file_path)

    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in file_path
    ):

        return JsonResponse({
            "error": "Image not found."
        }, status=404)

    image_field = None

    # Rental product image

    if file_path.startswith("rental_items/"):

        obj = Product.objects.filter(
            company=company,
            image=file_path
        ).first()

        if obj:
            image_field = obj.image

    # Accessory image

    elif file_path.startswith("accessories/"):

        obj = Accessory.objects.filter(
            company=company,
            image=file_path
        ).first()

        if obj:
            image_field = obj.image

    # Material image

    elif file_path.startswith("materials/"):

        obj = Material.objects.filter(
            company=company,
            image=file_path
        ).first()

        if obj:
            image_field = obj.image

    # Company logo

    elif file_path.startswith("company_logos/"):

        obj = Company.objects.filter(
            id=company.id,
            logo=file_path
        ).first()

        if obj:
            image_field = obj.logo

    # Reject unknown or foreign company files

    if not image_field:

        return JsonResponse({
            "error": "Image not found."
        }, status=404)

    allowed_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }

    content_type = allowed_types.get(
        path.suffix.lower()
    )

    if not content_type:

        return JsonResponse({
            "error": "Unsupported image format."
        }, status=404)

    try:

        response = FileResponse(
            image_field.open("rb"),
            content_type=content_type,
            as_attachment=False
        )

        response["Cache-Control"] = "private, no-store"

        response["X-Content-Type-Options"] = "nosniff"

        return response

    except (FileNotFoundError, OSError):

        return JsonResponse({
            "error": "Image not found."
        }, status=404)