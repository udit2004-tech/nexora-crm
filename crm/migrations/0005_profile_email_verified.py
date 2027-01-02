# P6-S-06: email verification flag on Profile.
# Existing users (incl. the sole live owner) are grandfathered as
# verified by the RunPython step so nobody is locked out; the model
# default for NEW profiles is False. Applies after 0004.

from django.db import migrations, models


def grandfather_existing_profiles(apps, schema_editor):
    Profile = apps.get_model('crm', 'Profile')
    Profile.objects.all().update(email_verified=True)


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0004_alter_companyprofile_logo_alter_creditnote_amount_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='profile',
            name='email_verified',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='profile',
            name='email_verified_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(
            grandfather_existing_profiles, migrations.RunPython.noop),
    ]
