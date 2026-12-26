"""
Export probant des factures électroniques archivées, pour un stockage long terme.

Les sauvegardes de la base tournent (14 jours sur le Pi) ; la conservation
légale est de dix ans. Cette commande produit, pour une période, une archive
ZIP autoportante à déposer sur un support qui ne tourne pas (disque
d'archives, coffre, stockage objet avec verrouillage) :

    manifest.json   société, période, et pour chaque document : facture,
                    type, version, niveau de signature, SHA-256, date
    <société>/<facture>/<type>_v<version>.xml

Chaque document garde l'empreinte calculée à l'archivage : ``verify`` la
recalcule et revérifie la signature, sans la base.

    python manage.py export_einvoice_archive --from 2026-01-01 --to 2026-12-31 -o /mnt/archives/2026.zip
    python manage.py export_einvoice_archive --verify /mnt/archives/2026.zip
"""
import hashlib
import json
import re
import zipfile
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.billing.einvoice import xades
from apps.billing.einvoice.models import EInvoiceDocument


def _safe(value):
    return re.sub(r'[^\w\-]+', '_', value or 'sans_numero')


class Command(BaseCommand):
    help = "Exporte (ou vérifie) une archive ZIP probante des factures électroniques."

    def add_arguments(self, parser):
        parser.add_argument('--from', dest='date_from', type=date.fromisoformat)
        parser.add_argument('--to', dest='date_to', type=date.fromisoformat)
        parser.add_argument('--company', type=int, help='Identifiant de société (toutes par défaut)')
        parser.add_argument('-o', '--output', help='Fichier ZIP à produire')
        parser.add_argument('--verify', help='Vérifie une archive déjà produite')

    def handle(self, *args, **opts):
        if opts['verify']:
            return self.verify(opts['verify'])
        if not opts['output']:
            raise CommandError('Indiquez --output (ou --verify).')
        docs = EInvoiceDocument.objects.select_related('invoice', 'company').order_by('company_id', 'invoice_id',
                                                                                        'kind', 'version')
        if opts['date_from']:
            docs = docs.filter(created_at__date__gte=opts['date_from'])
        if opts['date_to']:
            docs = docs.filter(created_at__date__lte=opts['date_to'])
        if opts['company']:
            docs = docs.filter(company_id=opts['company'])

        entries, corrupted = [], []
        with zipfile.ZipFile(opts['output'], 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for doc in docs.iterator():
                if not doc.integrity_ok:
                    corrupted.append(doc.pk)
                    continue
                path = (f'{_safe(doc.company.tax_id)}/{_safe(doc.invoice.invoice_number)}/'
                        f'{doc.kind}_v{doc.version}.xml')
                archive.writestr(path, doc.content.encode('utf-8'))
                entries.append({
                    'path': path, 'id': doc.pk, 'company': doc.company.legal_name or doc.company.name,
                    'company_tax_id': doc.company.tax_id, 'invoice': doc.invoice.invoice_number,
                    'invoice_date': doc.invoice.invoice_date.isoformat(), 'kind': doc.kind,
                    'version': doc.version, 'signature_level': doc.signature_level, 'sha256': doc.sha256,
                    'archived_at': doc.created_at.isoformat(), 'retain_until': doc.retain_until.isoformat(),
                    'ttn_reference': doc.invoice.ttn_reference,
                })
            manifest = json.dumps({
                'generated_at': timezone.now().isoformat(),
                'period': [str(opts['date_from'] or ''), str(opts['date_to'] or '')],
                'count': len(entries), 'documents': entries,
            }, ensure_ascii=False, indent=2).encode('utf-8')
            archive.writestr('manifest.json', manifest)
        self.stdout.write(self.style.SUCCESS(
            f'{len(entries)} document(s) exporté(s) dans {opts["output"]} '
            f'(SHA-256 du manifeste : {hashlib.sha256(manifest).hexdigest()})'))
        if corrupted:
            raise CommandError(f'Documents dont l’empreinte ne correspond plus (non exportés) : {corrupted}')

    def verify(self, path):
        try:
            archive = zipfile.ZipFile(path)
            manifest = json.loads(archive.read('manifest.json'))
        except (OSError, KeyError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
            raise CommandError(f'Archive illisible : {exc}') from exc
        errors = []
        for entry in manifest['documents']:
            content = archive.read(entry['path'])
            if hashlib.sha256(content).hexdigest() != entry['sha256']:
                errors.append(f"{entry['path']} : empreinte différente")
                continue
            result = xades.verify(content)
            if not result.valid:
                errors.append(f"{entry['path']} : signature invalide ({'; '.join(result.errors)[:200]})")
        if errors:
            for error in errors:
                self.stderr.write(error)
            raise CommandError(f'{len(errors)} anomalie(s) sur {manifest["count"]} document(s).')
        self.stdout.write(self.style.SUCCESS(f'{manifest["count"]} document(s) intègres et signatures valides.'))
