import hashlib
from zipfile import ZipFile

from botocore.exceptions import ClientError
from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from payments.property_gallery import GALLERY_FILES, gallery_key


class Command(BaseCommand):
    help = "Upload the selected property photos from the Airbnb ZIP to the configured S3 bucket."

    def add_arguments(self, parser):
        parser.add_argument("archive", help="Path to The-Soul-Stay-Airbnb.zip")

    def handle(self, *args, **options):
        if not settings.AWS_STORAGE_BUCKET_NAME or not hasattr(default_storage, "bucket"):
            raise CommandError("S3 storage must be configured before uploading.")
        try:
            with ZipFile(options["archive"]) as archive:
                photos = {slug: archive.read(name) for slug, name in GALLERY_FILES.items()}
        except (OSError, KeyError, ValueError) as error:
            raise CommandError(f"Could not read the expected gallery files: {error}") from error
        for slug, data in photos.items():
            if not data.startswith(b"\xff\xd8\xff"):
                raise CommandError(f"{slug} is not a JPEG.")
        bucket = default_storage.bucket
        for slug, data in photos.items():
            key = gallery_key(slug)
            digest = hashlib.sha256(data).hexdigest()
            try:
                existing = bucket.Object(key).get()
            except ClientError as error:
                if error.response["Error"]["Code"] not in ("NoSuchKey", "404", "NotFound"):
                    raise CommandError(f"Could not check {key} in S3.") from error
            else:
                if existing.get("Metadata", {}).get("sha256") != digest:
                    raise CommandError(f"{key} already exists with different content. Upload stopped.")
                self.stdout.write(f"Unchanged {key}")
                continue
            bucket.put_object(Key=key, Body=data, ContentType="image/jpeg", Metadata={"sha256": digest})
            self.stdout.write(self.style.SUCCESS(f"Uploaded {key}"))
