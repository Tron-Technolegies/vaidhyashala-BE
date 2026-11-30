import time
from pathlib import PurePosixPath
from uuid import uuid4
from tempfile import SpooledTemporaryFile
from shutil import copyfileobj
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

import cloudinary.uploader
import cloudinary.api
import cloudinary.utils
from cloudinary.exceptions import NotFound

from django.conf import settings
from django.core.files import File
from django.core.files.storage import Storage, FileSystemStorage
from django.core.exceptions import SuspiciousFileOperation
from django.utils.encoding import filepath_to_uri


class CloudinaryMediaStorage(Storage):

    allowed_folders = {
        "rental_items",
        "accessories",
        "materials",
        "company_logos",
    }

    def __init__(self):
        self.local = FileSystemStorage()

    def _is_cloudinary(self, name):
        parts = PurePosixPath(name).parts

        return (
            len(parts) == 3
            and parts[0] in self.allowed_folders
            and parts[1] == "cloudinary"
        )

    def _public_id(self, name):
        path = PurePosixPath(name)

        return f"perfectfit/{path.with_suffix('')}"

    def get_available_name(self, name, max_length=None):
        path = PurePosixPath(name)

        if (
            path.is_absolute()
            or ".." in path.parts
            or not path.parts
            or path.parts[0] not in self.allowed_folders
        ):
            raise SuspiciousFileOperation(
                "Invalid media path."
            )

        category = path.parts[0]

        new_name = (
            f"{category}/cloudinary/"
            f"{uuid4().hex}{path.suffix.lower()}"
        )

        if max_length and len(new_name) > max_length:
            raise SuspiciousFileOperation(
                "Media filename is too long."
            )

        return new_name

    def _save(self, name, content):
        category = PurePosixPath(name).parts[0]

        content.seek(0)

        result = cloudinary.uploader.upload(
            content,
            public_id=self._public_id(name),
            asset_folder=f"perfectfit/{category}",
            use_asset_folder_as_public_id_prefix=False,
            resource_type="image",
            type="authenticated",
            overwrite=False,
            timeout=30,
        )

        image_format = result["format"].lower()

        if image_format == "jpeg":
            image_format = "jpg"

        return str(
            PurePosixPath(name).with_suffix(
                f".{image_format}"
            )
        )

    def _open(self, name, mode="rb"):
        if not self._is_cloudinary(name):
            return self.local.open(name, mode)

        if mode != "rb":
            raise ValueError(
                "Cloudinary files are read-only."
            )

        image_format = (
            PurePosixPath(name).suffix.lstrip(".")
        )

        download_url = (
            cloudinary.utils.private_download_url(
                self._public_id(name),
                image_format,
                resource_type="image",
                type="authenticated",
                secure=True,
                expires_at=int(time.time()) + 60,
            )
        )

        temporary_file = SpooledTemporaryFile(
            max_size=2 * 1024 * 1024,
            mode="w+b",
        )

        try:
            with urlopen(
                download_url,
                timeout=30
            ) as response:

                copyfileobj(response, temporary_file)

            temporary_file.seek(0)

            return File(
                temporary_file,
                name=name,
            )

        except HTTPError as error:
            temporary_file.close()

            if error.code == 404:
                raise FileNotFoundError(
                    "Image not found."
                ) from None

            raise OSError(
                "Cloudinary image download failed."
            ) from None

        except (URLError, OSError):
            temporary_file.close()

            raise OSError(
                "Unable to load remote image."
            ) from None

    def exists(self, name):
        if not self._is_cloudinary(name):
            return self.local.exists(name)

        try:
            cloudinary.api.resource(
                self._public_id(name),
                resource_type="image",
                type="authenticated",
            )

            return True

        except NotFound:
            return False

    def delete(self, name):
        if not self._is_cloudinary(name):
            self.local.delete(name)
            return

        cloudinary.uploader.destroy(
            self._public_id(name),
            resource_type="image",
            type="authenticated",
            invalidate=True,
        )

    def size(self, name):
        if not self._is_cloudinary(name):
            return self.local.size(name)

        with self.open(name, "rb") as image:
            return image.size

    def url(self, name):
        return (
            f"{settings.MEDIA_URL.rstrip('/')}/"
            f"{filepath_to_uri(name)}"
        )