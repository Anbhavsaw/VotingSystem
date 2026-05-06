from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0007_voterprofile_assigned_area'),
    ]

    operations = [
        migrations.AlterField(
            model_name='voterprofile',
            name='phone_number',
            field=models.CharField(max_length=15),
        ),
    ]
