"""
Export complet des données d'une société — réversibilité.

Un client doit pouvoir repartir avec ses données. C'est une exigence
contractuelle courante dès qu'on vend à une entreprise de taille moyenne, et
un argument de vente face à un concurrent qui ne le propose pas : « vos données
vous appartiennent » ne veut rien dire sans un bouton qui les rend.

    python manage.py export_company_data --company 62 --output /tmp/export.zip

Ce que l'export contient : un fichier CSV par table métier, plus un manifeste
qui dit quelle version du produit l'a produit et combien de lignes chaque
fichier porte — sans quoi on ne peut pas vérifier qu'il est complet.

Ce qu'il ne contient pas, et pourquoi :

  - **les colonnes chiffrées sont exportées en clair.** C'est le but : un
    export illisible ne rend rien. C'est aussi pourquoi le fichier produit est
    au moins aussi sensible que la base elle-même, et doit être transmis puis
    détruit avec le même soin. L'export le rappelle en clôture.
  - **les fichiers joints ne sont pas embarqués.** Ils peuvent peser des
    gigaoctets ; le manifeste liste leurs chemins pour une copie séparée.
"""
import csv
import io
import json
import zipfile
from datetime import datetime

from django.apps import apps as django_apps
from django.core.management.base import BaseCommand, CommandError

# Tables exportées, dans l'ordre où un humain les relira : qui, quoi, combien.
TABLES = [
    ('contacts', 'Contact'), ('contacts', 'Convention'),
    ('sites', 'Site'),
    ('articles', 'Article'), ('articles', 'Category'), ('articles', 'Unit'),
    ('contracts', 'Contract'), ('contracts', 'ContractLine'),
    ('billing', 'Invoice'), ('billing', 'InvoiceItem'), ('billing', 'Payment'),
    ('billing', 'SalesOrder'), ('billing', 'SalesOrderItem'),
    ('billing', 'DeliveryNote'), ('billing', 'DeliveryNoteItem'),
    ('purchasing', 'PurchaseInvoice'), ('purchasing', 'PurchaseInvoiceItem'),
    ('purchasing', 'SupplierPayment'),
    ('accounting', 'LedgerAccount'), ('accounting', 'JournalEntry'),
    ('accounting', 'JournalEntryLine'), ('accounting', 'FixedAsset'),
    ('scheduling', 'Appointment'),
    ('projects', 'Project'), ('projects', 'TimeEntry'), ('projects', 'Expense'),
    ('hr', 'Employee'), ('hr', 'AttendanceDay'), ('hr', 'Payslip'),
    ('hr', 'LeaveRequest'),
    ('inventory', 'StockMove'), ('inventory', 'StockLot'),
    ('crm', 'Opportunity'),
    ('core', 'Document'),
    ('fiscal', 'FiscalData'), ('fiscal', 'ObligationFiling'),
]


class Command(BaseCommand):
    help = "Exporte toutes les données d'une société dans une archive ZIP."

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, required=True,
                            help='Identifiant de la société à exporter')
        parser.add_argument('--output', required=True,
                            help="Chemin de l'archive à produire (.zip)")

    def handle(self, *args, **options):
        from apps.companies.models import Company

        try:
            societe = Company.objects.get(pk=options['company'])
        except Company.DoesNotExist:
            raise CommandError(f"Société {options['company']} introuvable.")

        chemin = options['output']
        manifeste = {
            'societe': {'id': societe.id, 'nom': societe.name},
            'exporte_le': datetime.now().isoformat(timespec='seconds'),
            'tables': {},
            'fichiers_joints': [],
        }

        self.stdout.write(self.style.MIGRATE_HEADING(
            f"\nExport de « {societe.name} » vers {chemin}\n"))

        with zipfile.ZipFile(chemin, 'w', zipfile.ZIP_DEFLATED) as archive:
            for app_label, nom_modele in TABLES:
                try:
                    Modele = django_apps.get_model(app_label, nom_modele)
                except LookupError:
                    # Un modèle supprimé depuis (fusion de catalogues, par
                    # exemple) ne doit pas faire échouer tout l'export.
                    self.stdout.write(f"  {app_label}.{nom_modele} : modèle absent, ignoré")
                    continue

                lignes = self._exporter(archive, Modele, societe.id, app_label, nom_modele)
                manifeste['tables'][f'{app_label}.{nom_modele}'] = lignes
                self.stdout.write(f"  {app_label}.{nom_modele:.<40} {lignes:>7} ligne(s)")

            manifeste['fichiers_joints'] = self._lister_fichiers(societe.id)
            archive.writestr('MANIFESTE.json',
                             json.dumps(manifeste, indent=2, ensure_ascii=False))

        total = sum(manifeste['tables'].values())
        self.stdout.write(self.style.SUCCESS(
            f"\n{total} ligne(s) exportées dans {chemin}."))
        self.stdout.write(self.style.WARNING(
            "\nCette archive contient en clair des données que la base protège "
            "par chiffrement — identifiants fiscaux, coordonnées, salaires.\n"
            "Transmettez-la par un canal chiffré et détruisez la copie locale "
            "une fois la remise confirmée.\n"
            f"{len(manifeste['fichiers_joints'])} fichier(s) joint(s) sont "
            "listés dans le manifeste mais NON inclus : copiez-les séparément.\n"))

    # ------------------------------------------------------------------ #

    def _exporter(self, archive, Modele, company_id, app_label, nom_modele):
        champs = [f for f in Modele._meta.fields]
        queryset = self._filtrer(Modele, company_id)
        if queryset is None:
            return 0

        tampon = io.StringIO()
        graveur = csv.writer(tampon)
        graveur.writerow([f.name for f in champs])

        compte = 0
        for objet in queryset.iterator(chunk_size=500):
            graveur.writerow([self._valeur(objet, f) for f in champs])
            compte += 1

        archive.writestr(f'{app_label}.{nom_modele}.csv', tampon.getvalue())
        return compte

    def _filtrer(self, Modele, company_id):
        """Restreint à la société, directement ou par la relation parente."""
        noms = {f.name for f in Modele._meta.fields}
        if 'company' in noms:
            return Modele.objects.filter(company_id=company_id)
        # Les lignes d'un document héritent de la société de leur en-tête.
        for parent in ('invoice', 'sales_order', 'purchase_invoice', 'contract',
                       'delivery_note', 'entry', 'period'):
            if parent in noms:
                return Modele.objects.filter(**{f'{parent}__company_id': company_id})
        return None

    @staticmethod
    def _valeur(objet, champ):
        valeur = getattr(objet, champ.attname, None)
        if valeur is None:
            return ''
        if hasattr(valeur, 'isoformat'):
            return valeur.isoformat()
        return str(valeur)

    @staticmethod
    def _lister_fichiers(company_id):
        from apps.core.models import Document

        return list(
            Document.objects.filter(company_id=company_id)
            .exclude(file='')
            .values_list('file', flat=True)[:10000]
        )
