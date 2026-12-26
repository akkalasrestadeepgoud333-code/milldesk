from django.db import migrations

OLD, NORMAL, SORTEX = "Broken Rice (Nooka)", "Broken Rice - Normal (Milling)", "Broken Rice - Sortex"


def forwards(apps, schema_editor):
    """Mills already set up: the one broken rice becomes the normal type, with a new Sortex type beside it.
    Stock and past sales stay with the normal type. New mills get both from setup_mill."""
    Product = apps.get_model("mill", "Product")
    old = Product.objects.filter(name=OLD).first()
    if old:
        if not Product.objects.filter(name=NORMAL).exists():
            old.name = NORMAL
            old.save()
        Product.objects.get_or_create(name=SORTEX, defaults={"kind": "BROKEN", "hsn": old.hsn, "gst_rate": old.gst_rate})
    # The bank account printed on invoices becomes the first account to pay from.
    Account = apps.get_model("mill", "MillAccount")
    c = apps.get_model("mill", "CompanyProfile").objects.first()
    if c and c.bank_account and not Account.objects.exists():
        Account.objects.create(name=c.bank_name or "Main account", holder=c.bank_holder, bank_name=c.bank_name,
                               account_no=c.bank_account)


class Migration(migrations.Migration):
    dependencies = [("mill", "0007_client_changes")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
