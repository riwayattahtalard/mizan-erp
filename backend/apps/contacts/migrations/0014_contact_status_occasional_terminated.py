from django.db import migrations, models


def activate_customers(apps, schema_editor):
    """Tous les tiers clients (hors fournisseurs purs, archivés et anonymisés) passent en « Client actif »."""
    Contact = apps.get_model('contacts', 'Contact')
    (Contact.objects
     .exclude(status__in=['archived', 'customer'])
     .exclude(is_supplier=True, is_customer=False)
     .exclude(is_anonymized=True)
     .update(status='customer'))


class Migration(migrations.Migration):

    dependencies = [
        ('contacts', '0013_delete_contactnote'),
    ]

    operations = [
        migrations.AlterField(
            model_name='contact',
            name='status',
            field=models.CharField(choices=[('lead', 'Lead'), ('prospect', 'Prospect'), ('customer', 'Client actif'), ('occasional', 'Client ponctuel'), ('terminated', 'Client résilié'), ('inactive', 'Inactive'), ('archived', 'Archived')], default='lead', max_length=50),
        ),
        migrations.RunPython(activate_customers, migrations.RunPython.noop),
    ]
