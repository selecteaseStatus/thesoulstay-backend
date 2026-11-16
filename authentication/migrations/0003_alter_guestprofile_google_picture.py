from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("authentication", "0002_guestprofile"),
    ]

    operations = [
        migrations.AlterField(
            model_name="guestprofile",
            name="google_picture",
            field=models.TextField(blank=True, help_text="Google account profile image URL"),
        ),
    ]
