import io
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError

from django.core.files.base import ContentFile

from rest_framework.exceptions import ValidationError


MAX_IMAGE_SIZE = 2 * 1024 * 1024

MAX_IMAGE_DIMENSION = 3000

ALLOWED_IMAGE_FORMATS = {
    "JPEG",
    "PNG",
    "WEBP"
}


def validate_and_clean_image(uploaded_file):

    if uploaded_file is None:
        return None

    if uploaded_file.size > MAX_IMAGE_SIZE:

        raise ValidationError({
            "error": "Image size must not exceed 2 MB."
        })

    try:

        uploaded_file.seek(0)

        with Image.open(uploaded_file) as image:

            if image.format not in ALLOWED_IMAGE_FORMATS:

                raise ValidationError({
                    "error": "Only JPG, PNG and WebP images are allowed."
                })

            width, height = image.size

            if (
                width > MAX_IMAGE_DIMENSION
                or height > MAX_IMAGE_DIMENSION
            ):

                raise ValidationError({
                    "error": "Maximum image dimensions are 3000 x 3000."
                })

            image.load()

            image = ImageOps.exif_transpose(image)

            buffer = io.BytesIO()

            if (
                image.mode in ["RGBA", "LA"]
                or "transparency" in image.info
            ):

                image = image.convert("RGBA")

                image.save(
                    buffer,
                    format="PNG",
                    optimize=True
                )

                extension = "png"

            else:

                image = image.convert("RGB")

                image.save(
                    buffer,
                    format="JPEG",
                    quality=85,
                    optimize=True
                )

                extension = "jpg"

            if buffer.tell() > MAX_IMAGE_SIZE:

                raise ValidationError({
                    "error": "Processed image exceeds 2 MB."
                })

            filename = (
                f"{uuid.uuid4().hex}.{extension}"
            )

            return ContentFile(
                buffer.getvalue(),
                name=filename
            )

    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        ValueError
    ):

        raise ValidationError({
            "error": "Invalid or corrupted image file."
        })  