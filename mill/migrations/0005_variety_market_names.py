from django.db import migrations

NAMES = {"RNR 15048 (Telangana Sona)": "RNR", "BPT 5204 (Samba Masuri)": "BPT", "KNM 1638": "1638",
         "KNM 7715": "7715", "WGL 44": "WGL", "HMT Sona": "HMT", "Jai Sriram": "Sriram", "MTU 1010": "1010",
         "Common (dodda) paddy": "Common, Coarse"}


def fill(apps, schema_editor):
    """Mills set up before market prices existed get the same starting names as new ones."""
    variety = apps.get_model("mill", "PaddyVariety")
    for name, market in NAMES.items():
        variety.objects.filter(name=name, market_names="").update(market_names=market)


class Migration(migrations.Migration):
    dependencies = [("mill", "0004_market_prices")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
