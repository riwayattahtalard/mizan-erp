# backend/apps/ai/management/commands/ai_check.py
"""Diagnostic de l'assistant : le modèle choisit-il le bon outil ?

À relancer à chaque changement de modèle ou de machine d'inférence. Un petit
modèle peut très bien rédiger du français correct tout en appelant le mauvais
outil — ou aucun : c'est précisément ce que cette commande mesure.

    python manage.py ai_check
    python manage.py ai_check --question "quels passages sont en retard ?"
"""
from django.core.management.base import BaseCommand, CommandError

from apps.ai.agent import run_agent
from apps.ai.providers import AIUnavailable, ChatProvider
from apps.companies.models import Company

# Question → outil que l'on s'attend à voir appelé. C'est le cœur du test :
# la formulation est celle d'un dirigeant, pas celle de la documentation.
BATTERIE = [
    ("Combien mes clients me doivent en tout ?", 'factures_impayees'),
    ("Quel est mon chiffre d'affaires cette année ?", 'chiffre_affaires'),
    ("Est-ce que j'ai des déclarations fiscales en retard ?", 'echeances_fiscales'),
    ("Quels passages sont en retard cette semaine ?", 'passages'),
    ("Y a-t-il des articles en rupture de stock ?", 'alertes_stock'),
    ("Où en est mon pipeline commercial ?", 'pipeline_commercial'),
    ("Quand dois-je payer la TVA ?", 'echeances_fiscales'),
    ("Ai-je assez de trésorerie le mois prochain ?", 'tresorerie'),
    ("Pourquoi mes ventes ont baissé ce mois-ci ?", 'analyse_tendances_ca'),
    ("Retrouve-moi la facture du client de Sfax", 'recherche_intelligente'),
    ("Qui est en congé cette semaine ?", 'equipe_rh'),
    ("Quel chantier me fait perdre de l'argent ?", 'rentabilite_chantiers'),
    ("Combien je dois à mes fournisseurs ?", 'factures_fournisseurs'),
    ("Est-ce qu'il y a des choses que j'ai oubliées ?", 'anomalies'),
]


class Command(BaseCommand):
    help = "Vérifie que le moteur d'IA répond et choisit les bons outils."

    def add_arguments(self, parser):
        parser.add_argument('--company-id', type=int, help='Société à interroger (défaut : la première)')
        parser.add_argument('--question', help='Poser une seule question au lieu de la batterie')

    def handle(self, *args, **options):
        provider = ChatProvider()
        if not provider.configured:
            raise CommandError(
                "Assistant non configuré. Renseignez AI_BASE_URL et AI_MODEL dans l'environnement."
            )

        company_id = options.get('company_id')
        company = (Company.objects.filter(id=company_id).first() if company_id
                   else Company.objects.order_by('id').first())
        if not company:
            raise CommandError("Aucune société en base.")

        self.stdout.write(f"Moteur  : {provider.base_url}")
        self.stdout.write(f"Modèle  : {provider.model}")
        self.stdout.write(f"Société : {company.name}\n")

        if options.get('question'):
            self._ask(company, options['question'], attendu=None)
            return

        reussites = 0
        for question, attendu in BATTERIE:
            if self._ask(company, question, attendu):
                reussites += 1

        total = len(BATTERIE)
        self.stdout.write('')
        style = self.style.SUCCESS if reussites == total else self.style.WARNING
        self.stdout.write(style(f"Bon outil choisi : {reussites}/{total}"))
        if reussites < total:
            self.stdout.write(
                "Un score bas vient presque toujours du modèle, pas du code : "
                "essayez un modèle plus gros avant de retoucher les descriptions d'outils."
            )

    def _ask(self, company, question, attendu):
        self.stdout.write(self.style.HTTP_INFO(f"› {question}"))
        try:
            res = run_agent(company, question)
        except AIUnavailable as exc:
            self.stdout.write(self.style.ERROR(f"  ✗ {exc}"))
            return False

        outils = res['outils_utilises']
        ok = attendu is None or attendu in outils
        marque = '✓' if ok else '✗'
        style = self.style.SUCCESS if ok else self.style.ERROR
        detail = ', '.join(outils) or 'aucun outil'
        if attendu and not ok:
            detail += f" (attendu : {attendu})"
        self.stdout.write(style(f"  {marque} {detail}"))
        self.stdout.write(f"  {res['reponse'][:300] or '(réponse vide)'}\n")
        return ok
