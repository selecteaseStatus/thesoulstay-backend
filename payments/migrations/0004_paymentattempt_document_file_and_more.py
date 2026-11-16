from django.db import migrations, models
import payments.models


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0003_bookingsetting_booking_slack_notification_error_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="paymentattempt",
            name="document_file",
            field=models.FileField(
                blank=True,
                help_text="Uploaded customer ID proof (Aadhaar, Passport, or Driving Licence)",
                null=True,
                upload_to=payments.models.guest_document_upload_path,
            ),
        ),
        migrations.AddField(
            model_name="paymentattempt",
            name="document_type",
            field=models.CharField(
                blank=True,
                default="",
                help_text="aadhaar, passport, or licence",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="paymentattempt",
            name="document_origin",
            field=models.CharField(
                blank=True,
                default="indian",
                help_text="indian or foreign",
                max_length=32,
            ),
        ),
    ]
