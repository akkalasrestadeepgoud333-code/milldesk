from django.db import migrations, models


def add(apps, schema_editor):
    """Mills already set up get the variety Wanaparthy market reports. New mills get it from setup_mill."""
    Variety = apps.get_model("mill", "PaddyVariety")
    if Variety.objects.exists():
        Variety.objects.get_or_create(name="Sona Masuri", defaults={
            "grade": "FINE", "msp_rate": 2461, "market_names": "Sona Masuri"})


class Migration(migrations.Migration):
    dependencies = [("mill", "0005_variety_market_names")]
    operations = [
        migrations.AlterField("companyprofile", "market_api_key", models.CharField(
            "Market price key (optional)", max_length=100, blank=True,
            help_text="Leave empty: a key is already built in. Only needed to use your own from data.gov.in.")),
        migrations.RunPython(add, migrations.RunPython.noop),
    ]
