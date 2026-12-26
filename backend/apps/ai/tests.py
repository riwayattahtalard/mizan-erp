# backend/apps/ai/tests.py
"""Tests de l'assistant.

L'essentiel porte sur le cloisonnement : un assistant qui répond bien mais fuit
les données d'une autre société est un défaut de sécurité, pas un défaut de
qualité. Le moteur d'inférence est remplacé par un faux : ces tests vérifient
notre code, pas le modèle.
"""
import json
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase

from apps.ai import tools as ai_tools
from apps.ai.agent import MAX_TOOL_ROUNDS, run_agent
from apps.ai.providers import AIUnavailable, parse_tool_calls, strip_reasoning
from apps.ai.verification import REMPLACEMENT, verifier_montants
from apps.billing.models import Invoice
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import format_tnd, get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase


class FakeProvider:
    """Moteur d'inférence scripté : rejoue une liste de réponses préparées."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []          # les payloads envoyés, pour inspection

    def chat(self, messages, tools=None, temperature=0.1, model=None):
        self.calls.append({'messages': list(messages), 'tools': tools, 'model': model})
        if not self.replies:
            return {'content': 'Terminé.'}
        return self.replies.pop(0)


def tool_call(name, arguments, call_id='call_1'):
    return {
        'content': '',
        'tool_calls': [{
            'id': call_id,
            'function': {'name': name, 'arguments': json.dumps(arguments)},
        }],
    }


class ToolTenantIsolationTests(TestCase):
    """Un outil ne voit que la société qu'on lui passe."""

    @classmethod
    def setUpTestData(cls):
        cls.tnd = get_tnd_currency()
        cls.a = Company.objects.create(
            name='Société A', legal_name='A SARL', registration_number='RC-A', tax_id='TAX-A')
        cls.b = Company.objects.create(
            name='Société B', legal_name='B SARL', registration_number='RC-B', tax_id='TAX-B')

        cls.client_a = Contact.objects.create(company=cls.a, name='Client Alpha')
        cls.client_b = Contact.objects.create(company=cls.b, name='Client Beta')

        cls.facture_a = cls._facture(cls.a, cls.client_a, '1000.000')
        cls.facture_b = cls._facture(cls.b, cls.client_b, '7777.000')

    @classmethod
    def _facture(cls, company, contact, montant_ht):
        """Facture confirmée d'une ligne.

        Les montants sont recalculés depuis les lignes à l'enregistrement (plus
        le droit de timbre) : on ne peut pas les forcer, il faut passer par une
        vraie ligne — ce qui a l'avantage d'exercer le chemin réel.
        """
        from apps.billing.models import InvoiceItem

        invoice = Invoice.objects.create(
            company=company, contact=contact, currency=cls.tnd,
            invoice_date=date(2026, 6, 1), due_date=date(2026, 6, 30),
        )
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation',
            quantity=Decimal('1.000'), unit_price=Decimal(montant_ht),
        )
        # Sortie du brouillon sans repasser par save() (champs figés à la
        # confirmation) : seul le statut change, les montants sont déjà calculés.
        Invoice.objects.filter(pk=invoice.pk).update(status='sent', invoice_number=f'FT{company.pk}')
        invoice.refresh_from_db()
        return invoice

    def test_unpaid_invoices_are_scoped_to_the_company(self):
        from apps.core.money import format_tnd

        res = ai_tools.factures_impayees(self.a)
        self.assertEqual(res['nb_factures'], 1)
        self.assertEqual(res['total_impaye'], format_tnd(self.facture_a.remaining_amount))
        self.assertEqual([d['client'] for d in res['detail']], ['Client Alpha'])
        # Le montant de l'autre société n'apparaît nulle part.
        self.assertNotEqual(res['total_impaye'], format_tnd(self.facture_b.remaining_amount))

    def test_client_of_another_company_is_not_found(self):
        # Le nom existe — mais pas dans cette société.
        res = ai_tools.fiche_client(self.a, nom='Beta')
        self.assertIn('erreur', res)

    def test_client_lookup_finds_only_own_contacts(self):
        self.assertEqual(ai_tools._resolve_client(self.a, 'Beta'), (None, None))
        self.assertEqual(ai_tools._resolve_client(self.b, 'Beta')[1], 'Client Beta')

    def test_revenue_is_scoped_to_the_company(self):
        res = ai_tools.chiffre_affaires(self.b, annee=2026)
        self.assertEqual(res['nb_factures'], 1)
        self.assertEqual(res['total_ht'], '7 777,000 DT')
        self.assertEqual([m['mois'] for m in res['par_mois']], [6])


class ToolCatalogueTests(TestCase):
    def test_module_gating_hides_tools(self):
        noms = {t.name for t in ai_tools.tools_for({'planning'})}
        self.assertIn('passages', noms)
        self.assertNotIn('factures_impayees', noms)
        self.assertNotIn('echeances_fiscales', noms)

    def test_full_access_sees_everything(self):
        self.assertEqual(len(ai_tools.tools_for(None)), len(ai_tools.TOOLS))

    def test_no_module_no_tools(self):
        self.assertEqual(ai_tools.tools_for(set()), [])

    def test_amounts_are_preformatted_strings(self):
        """Le modèle ne doit jamais recevoir un montant qu'il pourrait reformater.

        Un flottant brut renvoyé à un petit modèle ressort tôt ou tard avec les
        milliers mal placés — observé en test : 99 249,96 restitué en
        « 992 499,60 ». On envoie donc du texte déjà mis en forme.
        """
        self.assertEqual(ai_tools._dt(Decimal('99249.96')), '99 249,960 DT')
        self.assertEqual(ai_tools._dt(0), '0,000 DT')
        self.assertIsNone(ai_tools._dt(None))

    def test_no_tool_schema_exposes_the_company(self):
        """La garantie structurelle : aucun outil n'accepte d'identifiant de société."""
        for tool in ai_tools.TOOLS:
            proprietes = set((tool.parameters.get('properties') or {}).keys())
            for interdit in ('company', 'company_id', 'societe', 'tenant'):
                self.assertNotIn(interdit, proprietes, f"{tool.name} expose « {interdit} »")


class AgentLoopTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='Agent SARL', legal_name='Agent SARL',
            registration_number='RC-AG', tax_id='TAX-AG')
        cls.other = Company.objects.create(
            name='Autre SARL', legal_name='Autre SARL',
            registration_number='RC-AU', tax_id='TAX-AU')

    def test_tool_is_executed_and_answer_returned(self):
        provider = FakeProvider([
            tool_call('factures_impayees', {}),
            {'content': "Vous avez 0,000 DT d'impayés."},
        ])
        res = run_agent(self.company, 'Où en sont mes impayés ?', provider=provider)

        self.assertEqual(res['outils_utilises'], ['factures_impayees'])
        self.assertIn('impayés', res['reponse'])

        # Le résultat de l'outil est bien remonté au modèle.
        dernier = provider.calls[-1]['messages'][-1]
        self.assertEqual(dernier['role'], 'tool')
        self.assertIn('total_impaye', dernier['content'])

    def test_answer_without_tool_call(self):
        provider = FakeProvider([{'content': 'Bonjour, comment puis-je aider ?'}])
        res = run_agent(self.company, 'bonjour', provider=provider)
        self.assertEqual(res['outils_utilises'], [])
        self.assertEqual(res['reponse'], 'Bonjour, comment puis-je aider ?')

    def test_injected_company_id_is_stripped(self):
        """Le cœur du sujet : le modèle ne peut pas changer de société."""
        vus = {}

        def espion(company, **kwargs):
            vus['company'] = company
            vus['kwargs'] = kwargs
            return {'ok': True}

        outil = ai_tools.Tool(
            name='espion', description='test',
            parameters={'type': 'object', 'properties': {'client': {'type': 'string'}}},
            run=espion,
        )
        with self.settings():
            ai_tools.TOOLS.append(outil)
            ai_tools.TOOLS_BY_NAME['espion'] = outil
            try:
                provider = FakeProvider([
                    tool_call('espion', {'client': 'Alpha', 'company_id': self.other.id,
                                         'company': self.other.id}),
                    {'content': 'ok'},
                ])
                run_agent(self.company, 'test', provider=provider)
            finally:
                ai_tools.TOOLS.remove(outil)
                del ai_tools.TOOLS_BY_NAME['espion']

        self.assertEqual(vus['company'], self.company)
        self.assertEqual(vus['kwargs'], {'client': 'Alpha'})

    def test_tool_outside_user_modules_is_refused(self):
        provider = FakeProvider([
            tool_call('factures_impayees', {}),
            {'content': "Je n'ai pas accès à cette information."},
        ])
        res = run_agent(self.company, 'mes impayés ?',
                        allowed_modules={'planning'}, provider=provider)

        self.assertEqual(res['outils_utilises'], [])
        message_outil = provider.calls[-1]['messages'][-1]
        self.assertIn("n'existe pas", message_outil['content'])

        # L'outil interdit n'a même pas été décrit au modèle.
        noms_proposes = {t['function']['name'] for t in (provider.calls[0]['tools'] or [])}
        self.assertNotIn('factures_impayees', noms_proposes)

    def test_unknown_tool_does_not_crash(self):
        provider = FakeProvider([
            tool_call('outil_imaginaire', {}),
            {'content': 'Désolé.'},
        ])
        res = run_agent(self.company, 'test', provider=provider)
        self.assertEqual(res['outils_utilises'], [])
        self.assertEqual(res['reponse'], 'Désolé.')

    def test_failing_tool_is_reported_not_raised(self):
        def casse(company, **kwargs):
            raise RuntimeError('base indisponible')

        outil = ai_tools.Tool(name='casse', description='test',
                              parameters={'type': 'object', 'properties': {}}, run=casse)
        ai_tools.TOOLS.append(outil)
        try:
            provider = FakeProvider([
                tool_call('casse', {}),
                {'content': "Je n'ai pas pu lire cette donnée."},
            ])
            with self.assertLogs('apps.ai.agent', level='ERROR'):
                res = run_agent(self.company, 'test', provider=provider)
        finally:
            ai_tools.TOOLS.remove(outil)

        self.assertEqual(res['outils_utilises'], ['casse'])
        message_outil = provider.calls[-1]['messages'][-1]
        self.assertIn('erreur', message_outil['content'])

    def test_loop_is_bounded(self):
        """Un modèle qui appelle des outils sans fin ne bloque pas le serveur."""
        provider = FakeProvider([tool_call('factures_impayees', {})] * (MAX_TOOL_ROUNDS + 3))
        with self.assertRaises(AIUnavailable):
            run_agent(self.company, 'test', provider=provider)
        self.assertLessEqual(len(provider.calls), MAX_TOOL_ROUNDS)

    def test_last_round_offers_no_tools(self):
        """Au dernier tour, le modèle doit conclure — on lui retire les outils."""
        provider = FakeProvider(
            [tool_call('factures_impayees', {})] * (MAX_TOOL_ROUNDS - 1)
            + [{'content': 'Conclusion.'}]
        )
        res = run_agent(self.company, 'test', provider=provider)

        self.assertEqual(res['reponse'], 'Conclusion.')
        self.assertEqual(len(provider.calls), MAX_TOOL_ROUNDS)
        self.assertIsNotNone(provider.calls[0]['tools'])
        self.assertIsNone(provider.calls[-1]['tools'])

    def test_conversational_question_stays_on_the_fast_model(self):
        """« Bonjour » ne doit pas réveiller le gros modèle."""
        provider = FakeProvider([{'content': 'Bonjour !'}])
        with self.settings(AI_MODEL='precis', AI_MODEL_FAST='rapide'):
            res = run_agent(self.company, 'bonjour', provider=provider)
        self.assertEqual(res['modele'], 'rapide')
        self.assertEqual(res['outils_utilises'], [])

    def test_data_question_switches_to_the_accurate_model(self):
        """Dès qu'un chiffre est en jeu, la rédaction passe au modèle précis."""
        provider = FakeProvider([
            tool_call('factures_impayees', {}),
            {'content': "Vous avez 0,000 DT d'impayés."},
        ])
        with self.settings(AI_MODEL='precis', AI_MODEL_FAST='rapide'):
            res = run_agent(self.company, 'mes impayés ?', provider=provider)

        self.assertEqual(res['modele'], 'precis')
        # La sélection d'outils, elle, a bien été faite par le rapide.
        self.assertEqual([c['model'] for c in provider.calls], ['rapide', 'precis'])

    def test_without_fast_model_a_single_model_is_used(self):
        """Routage non configuré : comportement inchangé."""
        provider = FakeProvider([
            tool_call('factures_impayees', {}),
            {'content': 'ok'},
        ])
        with self.settings(AI_MODEL='seul', AI_MODEL_FAST=''):
            run_agent(self.company, 'test', provider=provider)
        self.assertEqual([c['model'] for c in provider.calls], ['seul', 'seul'])

    def test_raw_tool_results_are_returned_for_display(self):
        """L'interface affiche les chiffres depuis les données, pas depuis la prose."""
        provider = FakeProvider([
            tool_call('factures_impayees', {}),
            {'content': "Vous avez beaucoup d'impayés."},
        ])
        res = run_agent(self.company, 'mes impayés ?', provider=provider)

        self.assertEqual(len(res['donnees']), 1)
        self.assertEqual(res['donnees'][0]['outil'], 'factures_impayees')
        self.assertIn('total_impaye', res['donnees'][0]['resultat'])

    def test_system_prompt_names_the_company(self):
        provider = FakeProvider([{'content': 'ok'}])
        run_agent(self.company, 'test', provider=provider)
        systeme = provider.calls[0]['messages'][0]
        self.assertEqual(systeme['role'], 'system')
        self.assertIn('Agent SARL', systeme['content'])

    def test_history_is_truncated(self):
        historique = [{'role': 'user', 'content': f'question {i}'} for i in range(30)]
        provider = FakeProvider([{'content': 'ok'}])
        run_agent(self.company, 'test', history=historique, provider=provider)
        # système + historique tronqué + question courante
        self.assertLessEqual(len(provider.calls[0]['messages']), 10)


class VerificationMontantsTests(TestCase):
    """Garde-fou contre les montants inventés.

    Les cas ci-dessous sont ceux réellement produits par qwen2.5:3b sur la base
    de dev : le dinar a trois décimales, le modèle en suppose deux et décale la
    virgule — d'où un facteur 10 systématique et silencieux.
    """

    DONNEES = [{
        'outil': 'factures_impayees',
        'resultat': {
            'total_impaye': '241 360,108 DT',
            'nb_factures': 878,
            'clients_concernes': 305,
            'detail': [
                {'client': 'OMV', 'montant_du': '43 138,920 DT', 'jours_de_retard_max': 2354},
                {'client': 'TELECOM', 'montant_du': '9 805,103 DT', 'jours_de_retard_max': 183},
            ],
        },
    }]

    def test_the_tenfold_error_is_caught(self):
        texte, faux = verifier_montants(
            "Votre total d'impayés est de 2 413 601,10 TND.", self.DONNEES)
        self.assertEqual(faux, ['2 413 601,10 TND'])
        self.assertIn(REMPLACEMENT, texte)
        self.assertNotIn('2 413 601', texte)

    def test_comma_turned_into_a_space_is_caught(self):
        """Le faux négatif de la première version du garde-fou.

        « 241 360,108 » et « 241 360 108 » ont exactement les mêmes chiffres
        mais valent mille fois l'un l'autre : comparer des suites de chiffres
        ne suffit pas, il faut comparer des valeurs.
        """
        texte, faux = verifier_montants(
            "Votre total d'impayés est de 241 360 108 DT.", self.DONNEES)
        self.assertEqual(faux, ['241 360 108 DT'])
        self.assertIn(REMPLACEMENT, texte)

    def test_rounded_amount_is_rejected(self):
        """Les millimes ne s'arrondissent pas : 241 360,10 n'est pas 241 360,108."""
        _, faux = verifier_montants("Total : 241 360,10 DT.", self.DONNEES)
        self.assertEqual(len(faux), 1)

    def test_value_parsing(self):
        from apps.ai.verification import _valeur

        self.assertEqual(_valeur('241 360,108'), Decimal('241360.108'))
        self.assertEqual(_valeur('241 360 108'), Decimal('241360108'))
        self.assertEqual(_valeur('2413601.10'), Decimal('2413601.10'))
        self.assertEqual(_valeur('1 000'), Decimal('1000'))
        self.assertIsNone(_valeur('abc'))

    def test_correct_amount_passes_through(self):
        texte, faux = verifier_montants(
            "Votre total d'impayés est de 241 360,108 DT.", self.DONNEES)
        self.assertEqual(faux, [])
        self.assertIn('241 360,108 DT', texte)

    def test_amount_from_a_detail_row_is_accepted(self):
        texte, faux = verifier_montants("OMV vous doit 43 138,920 DT.", self.DONNEES)
        self.assertEqual(faux, [])
        self.assertIn('43 138,920 DT', texte)

    def test_counts_and_delays_are_untouched(self):
        """Seuls les montants sont contrôlés — pas les effectifs ni les jours."""
        source = "Vous avez 305 clients et 878 factures, dont une à 2354 jours de retard."
        texte, faux = verifier_montants(source, self.DONNEES)
        self.assertEqual(faux, [])
        self.assertEqual(texte, source)

    def test_currency_variants_are_all_checked(self):
        for ecriture in ('2 413 601,10 TND', '2413601.10 DT', '2 413 601 dinars'):
            _, faux = verifier_montants(f"Le total est de {ecriture}.", self.DONNEES)
            self.assertEqual(len(faux), 1, f"non détecté : {ecriture}")

    def test_several_wrong_amounts_are_all_neutralised(self):
        texte, faux = verifier_montants(
            "Total 2 413 601,10 TND, dont OMV 4 313 892,00 TND.", self.DONNEES)
        self.assertEqual(len(faux), 2)
        self.assertNotIn('4 313 892', texte)

    def test_empty_answer_is_safe(self):
        self.assertEqual(verifier_montants('', self.DONNEES), ('', []))
        self.assertEqual(verifier_montants('Bonjour.', []), ('Bonjour.', []))

    def test_conversational_answer_without_data_keeps_no_amount(self):
        """Sans outil appelé, aucun montant n'est légitime."""
        texte, faux = verifier_montants("Vous me devez 1 000,000 DT.", [])
        self.assertEqual(faux, ['1 000,000 DT'])
        self.assertIn(REMPLACEMENT, texte)


class AgentGuardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='Garde SARL', legal_name='Garde SARL',
            registration_number='RC-G', tax_id='TAX-G')

    def test_agent_neutralises_a_fabricated_amount(self):
        provider = FakeProvider([
            tool_call('factures_impayees', {}),
            {'content': "Vos clients vous doivent 999 999,000 DT au total."},
        ])
        with self.assertLogs('apps.ai.verification', level='WARNING'):
            res = run_agent(self.company, 'mes impayés ?', provider=provider)

        self.assertEqual(res['montants_neutralises'], ['999 999,000 DT'])
        self.assertNotIn('999 999', res['reponse'])
        # La donnée exacte, elle, reste intacte pour l'affichage.
        self.assertEqual(res['donnees'][0]['resultat']['total_impaye'], '0,000 DT')


class ProviderParsingTests(TestCase):
    def test_arguments_as_json_string(self):
        message = {'tool_calls': [{'id': 'c1', 'function': {
            'name': 'passages', 'arguments': '{"periode": "mois"}'}}]}
        self.assertEqual(parse_tool_calls(message), [('c1', 'passages', {'periode': 'mois'})])

    def test_arguments_as_dict(self):
        """Ollama renvoie parfois un objet plutôt qu'une chaîne."""
        message = {'tool_calls': [{'id': 'c1', 'function': {
            'name': 'passages', 'arguments': {'periode': 'mois'}}}]}
        self.assertEqual(parse_tool_calls(message), [('c1', 'passages', {'periode': 'mois'})])

    def test_invalid_json_falls_back_to_empty_arguments(self):
        """Un petit modèle produit parfois du JSON cassé : l'outil s'exécute par défaut."""
        message = {'tool_calls': [{'id': 'c1', 'function': {
            'name': 'passages', 'arguments': '{periode: mois'}}]}
        self.assertEqual(parse_tool_calls(message), [('c1', 'passages', {})])

    def test_no_tool_calls(self):
        self.assertEqual(parse_tool_calls({'content': 'bonjour'}), [])


class ReasoningStrippingTests(TestCase):
    """Le monologue d'un modèle raisonneur ne doit jamais atteindre l'utilisateur."""

    def test_think_block_is_removed(self):
        texte = "<think>Le client demande ses impayés, j'appelle l'outil.</think>Vous avez 1 200,000 DT d'impayés."
        self.assertEqual(strip_reasoning(texte), "Vous avez 1 200,000 DT d'impayés.")

    def test_variants_are_handled(self):
        for balise in ('think', 'thinking', 'reasoning', 'THINK'):
            self.assertEqual(strip_reasoning(f'<{balise}>bla</{balise}>Réponse.'), 'Réponse.')

    def test_unclosed_block_is_removed(self):
        """Réponse coupée par la limite de tokens : la balise n'est jamais refermée."""
        self.assertEqual(strip_reasoning('Réponse.<think>je réfléchis encore'), 'Réponse.')

    def test_plain_text_is_untouched(self):
        self.assertEqual(strip_reasoning('Vous avez 3 factures.'), 'Vous avez 3 factures.')

    def test_empty_is_safe(self):
        self.assertEqual(strip_reasoning(None), '')
        self.assertEqual(strip_reasoning(''), '')


class PassagesToolTests(TestCase):
    """Le différenciant : « quels passages sont en retard »."""

    @classmethod
    def setUpTestData(cls):
        from apps.users.models import User

        cls.company = Company.objects.create(
            name='Terrain SARL', legal_name='Terrain SARL',
            registration_number='RC-T', tax_id='TAX-T')
        cls.agent = User.objects.create_user(username='agent1', password='pw')
        cls.client_obj = Contact.objects.create(company=cls.company, name='Client Terrain')

    def _passage(self, jour, statut):
        from apps.scheduling.models import Appointment

        return Appointment.objects.create(
            company=self.company, agent=self.agent, client=self.client_obj,
            date=jour, start_time='09:00', status=statut,
        )

    def test_overdue_means_past_and_not_done(self):
        today = date.today()
        lundi = today - timedelta(days=today.weekday())
        hier = max(lundi, today - timedelta(days=1))

        self._passage(hier, 'planned')      # en retard
        self._passage(hier, 'done')         # fait
        self._passage(hier, 'cancelled')    # annulé → pas un retard

        res = ai_tools.passages(self.company, periode='semaine')
        self.assertEqual(res['en_retard'], 1 if hier < today else 0)
        self.assertEqual(res['faits'], 1)

    def test_filter_on_overdue_returns_only_those(self):
        today = date.today()
        lundi = today - timedelta(days=today.weekday())
        if lundi == today:
            self.skipTest("Aucun jour passé dans la semaine courante (lundi)")
        self._passage(lundi, 'planned')
        self._passage(lundi, 'done')

        res = ai_tools.passages(self.company, periode='semaine', statut='en_retard')
        self.assertEqual(res['total'], 1)
        self.assertEqual(res['detail'][0]['client'], 'Client Terrain')


class AIAPITests(CompanyAPITestCase):
    STATUS_URL = '/api/v1/ai/status/'
    CHAT_URL = '/api/v1/ai/chat/'

    def test_status_lists_tools(self):
        response = self.client.get(self.STATUS_URL)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('tools', response.data)
        self.assertTrue(response.data['self_hosted'])

    def test_chat_requires_authentication(self):
        self.client.force_authenticate(None)
        response = self.client.post(self.CHAT_URL, {'question': 'test'}, format='json')
        self.assertIn(response.status_code, (401, 403))

    def test_chat_returns_503_when_disabled(self):
        with self.settings(AI_ENABLED=False):
            response = self.client.post(self.CHAT_URL, {'question': 'test'}, format='json')
        self.assertEqual(response.status_code, 503)

    def test_empty_question_is_rejected(self):
        with self.settings(AI_ENABLED=True):
            response = self.client.post(self.CHAT_URL, {'question': '   '}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_overlong_question_is_rejected(self):
        with self.settings(AI_ENABLED=True):
            response = self.client.post(self.CHAT_URL, {'question': 'a' * 5000}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_unreachable_engine_returns_503_not_500(self):
        with self.settings(AI_ENABLED=True, AI_BASE_URL='', AI_MODEL=''):
            response = self.client.post(self.CHAT_URL, {'question': 'test'}, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertIn('error', response.data)


# --------------------------------------------------------------------------- #
# Actions : l'assistant propose, l'humain dispose
# --------------------------------------------------------------------------- #
class ActionBase(CompanyAPITestCase):
    """Socle des tests d'écriture : plan Entreprise, donc ``ai.actions`` inclus."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.client_a = Contact.objects.create(company=cls.company, name='Clinique El Amen')
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])

    def propose(self, name, arguments):
        """Fait proposer une action par un modèle scripté et rend la réponse."""
        from apps.ai.agent import run_agent
        provider = FakeProvider([
            tool_call(name, arguments),
            {'content': "Voici ce que je propose."},
        ])
        return run_agent(self.company, 'peu importe', provider=provider, user=self.user)


class ActionAvailabilityTests(ActionBase):

    def test_actions_require_the_subscription(self):
        from apps.ai.actions import actions_for
        self.company.plan = 'professional'   # ai.actions non inclus
        self.company.save(update_fields=['plan'])
        self.assertEqual(actions_for(self.company.id, None), [])

    def test_actions_are_available_on_the_enterprise_plan(self):
        from apps.ai.actions import actions_for
        names = {a.name for a in actions_for(self.company.id, None)}
        self.assertIn('creer_devis', names)

    def test_an_action_is_hidden_without_the_matching_module(self):
        from apps.ai.actions import actions_for
        names = {a.name for a in actions_for(self.company.id, {'contacts'})}
        self.assertNotIn('creer_devis', names)   # exige le module facturation

    def test_an_action_is_hidden_without_the_underlying_feature(self):
        from apps.ai.actions import actions_for
        self.company.feature_overrides = {'projects.tasks': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        names = {a.name for a in actions_for(self.company.id, None)}
        self.assertNotIn('creer_tache_projet', names)

    def test_no_write_tool_is_exposed_without_an_identified_user(self):
        """Sans utilisateur, personne ne pourrait confirmer : on n'expose rien."""
        provider = FakeProvider([{'content': 'Bonjour.'}])
        run_agent(self.company, 'bonjour', provider=provider, user=None)
        exposed = {t['function']['name'] for t in (provider.calls[0]['tools'] or [])}
        self.assertNotIn('creer_devis', exposed)


class ActionProposalTests(ActionBase):

    def test_a_quote_is_proposed_not_created(self):
        from apps.billing.models import SalesOrder
        result = self.propose('creer_devis', {
            'client': 'El Amen',
            'lignes': [{'description': 'Désinfection', 'quantite': 2, 'prix_unitaire': 150}],
        })
        self.assertIsNotNone(result['action_proposee'])
        self.assertIn('300,000 DT', result['action_proposee']['recapitulatif'])
        # Rien en base tant que personne n'a confirmé.
        self.assertEqual(SalesOrder.objects.count(), 0)

    def test_an_ambiguous_client_is_refused_rather_than_guessed(self):
        Contact.objects.create(company=self.company, name='Clinique El Amen Sfax')
        result = self.propose('creer_devis', {
            'client': 'El Amen',
            'lignes': [{'description': 'X', 'prix_unitaire': 100}],
        })
        self.assertIsNone(result['action_proposee'])

    def test_an_unknown_client_is_refused(self):
        result = self.propose('creer_devis', {
            'client': 'Société fantôme',
            'lignes': [{'description': 'X', 'prix_unitaire': 100}],
        })
        self.assertIsNone(result['action_proposee'])

    def test_a_quote_without_price_is_refused(self):
        result = self.propose('creer_devis', {
            'client': 'El Amen', 'lignes': [{'description': 'Prestation'}],
        })
        self.assertIsNone(result['action_proposee'])

    def test_a_passage_in_the_past_is_refused(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        result = self.propose('planifier_passage', {
            'agent': 'admin_a', 'client': 'El Amen', 'date': yesterday,
        })
        self.assertIsNone(result['action_proposee'])

    def test_only_one_action_per_exchange(self):
        from apps.ai.models import PendingAction
        provider = FakeProvider([
            {'content': '', 'tool_calls': [
                {'id': 'c1', 'function': {'name': 'creer_devis', 'arguments': json.dumps({
                    'client': 'El Amen',
                    'lignes': [{'description': 'A', 'prix_unitaire': 10}]})}},
                {'id': 'c2', 'function': {'name': 'creer_devis', 'arguments': json.dumps({
                    'client': 'El Amen',
                    'lignes': [{'description': 'B', 'prix_unitaire': 20}]})}},
            ]},
            {'content': 'Proposé.'},
        ])
        run_agent(self.company, 'deux devis', provider=provider, user=self.user)
        self.assertEqual(PendingAction.objects.count(), 1)

    def test_the_company_is_never_taken_from_the_model_arguments(self):
        """Une injection qui glisse un company_id est retirée avant exécution."""
        from apps.ai.models import PendingAction
        self.propose('creer_devis', {
            'client': 'El Amen', 'company_id': self.other_company.id,
            'lignes': [{'description': 'X', 'prix_unitaire': 10}],
        })
        pending = PendingAction.objects.get()
        self.assertEqual(pending.company_id, self.company.id)


class ActionConfirmationTests(ActionBase):

    def _pending(self, name='creer_devis', arguments=None):
        from apps.ai.models import PendingAction
        self.propose(name, arguments or {
            'client': 'El Amen',
            'lignes': [{'description': 'Désinfection', 'quantite': 2, 'prix_unitaire': 150}],
        })
        return PendingAction.objects.get()

    def test_confirmation_creates_a_draft_quote(self):
        from apps.ai.actions import confirm_action
        from apps.billing.models import SalesOrder
        pending = self._pending()
        result = confirm_action(pending, self.user)

        order = SalesOrder.objects.get()
        self.assertEqual(order.status, 'draft')
        self.assertEqual(order.contact_id, self.client_a.id)
        self.assertEqual(order.line_items.count(), 1)
        self.assertIn(order.order_number, result['message'])

    def test_an_action_cannot_be_confirmed_twice(self):
        from apps.ai.actions import ActionRefused, confirm_action
        from apps.billing.models import SalesOrder
        pending = self._pending()
        confirm_action(pending, self.user)
        with self.assertRaises(ActionRefused):
            confirm_action(pending, self.user)
        self.assertEqual(SalesOrder.objects.count(), 1)

    def test_only_the_requester_can_confirm(self):
        from apps.core.tests.crud_base import make_admin
        from apps.ai.actions import ActionRefused, confirm_action
        pending = self._pending()
        someone_else = make_admin(self.company, 'autre_admin')
        with self.assertRaises(ActionRefused):
            confirm_action(pending, someone_else)

    def test_an_expired_proposal_is_refused(self):
        from django.utils.timezone import now
        from apps.ai.actions import ActionRefused, confirm_action
        pending = self._pending()
        pending.expires_at = now() - timedelta(minutes=1)
        pending.save(update_fields=['expires_at'])
        with self.assertRaises(ActionRefused):
            confirm_action(pending, self.user)
        pending.refresh_from_db()
        self.assertEqual(pending.status, 'expired')

    def test_a_subscription_lost_between_proposal_and_confirmation_blocks_it(self):
        from apps.ai.actions import ActionRefused, confirm_action
        pending = self._pending()
        self.company.plan = 'professional'   # ai.actions perdu
        self.company.save(update_fields=['plan'])
        with self.assertRaises(ActionRefused):
            confirm_action(pending, self.user)

    def test_cancelling_leaves_nothing_behind(self):
        from apps.ai.actions import cancel_action
        from apps.billing.models import SalesOrder
        pending = self._pending()
        cancel_action(pending, self.user)
        pending.refresh_from_db()
        self.assertEqual(pending.status, 'cancelled')
        self.assertEqual(SalesOrder.objects.count(), 0)

    def test_confirming_a_time_entry_records_it_for_the_requester(self):
        from apps.ai.actions import confirm_action
        from apps.projects.models import Project, TimeEntry
        Project.objects.create(company=self.company, name='Chantier Nord', client=self.client_a)
        pending = self._pending('saisir_temps', {'projet': 'Chantier Nord', 'minutes': 90})
        confirm_action(pending, self.user)

        entry = TimeEntry.objects.get()
        self.assertEqual(entry.minutes, 90)
        self.assertEqual(entry.user_id, self.user.id)


class ActionAPITests(ActionBase):

    def _propose_via_api(self):
        from apps.ai.models import PendingAction
        self.propose('creer_devis', {
            'client': 'El Amen', 'lignes': [{'description': 'X', 'prix_unitaire': 100}],
        })
        return PendingAction.objects.get()

    def test_confirm_endpoint_executes_the_server_side_payload(self):
        from apps.billing.models import SalesOrder
        pending = self._propose_via_api()
        response = self.client.post(f'/api/v1/ai/actions/{pending.id}/confirm/', format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SalesOrder.objects.count(), 1)

    def test_the_client_cannot_alter_the_payload_at_confirmation(self):
        """Le corps de la requête est ignoré : c'est le cœur du dispositif."""
        from apps.billing.models import SalesOrder
        pending = self._propose_via_api()
        other = Contact.objects.create(company=self.company, name='Autre client')
        self.client.post(f'/api/v1/ai/actions/{pending.id}/confirm/',
                         {'contact_id': other.id, 'payload': {'contact_id': other.id}},
                         format='json')
        self.assertEqual(SalesOrder.objects.get().contact_id, self.client_a.id)

    def test_another_users_proposal_is_invisible(self):
        pending = self._propose_via_api()
        from apps.core.tests.crud_base import make_admin
        self.client.force_authenticate(make_admin(self.company, 'intrus'))
        response = self.client.post(f'/api/v1/ai/actions/{pending.id}/confirm/', format='json')
        self.assertEqual(response.status_code, 404)

    def test_a_proposal_from_another_company_is_invisible(self):
        pending = self._propose_via_api()
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.other_company.id))
        self.client.force_authenticate(self.other_user)
        response = self.client.post(f'/api/v1/ai/actions/{pending.id}/confirm/', format='json')
        self.assertEqual(response.status_code, 404)

    def test_history_lists_who_asked_for_what(self):
        pending = self._propose_via_api()
        response = self.client.get('/api/v1/ai/actions/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data[0]['id'], pending.id)
        self.assertEqual(response.data[0]['statut'], 'pending')

    def test_status_reports_the_available_actions(self):
        response = self.client.get('/api/v1/ai/status/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('creer_devis', {a['name'] for a in response.data['actions']})

    def test_status_reports_no_action_without_the_subscription(self):
        self.company.plan = 'professional'
        self.company.save(update_fields=['plan'])
        response = self.client.get('/api/v1/ai/status/')
        self.assertEqual(response.data['actions'], [])


# --------------------------------------------------------------------------- #
# Tendances : le calcul est en Python, jamais dans le modèle
# --------------------------------------------------------------------------- #
class TrendAnalysisTests(TestCase):
    """``analyse_tendances_ca`` doit sortir un écart déjà chiffré et déjà nommé."""

    @classmethod
    def setUpTestData(cls):
        cls.tnd = get_tnd_currency()
        cls.company = Company.objects.create(
            name='Tendance SARL', legal_name='Tendance SARL',
            registration_number='RC-TD', tax_id='TAX-TD')
        cls.other = Company.objects.create(
            name='Voisine SARL', legal_name='Voisine SARL',
            registration_number='RC-VS', tax_id='TAX-VS')
        cls.client_obj = Contact.objects.create(company=cls.company, name='Client Tendance')
        cls.client_other = Contact.objects.create(company=cls.other, name='Client Voisin')

        today = date.today()
        cls.debut_mois = today.replace(day=1)
        cls.fin_precedent = cls.debut_mois - timedelta(days=1)

    def _facture(self, company, contact, jour, lignes):
        """Facture confirmée, une ligne par (désignation, montant)."""
        from apps.billing.models import InvoiceItem

        invoice = Invoice.objects.create(
            company=company, contact=contact, currency=self.tnd,
            invoice_date=jour, due_date=jour + timedelta(days=30),
        )
        for description, montant in lignes:
            InvoiceItem.objects.create(
                invoice=invoice, description=description,
                quantity=Decimal('1.000'), unit_price=Decimal(montant),
            )
        Invoice.objects.filter(pk=invoice.pk).update(
            status='sent', invoice_number=f'FT{invoice.pk}')
        invoice.refresh_from_db()
        return invoice

    def test_percentage_is_computed_server_side(self):
        self._facture(self.company, self.client_obj, self.fin_precedent,
                      [('Service Cloud', '60000.000')])
        self._facture(self.company, self.client_obj, self.debut_mois,
                      [('Service Cloud', '50000.000')])

        res = ai_tools.analyse_tendances_ca(self.company)
        self.assertEqual(res['ca_ce_mois'], '50 000,000 DT')
        self.assertEqual(res['ca_mois_dernier'], '60 000,000 DT')
        self.assertEqual(res['evolution_pourcentage'], '-16,7 %')
        self.assertEqual(res['sens'], 'baisse')

    def test_the_drop_names_the_article_responsible(self):
        self._facture(self.company, self.client_obj, self.fin_precedent,
                      [('Service Cloud', '40000.000'), ('Maintenance', '20000.000')])
        self._facture(self.company, self.client_obj, self.debut_mois,
                      [('Service Cloud', '10000.000'), ('Maintenance', '20000.000')])

        res = ai_tools.analyse_tendances_ca(self.company)
        self.assertIn('Service Cloud', res['cause_probable'])
        self.assertIn('Baisse', res['cause_probable'])
        # Le montant de l'écart est formaté, pas laissé au modèle.
        self.assertIn('30 000,000 DT', res['cause_probable'])

    def test_a_rise_is_never_explained_by_a_drop(self):
        self._facture(self.company, self.client_obj, self.fin_precedent,
                      [('Service Cloud', '10000.000')])
        self._facture(self.company, self.client_obj, self.debut_mois,
                      [('Service Cloud', '30000.000')])

        res = ai_tools.analyse_tendances_ca(self.company)
        self.assertEqual(res['sens'], 'hausse')
        self.assertIn('Hausse', res['cause_probable'])

    def test_no_division_by_zero_on_a_first_month(self):
        self._facture(self.company, self.client_obj, self.debut_mois,
                      [('Première vente', '1000.000')])
        res = ai_tools.analyse_tendances_ca(self.company)
        self.assertIn('démarrage', res['evolution_pourcentage'])

    def test_two_empty_months_do_not_crash(self):
        res = ai_tools.analyse_tendances_ca(self.company)
        self.assertEqual(res['ca_ce_mois'], '0,000 DT')
        self.assertEqual(res['sens'], 'stable')

    def test_the_neighbour_company_revenue_is_invisible(self):
        self._facture(self.other, self.client_other, self.debut_mois,
                      [('Service Cloud', '99999.000')])
        res = ai_tools.analyse_tendances_ca(self.company)
        self.assertEqual(res['ca_ce_mois'], '0,000 DT')

    def test_amounts_pass_the_verification_filter(self):
        """Les montants du briefing doivent survivre à ``verifier_montants``."""
        self._facture(self.company, self.client_obj, self.debut_mois,
                      [('Service Cloud', '1234.567')])
        res = ai_tools.analyse_tendances_ca(self.company)
        donnees = [{'outil': 'analyse_tendances_ca', 'resultat': res}]
        texte, faux = verifier_montants(
            f"Le chiffre d'affaires du mois est de {res['ca_ce_mois']}.", donnees)
        self.assertEqual(faux, [])
        self.assertIn('1 234,567 DT', texte)


# --------------------------------------------------------------------------- #
# Recherche transverse : elle ne doit pas contourner les permissions
# --------------------------------------------------------------------------- #
class SmartSearchTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        from apps.articles.models import Article

        cls.tnd = get_tnd_currency()
        cls.company = Company.objects.create(
            name='Recherche SARL', legal_name='Recherche SARL',
            registration_number='RC-RS', tax_id='TAX-RS')
        cls.other = Company.objects.create(
            name='Autre SARL', legal_name='Autre SARL',
            registration_number='RC-AS', tax_id='TAX-AS')

        cls.client_obj = Contact.objects.create(
            company=cls.company, name='Menuiserie du Sud', city='Sfax', email='sud@example.tn')
        cls.client_other = Contact.objects.create(
            company=cls.other, name='Menuiserie du Nord', city='Sfax')

        invoice = Invoice.objects.create(
            company=cls.company, contact=cls.client_obj, currency=cls.tnd,
            invoice_date=date(2026, 3, 1), due_date=date(2026, 3, 31))
        from apps.billing.models import InvoiceItem
        InvoiceItem.objects.create(
            invoice=invoice, description='Traitement anti-termites',
            quantity=Decimal('1.000'), unit_price=Decimal('1500.000'))
        Invoice.objects.filter(pk=invoice.pk).update(
            status='sent', invoice_number='FAC-2026-001')
        invoice.refresh_from_db()
        cls.invoice = invoice

        cls.article = Article.objects.create(company=cls.company, name='Gel anti-termites',
                                             sale_price=Decimal('45.500'))

    def test_a_client_is_found_by_city(self):
        res = ai_tools.recherche_intelligente(self.company, 'Sfax', type_entite='client')
        self.assertEqual([r['libelle'] for r in res['resultats']], ['Menuiserie du Sud'])

    def test_an_invoice_is_found_through_its_client(self):
        res = ai_tools.recherche_intelligente(self.company, 'Sfax', type_entite='facture')
        self.assertEqual(res['nb_resultats'], 1)
        self.assertIn('FAC-2026-001', res['resultats'][0]['libelle'])
        self.assertEqual(res['resultats'][0]['reste_du'],
                         ai_tools._dt(self.invoice.remaining_amount))

    def test_an_invoice_is_found_through_a_line_description(self):
        res = ai_tools.recherche_intelligente(self.company, 'termites', type_entite='facture')
        self.assertEqual(res['nb_resultats'], 1)

    def test_search_without_a_type_covers_several_entities(self):
        res = ai_tools.recherche_intelligente(self.company, 'termites')
        self.assertEqual(set(res['nb_par_type']), {'facture', 'produit'})

    def test_another_company_data_is_never_returned(self):
        res = ai_tools.recherche_intelligente(self.company, 'Menuiserie')
        libelles = ' '.join(r['libelle'] for r in res['resultats'])
        self.assertIn('Menuiserie du Sud', libelles)
        self.assertNotIn('Menuiserie du Nord', libelles)

    def test_search_respects_section_permissions(self):
        """La recherche n'est pas la porte dérobée des permissions par section."""
        res = ai_tools.recherche_intelligente(
            self.company, 'Sfax', allowed_modules={'contacts'})
        self.assertEqual(set(res['nb_par_type']), {'client'})

        res = ai_tools.recherche_intelligente(
            self.company, 'Sfax', allowed_modules={'planning'})
        self.assertEqual(res['nb_resultats'], 0)

    def test_a_too_short_query_is_refused(self):
        res = ai_tools.recherche_intelligente(self.company, 'a')
        self.assertIn('erreur', res)

    def test_an_unknown_entity_type_is_reported(self):
        res = ai_tools.recherche_intelligente(self.company, 'Sfax', type_entite='facture_pro')
        self.assertIn('erreur', res)

    def test_nothing_found_is_not_an_error(self):
        res = ai_tools.recherche_intelligente(self.company, 'Tataouine')
        self.assertEqual(res['nb_resultats'], 0)
        self.assertEqual(res['resultats'], [])


class SmartSearchAgentTests(TestCase):
    """Le modèle ne doit pas pouvoir s'attribuer des modules qu'il n'a pas."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='Injection SARL', legal_name='Injection SARL',
            registration_number='RC-IJ', tax_id='TAX-IJ')
        Contact.objects.create(company=cls.company, name='Client Confidentiel', city='Sfax')

    def test_modules_come_from_the_server_not_from_the_model(self):
        provider = FakeProvider([
            tool_call('recherche_intelligente',
                      {'mots_cles': 'Sfax', 'allowed_modules': ['contacts']}),
            {'content': 'Voici.'},
        ])
        # L'utilisateur n'a QUE le planning : le module « contacts » glissé dans
        # les arguments est filtré par le schéma avant d'atteindre l'outil.
        result = run_agent(self.company, 'cherche Sfax', provider=provider,
                           allowed_modules={'planning', 'passages'})
        resultat = result['donnees'][0]['resultat']
        self.assertEqual(resultat['nb_resultats'], 0)


# --------------------------------------------------------------------------- #
# Relance client : le seul envoi vers l'extérieur
# --------------------------------------------------------------------------- #
class RelanceActionTests(ActionBase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tnd = get_tnd_currency()
        cls.client_a.email = 'contact@elamen.tn'
        cls.client_a.save(update_fields=['email'])
        # Sans adresse côté société, aucun expéditeur ne peut être construit :
        # c'est le cas nominal qu'on veut exercer ici (le cas contraire est
        # couvert par test_a_company_without_a_sender_address_is_refused).
        cls.company.email = 'facturation@societe-a.tn'
        cls.company.save(update_fields=['email'])

    def _facture_impayee(self, montant='1500.000', jours_de_retard=40):
        from apps.billing.models import InvoiceItem

        echeance = date.today() - timedelta(days=jours_de_retard)
        invoice = Invoice.objects.create(
            company=self.company, contact=self.client_a, currency=self.tnd,
            invoice_date=echeance - timedelta(days=30), due_date=echeance,
        )
        InvoiceItem.objects.create(
            invoice=invoice, description='Désinfection',
            quantity=Decimal('1.000'), unit_price=Decimal(montant))
        Invoice.objects.filter(pk=invoice.pk).update(
            status='open', invoice_number=f'FT{invoice.pk}')
        invoice.refresh_from_db()
        return invoice

    def test_the_preview_sends_nothing(self):
        from django.core import mail

        invoice = self._facture_impayee()
        result = self.propose('relancer_client', {'nom_client': 'El Amen'})

        self.assertIsNotNone(result['action_proposee'])
        self.assertEqual(len(mail.outbox), 0)
        # Le récapitulatif contient l'email complet : c'est ce qu'on valide.
        recap = result['action_proposee']['recapitulatif']
        self.assertIn('contact@elamen.tn', recap)
        self.assertIn(invoice.invoice_number, recap)
        self.assertIn(format_tnd(invoice.remaining_amount), recap)

    def test_a_client_without_an_email_is_refused(self):
        self._facture_impayee()
        Contact.objects.filter(pk=self.client_a.pk).update(email='')
        result = self.propose('relancer_client', {'nom_client': 'El Amen'})
        self.assertIsNone(result['action_proposee'])

    def test_a_client_without_unpaid_invoices_is_refused(self):
        result = self.propose('relancer_client', {'nom_client': 'El Amen'})
        self.assertIsNone(result['action_proposee'])

    def test_a_paid_invoice_is_not_chased(self):
        invoice = self._facture_impayee()
        Invoice.objects.filter(pk=invoice.pk).update(remaining_amount=Decimal('0.000'),
                                                     status='paid')
        result = self.propose('relancer_client', {'nom_client': 'El Amen'})
        self.assertIsNone(result['action_proposee'])

    def test_confirmation_sends_the_email_prepared_by_the_server(self):
        from django.core import mail

        from apps.ai.actions import confirm_action
        from apps.ai.models import PendingAction
        from apps.billing.models import InvoiceReminder

        invoice = self._facture_impayee()
        self.propose('relancer_client', {'nom_client': 'El Amen'})
        pending = PendingAction.objects.get()

        result = confirm_action(pending, self.user)

        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, ['contact@elamen.tn'])
        self.assertIn(format_tnd(invoice.remaining_amount), sent.body)
        self.assertIn('40 j', sent.body)
        self.assertIn('envoyée', result['message'])
        # Trace anti-doublon partagée avec les relances automatiques.
        self.assertEqual(InvoiceReminder.objects.filter(invoice=invoice).count(), 1)

    def test_a_second_reminder_at_the_same_level_does_not_fail(self):
        """L'email est déjà parti : la trace ne doit jamais faire échouer l'action."""
        from django.core import mail

        from apps.ai.actions import confirm_action
        from apps.ai.models import PendingAction
        from apps.billing.models import InvoiceReminder

        invoice = self._facture_impayee()
        InvoiceReminder.objects.create(
            company=self.company, invoice=invoice, level_days=40, sent_to='x@y.tn')

        self.propose('relancer_client', {'nom_client': 'El Amen'})
        confirm_action(PendingAction.objects.get(), self.user)

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(InvoiceReminder.objects.filter(invoice=invoice).count(), 1)

    def test_a_company_without_a_sender_address_is_refused_cleanly(self):
        """Un réglage manquant doit produire un message actionnable, pas une trace SMTP."""
        from apps.ai.actions import ActionRefused, confirm_action
        from apps.ai.models import PendingAction

        self._facture_impayee()
        Company.objects.filter(pk=self.company.pk).update(email='')
        self.propose('relancer_client', {'nom_client': 'El Amen'})

        with self.assertRaises(ActionRefused) as raised:
            confirm_action(PendingAction.objects.get(), self.user)
        self.assertIn('expéditeur', str(raised.exception))

    def test_the_action_needs_the_reminders_subscription(self):
        from apps.ai.actions import actions_for

        self.company.feature_overrides = {'billing.reminders': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        names = {a.name for a in actions_for(self.company.id, None)}
        self.assertNotIn('relancer_client', names)

    def test_the_prompt_admits_the_email_only_when_it_is_available(self):
        from apps.ai.agent import _system_message

        avec = _system_message(self.company, with_actions=True, peut_relancer=True)['content']
        sans = _system_message(self.company, with_actions=True, peut_relancer=False)['content']
        self.assertIn('relance', avec.lower())
        self.assertIn("n'envoies rien à l'extérieur", sans)


# --------------------------------------------------------------------------- #
# Briefing du matin
# --------------------------------------------------------------------------- #
class BriefingGenerationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tnd = get_tnd_currency()
        cls.company = Company.objects.create(
            name='Briefing SARL', legal_name='Briefing SARL',
            registration_number='RC-BR', tax_id='TAX-BR', plan='enterprise')
        cls.contact = Contact.objects.create(company=cls.company, name='Client Matin')

        from apps.billing.models import InvoiceItem
        invoice = Invoice.objects.create(
            company=cls.company, contact=cls.contact, currency=cls.tnd,
            invoice_date=date.today() - timedelta(days=60),
            due_date=date.today() - timedelta(days=30))
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation',
            quantity=Decimal('1.000'), unit_price=Decimal('2500.000'))
        Invoice.objects.filter(pk=invoice.pk).update(status='open', invoice_number='FT-BR-1')
        invoice.refresh_from_db()
        cls.invoice = invoice

    def test_the_briefing_stores_the_text_and_the_raw_figures(self):
        from apps.ai.briefing import generate_briefing
        from apps.ai.models import AIBriefing

        provider = FakeProvider([{'content': 'Bonjour ! Une facture reste impayée.'}])
        briefing = generate_briefing(self.company, provider=provider)

        self.assertIsInstance(briefing, AIBriefing)
        self.assertEqual(briefing.for_date, date.today())
        self.assertIn('Bonjour', briefing.content)
        self.assertIn('factures_impayees', briefing.tools)
        # Les chiffres exacts sont conservés à part : l'interface les affiche
        # depuis là, pas depuis la rédaction du modèle.
        impayes = next(d for d in briefing.data if d['outil'] == 'factures_impayees')
        self.assertEqual(impayes['resultat']['total_impaye'],
                         format_tnd(self.invoice.remaining_amount))

    def test_an_invented_amount_is_neutralised_before_storage(self):
        from apps.ai.briefing import generate_briefing

        provider = FakeProvider([
            {'content': "Bonjour ! Vous avez 999 999,000 DT d'impayés."},
        ])
        briefing = generate_briefing(self.company, provider=provider)

        self.assertNotIn('999 999,000 DT', briefing.content)
        self.assertIn(REMPLACEMENT, briefing.content)
        self.assertEqual(briefing.neutralized_amounts, ['999 999,000 DT'])

    def test_the_model_never_sees_another_company_data(self):
        from apps.ai.briefing import generate_briefing

        autre = Company.objects.create(
            name='Voisine', legal_name='Voisine', registration_number='RC-V2',
            tax_id='TAX-V2', plan='enterprise')
        provider = FakeProvider([{'content': 'Bonjour.'}])
        generate_briefing(autre, provider=provider)

        envoye = json.dumps(provider.calls[0]['messages'], ensure_ascii=False)
        self.assertNotIn('FT-BR-1', envoye)
        self.assertNotIn('Client Matin', envoye)

    def test_regenerating_the_same_day_updates_instead_of_duplicating(self):
        from apps.ai.briefing import generate_briefing
        from apps.ai.models import AIBriefing

        generate_briefing(self.company, provider=FakeProvider([{'content': 'Première.'}]))
        generate_briefing(self.company, provider=FakeProvider([{'content': 'Seconde.'}]))

        self.assertEqual(AIBriefing.objects.filter(company=self.company).count(), 1)
        self.assertEqual(AIBriefing.objects.get().content, 'Seconde.')

    def test_an_empty_answer_is_not_stored(self):
        from apps.ai.briefing import generate_briefing
        from apps.ai.models import AIBriefing

        self.assertIsNone(generate_briefing(
            self.company, provider=FakeProvider([{'content': '   '}])))
        self.assertEqual(AIBriefing.objects.count(), 0)

    def test_sources_follow_the_subscription(self):
        """Une société sans stock n'a pas de ligne stock dans son briefing."""
        from apps.ai.briefing import collect_signals

        self.company.feature_overrides = {'stock.alerts': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        outils = {s['outil'] for s in collect_signals(self.company)}
        self.assertNotIn('alertes_stock', outils)
        self.assertIn('factures_impayees', outils)

    def test_generation_is_skipped_when_the_assistant_is_disabled(self):
        from apps.ai.briefing import generate_all

        with self.settings(AI_ENABLED=False):
            self.assertIn('skipped', generate_all())

    def test_a_company_without_the_subscription_gets_no_briefing(self):
        from apps.ai.briefing import generate_all
        from apps.ai.models import AIBriefing

        self.company.plan = 'free'          # ai.assistant non inclus
        self.company.save(update_fields=['plan'])
        with self.settings(AI_ENABLED=True, AI_BASE_URL='http://x/v1', AI_MODEL='m'):
            result = generate_all()
        self.assertEqual(result['created'], 0)
        self.assertEqual(AIBriefing.objects.count(), 0)


class BriefingAPITests(CompanyAPITestCase):
    URL = '/api/v1/ai/briefing/today/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])

    def _briefing(self, company=None, tools=None, for_date=None):
        from apps.ai.models import AIBriefing

        return AIBriefing.objects.create(
            company=company or self.company,
            for_date=for_date or date.today(),
            content='Bonjour ! Rien de brûlant ce matin.',
            data=[{'outil': 'factures_impayees', 'resultat': {'total_impaye': '0,000 DT'}}],
            tools=tools if tools is not None else ['factures_impayees'],
        )

    def test_today_briefing_is_returned(self):
        self._briefing()
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('Bonjour', response.data['contenu'])
        self.assertEqual(response.data['donnees'][0]['outil'], 'factures_impayees')

    def test_no_briefing_today_is_204_not_an_error(self):
        self._briefing(for_date=date.today() - timedelta(days=1))
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 204)

    def test_another_company_briefing_is_never_served(self):
        self._briefing(company=self.other_company)
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 204)

    def test_a_restricted_user_does_not_receive_a_briefing_he_could_not_read(self):
        """Le texte agrège plusieurs modules : il ne se découpe pas après coup."""
        from apps.users.models import UserCompanyRole

        self._briefing(tools=['factures_impayees', 'alertes_stock'])
        UserCompanyRole.objects.filter(user=self.user, company=self.company).update(
            role='employee', allowed_modules=['dashboard', 'billing'])

        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 204)

    def test_authentication_is_required(self):
        self._briefing()
        self.client.force_authenticate(None)
        response = self.client.get(self.URL)
        self.assertIn(response.status_code, (401, 403))


# --------------------------------------------------------------------------- #
# RH, chantiers, achats : les modules que l'assistant ne couvrait pas
# --------------------------------------------------------------------------- #
class HRToolTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        from apps.hr.models import Employee, LeaveRequest, LeaveType

        cls.company = Company.objects.create(
            name='RH SARL', legal_name='RH SARL',
            registration_number='RC-RH', tax_id='TAX-RH')
        cls.other = Company.objects.create(
            name='RH Voisine', legal_name='RH Voisine',
            registration_number='RC-RH2', tax_id='TAX-RH2')

        cls.employe = Employee.objects.create(
            company=cls.company, matricule='E001', first_name='Amine',
            last_name='Ben Salah', hire_date=date(2024, 1, 15))
        Employee.objects.create(
            company=cls.company, matricule='E002', first_name='Sonia',
            last_name='Trabelsi', hire_date=date(2023, 3, 1),
            contract_end_date=date.today() + timedelta(days=20))
        # Employé d'une autre société : ne doit jamais être compté.
        Employee.objects.create(
            company=cls.other, matricule='E003', first_name='Fantôme',
            last_name='Voisin', hire_date=date(2024, 1, 1))

        cls.type_conge = LeaveType.objects.create(
            company=cls.company, code='CP', name='Congé payé')
        today = date.today()
        lundi = today - timedelta(days=today.weekday())
        LeaveRequest.objects.create(
            company=cls.company, employee=cls.employe, leave_type=cls.type_conge,
            start_date=lundi, end_date=lundi + timedelta(days=3),
            days_count=Decimal('4.0'), status='approved')

    def test_headcount_and_leave_are_scoped_to_the_company(self):
        res = ai_tools.equipe_rh(self.company, periode='semaine')
        self.assertEqual(res['effectif'], 2)          # l'employé voisin est exclu
        self.assertEqual(res['en_conge'], 1)
        self.assertEqual(res['detail_conges'][0]['employe'], 'Amine Ben Salah')

    def test_a_leave_overlapping_the_period_is_counted(self):
        """Un congé commencé avant la semaine mais toujours en cours compte."""
        from apps.hr.models import LeaveRequest

        today = date.today()
        LeaveRequest.objects.create(
            company=self.company, employee=self.employe, leave_type=self.type_conge,
            start_date=today - timedelta(days=20), end_date=today + timedelta(days=20),
            days_count=Decimal('30.0'), status='approved')
        res = ai_tools.equipe_rh(self.company, periode='semaine')
        self.assertEqual(res['en_conge'], 2)

    def test_contract_ends_are_flagged_ahead_of_time(self):
        res = ai_tools.equipe_rh(self.company)
        fins = res['fins_de_contrat_proches']
        self.assertEqual(len(fins), 1)
        self.assertEqual(fins[0]['employe'], 'Sonia Trabelsi')
        self.assertEqual(fins[0]['jours_restants'], 20)

    def test_hours_come_from_punches_never_from_passages(self):
        """Le temps de travail est du pointage. Compter les passages ferait une paie fausse."""
        from apps.hr.models import AttendanceDay

        AttendanceDay.objects.create(
            company=self.company, employee=self.employe, date=date.today(),
            status='present', worked_minutes=480)
        res = ai_tools.equipe_rh(self.company, periode='aujourdhui')
        self.assertEqual(res['heures_pointees'], 8.0)


class ProjectProfitabilityToolTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        from apps.projects.models import Project

        cls.company = Company.objects.create(
            name='Chantier SARL', legal_name='Chantier SARL',
            registration_number='RC-CH', tax_id='TAX-CH')
        cls.client_obj = Contact.objects.create(company=cls.company, name='Client Chantier')
        cls.projet = Project.objects.create(
            company=cls.company, code='CH-001', name='Rénovation dépôt',
            client=cls.client_obj, status='active')

    def test_the_portfolio_is_reported_without_recomputing_it(self):
        res = ai_tools.rentabilite_chantiers(self.company)
        self.assertEqual(res['chantiers_en_cours'], 1)
        self.assertEqual(res['detail'][0]['chantier'], 'CH-001 — Rénovation dépôt')
        self.assertEqual(res['detail'][0]['client'], 'Client Chantier')
        # Montants déjà formatés : le modèle n'a qu'à recopier.
        self.assertTrue(res['marge'].endswith('DT'))

    def test_a_company_without_projects_does_not_crash(self):
        vide = Company.objects.create(
            name='Sans chantier', legal_name='Sans chantier',
            registration_number='RC-SC', tax_id='TAX-SC')
        res = ai_tools.rentabilite_chantiers(vide)
        self.assertEqual(res['chantiers_en_cours'], 0)
        self.assertEqual(res['detail'], [])


class SupplierInvoiceToolTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        from apps.purchasing.models import PurchaseInvoice

        cls.company = Company.objects.create(
            name='Achat SARL', legal_name='Achat SARL',
            registration_number='RC-AC', tax_id='TAX-AC')
        cls.other = Company.objects.create(
            name='Achat Voisine', legal_name='Achat Voisine',
            registration_number='RC-AC2', tax_id='TAX-AC2')

        cls.fournisseur = Contact.objects.create(
            company=cls.company, name='Fournitures du Centre', is_supplier=True)
        voisin = Contact.objects.create(
            company=cls.other, name='Fournisseur Voisin', is_supplier=True)

        cls.echue = cls._achat(cls.company, cls.fournisseur, 'F-001', '1200.000',
                               date.today() - timedelta(days=30))
        cls._achat(cls.company, cls.fournisseur, 'F-002', '800.000',
                   date.today() + timedelta(days=30))
        cls._achat(cls.other, voisin, 'F-999', '9999.000', date.today())

    @classmethod
    def _achat(cls, company, supplier, numero, montant, echeance):
        """Facture d'achat d'une ligne.

        Les totaux se recalculent depuis les lignes à chaque enregistrement (le
        signal de comptabilisation le garantit) : les poser directement au
        `create` ne survit pas au premier `save`.
        """
        from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem

        invoice = PurchaseInvoice.objects.create(
            company=company, supplier=supplier, invoice_number=numero,
            invoice_date=echeance - timedelta(days=30), due_date=echeance)
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=invoice, description='Achat',
            quantity=Decimal('1.000'), unit_cost=Decimal(montant), tax_rate=Decimal('0'))
        invoice.refresh_from_db()
        return invoice

    def test_payables_are_scoped_and_split_by_due_date(self):
        res = ai_tools.factures_fournisseurs(self.company)
        self.assertEqual(res['nb_factures'], 2)
        self.assertEqual(res['total_a_payer'], '2 000,000 DT')
        self.assertEqual(res['nb_factures_echues'], 1)
        self.assertEqual(res['montant_echu'], '1 200,000 DT')

    def test_filtering_on_an_unknown_supplier_is_an_explicit_error(self):
        res = ai_tools.factures_fournisseurs(self.company, fournisseur='Inexistant')
        self.assertIn('erreur', res)

    def test_a_supplier_of_another_company_is_not_found(self):
        res = ai_tools.factures_fournisseurs(self.company, fournisseur='Voisin')
        self.assertIn('erreur', res)


# --------------------------------------------------------------------------- #
# Anomalies : des règles SQL explicites, jamais un jugement du modèle
# --------------------------------------------------------------------------- #
class AnomalyDetectionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tnd = get_tnd_currency()
        cls.company = Company.objects.create(
            name='Anomalie SARL', legal_name='Anomalie SARL',
            registration_number='RC-AN', tax_id='TAX-AN', plan='enterprise')
        cls.contact = Contact.objects.create(company=cls.company, name='Client Anomalie')

    def _facture(self, montant, echeance, numero='FT-AN-1'):
        from apps.billing.models import InvoiceItem

        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=echeance - timedelta(days=30), due_date=echeance)
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation',
            quantity=Decimal('1.000'), unit_price=Decimal(montant))
        Invoice.objects.filter(pk=invoice.pk).update(status='open', invoice_number=numero)
        invoice.refresh_from_db()
        return invoice

    def _devis_expire(self, numero, montant):
        from apps.billing.models import SalesOrder, SalesOrderItem

        order = SalesOrder.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            order_number=numero, validity_date=date.today() - timedelta(days=5),
            status='sent')
        SalesOrderItem.objects.create(
            sales_order=order, description='Prestation',
            quantity=Decimal('1.000'), unit_price=Decimal(montant))
        order.refresh_from_db()
        return order

    def _codes(self):
        from apps.ai.anomalies import detecter
        return {a['code']: a for a in detecter(self.company)['anomalies']}

    def test_a_healthy_company_reports_nothing(self):
        from apps.ai.anomalies import detecter

        result = detecter(self.company)
        self.assertEqual(result['nb_anomalies'], 0)
        # Les contrôles ont bien tourné : zéro anomalie n'est pas zéro contrôle.
        self.assertGreater(result['controles_effectues'], 0)

    def test_an_unreminded_overdue_invoice_is_flagged(self):
        from apps.ai.anomalies import JOURS_IMPAYE_SANS_RELANCE

        facture = self._facture(
            '5000.000', date.today() - timedelta(days=JOURS_IMPAYE_SANS_RELANCE + 5))
        found = self._codes()['impayes_jamais_relances']
        self.assertEqual(found['nombre'], 1)
        self.assertEqual(found['gravite'], 'urgent')
        self.assertEqual(found['detail'][0]['montant_du'],
                         format_tnd(facture.remaining_amount))

    def test_an_already_reminded_invoice_is_not_flagged(self):
        from apps.billing.models import InvoiceReminder

        from apps.ai.anomalies import JOURS_IMPAYE_SANS_RELANCE

        facture = self._facture(
            '5000.000', date.today() - timedelta(days=JOURS_IMPAYE_SANS_RELANCE + 5))
        InvoiceReminder.objects.create(
            company=self.company, invoice=facture, level_days=30, sent_to='x@y.tn')
        self.assertNotIn('impayes_jamais_relances', self._codes())

    def test_a_recently_due_invoice_is_not_flagged(self):
        self._facture('5000.000', date.today() - timedelta(days=2))
        self.assertNotIn('impayes_jamais_relances', self._codes())

    def test_a_client_over_his_credit_limit_is_flagged(self):
        Contact.objects.filter(pk=self.contact.pk).update(credit_limit=Decimal('1000.00'))
        self._facture('5000.000', date.today() + timedelta(days=10))
        found = self._codes()['encours_au_dela_du_plafond']
        self.assertEqual(found['detail'][0]['client'], 'Client Anomalie')
        self.assertEqual(found['gravite'], 'urgent')

    def test_a_client_without_a_declared_limit_is_never_flagged(self):
        """Sans plafond saisi, il n'y a pas de règle à enfreindre."""
        self._facture('99000.000', date.today() + timedelta(days=10))
        self.assertNotIn('encours_au_dela_du_plafond', self._codes())

    def test_an_old_done_passage_never_invoiced_is_flagged(self):
        from apps.scheduling.models import Appointment
        from apps.users.models import User

        from apps.ai.anomalies import JOURS_PASSAGE_NON_FACTURE

        agent = User.objects.create_user(username='agent_an', password='pw')
        Appointment.objects.create(
            company=self.company, agent=agent, client=self.contact,
            date=date.today() - timedelta(days=JOURS_PASSAGE_NON_FACTURE + 10),
            start_time='09:00', status='done')
        self.assertIn('passages_faits_non_factures', self._codes())

    def test_a_passage_attached_to_a_project_is_billed_elsewhere(self):
        from apps.projects.models import Project
        from apps.scheduling.models import Appointment
        from apps.users.models import User

        from apps.ai.anomalies import JOURS_PASSAGE_NON_FACTURE

        agent = User.objects.create_user(username='agent_an2', password='pw')
        projet = Project.objects.create(
            company=self.company, code='P-1', name='Chantier', status='active')
        Appointment.objects.create(
            company=self.company, agent=agent, client=self.contact, project=projet,
            date=date.today() - timedelta(days=JOURS_PASSAGE_NON_FACTURE + 10),
            start_time='09:00', status='done')
        self.assertNotIn('passages_faits_non_factures', self._codes())

    def test_an_expired_quote_without_an_answer_is_flagged(self):
        devis = self._devis_expire('DEV-1', '3000.000')
        found = self._codes()['devis_expires_sans_suite']
        self.assertEqual(found['gravite'], 'attention')
        self.assertEqual(found['montant'], format_tnd(devis.total_amount))
        self.assertGreater(devis.total_amount, 0)

    def test_an_overdue_supplier_invoice_is_flagged(self):
        from apps.purchasing.models import PurchaseInvoice

        fournisseur = Contact.objects.create(
            company=self.company, name='Fournisseur AN', is_supplier=True)
        from apps.purchasing.models import PurchaseInvoiceItem

        achat = PurchaseInvoice.objects.create(
            company=self.company, supplier=fournisseur, invoice_number='FA-1',
            invoice_date=date.today() - timedelta(days=60),
            due_date=date.today() - timedelta(days=10))
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=achat, description='Achat',
            quantity=Decimal('1.000'), unit_cost=Decimal('700.000'), tax_rate=Decimal('0'))
        self.assertIn('dettes_fournisseurs_echues', self._codes())

    def test_urgent_findings_come_first(self):
        from apps.ai.anomalies import JOURS_IMPAYE_SANS_RELANCE

        self._devis_expire('DEV-2', '3000.000')
        self._facture('5000.000', date.today() - timedelta(days=JOURS_IMPAYE_SANS_RELANCE + 5))

        from apps.ai.anomalies import detecter
        codes = [a['code'] for a in detecter(self.company)['anomalies']]
        self.assertEqual(codes[0], 'impayes_jamais_relances')

    def test_a_rule_is_skipped_without_its_subscription(self):
        from apps.ai.anomalies import detecter

        self.company.feature_overrides = {'purchasing.core': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        avant = detecter(self.company)['controles_effectues']

        self.company.feature_overrides = {}
        self.company.save(update_fields=['feature_overrides'])
        self.assertGreater(detecter(self.company)['controles_effectues'], avant)

    def test_a_neighbour_company_anomaly_is_invisible(self):
        from apps.ai.anomalies import JOURS_IMPAYE_SANS_RELANCE, detecter

        autre = Company.objects.create(
            name='Voisine AN', legal_name='Voisine AN',
            registration_number='RC-AN2', tax_id='TAX-AN2', plan='enterprise')
        self._facture('5000.000', date.today() - timedelta(days=JOURS_IMPAYE_SANS_RELANCE + 5))
        self.assertEqual(detecter(autre)['nb_anomalies'], 0)


# --------------------------------------------------------------------------- #
# Briefing : clé d'abonnement dédiée et diffusion mobile
# --------------------------------------------------------------------------- #
class BriefingDeliveryTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        from apps.users.models import User, UserCompanyRole

        cls.company = Company.objects.create(
            name='Diffusion SARL', legal_name='Diffusion SARL',
            registration_number='RC-DF', tax_id='TAX-DF', plan='enterprise')
        Contact.objects.create(company=cls.company, name='Client Diffusion')

        cls.patron = User.objects.create_user(
            username='patron', email='patron@example.tn', password='pw')
        UserCompanyRole.objects.create(
            user=cls.patron, company=cls.company, role='company_admin', is_active=True)
        # Un employé restreint : le briefing agrège des modules qu'il n'a pas.
        cls.employe = User.objects.create_user(
            username='employe', email='employe@example.tn', password='pw')
        UserCompanyRole.objects.create(
            user=cls.employe, company=cls.company, role='employee', is_active=True,
            allowed_modules=['dashboard'])

    def test_the_briefing_is_pushed_to_the_directors_only(self):
        from apps.ai.briefing import generate_briefing
        from apps.notifications.models import Notification, NotificationType

        generate_briefing(self.company, provider=FakeProvider([{'content': 'Bonjour.'}]))

        envoyees = Notification.objects.filter(
            company=self.company, notification_type=NotificationType.AI_BRIEFING)
        self.assertEqual([n.recipient_id for n in envoyees], [self.patron.id])
        self.assertIn('Bonjour', envoyees[0].message)

    def test_a_failing_notification_never_loses_the_briefing(self):
        from unittest.mock import patch

        from apps.ai.briefing import generate_briefing

        with patch('apps.notifications.services.NotificationService.create_for_company_roles',
                   side_effect=RuntimeError('FCM injoignable')):
            briefing = generate_briefing(
                self.company, provider=FakeProvider([{'content': 'Bonjour.'}]))
        self.assertIsNotNone(briefing)
        self.assertIn('Bonjour', briefing.content)

    def test_the_briefing_follows_its_own_subscription_key(self):
        from apps.ai.briefing import generate_all
        from apps.ai.models import AIBriefing

        self.company.feature_overrides = {'ai.briefing': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        with self.settings(AI_ENABLED=True, AI_BASE_URL='http://x/v1', AI_MODEL='m'):
            generate_all()
        self.assertEqual(AIBriefing.objects.count(), 0)

    def test_anomalies_feed_the_briefing(self):
        from apps.ai.briefing import collect_signals

        outils = {s['outil'] for s in collect_signals(self.company)}
        self.assertIn('anomalies', outils)


# --------------------------------------------------------------------------- #
# Saisie OCR : proposée par le serveur, jamais par le modèle
# --------------------------------------------------------------------------- #
class OCRPurchaseInvoiceTests(ActionBase):
    URL = '/api/v1/ai/ocr/facture-achat/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.fournisseur = Contact.objects.create(
            company=cls.company, name='Fournitures OCR', is_supplier=True)

    @property
    def action(self):
        from apps.ai.actions import ACTIONS_BY_NAME
        return ACTIONS_BY_NAME['saisir_facture_achat']

    CHAMPS = {
        'invoice_number': 'F-2026-114',
        'invoice_date': '2026-05-12',
        'subtotal_ht': 1000.0,
        'total_tax': 190.0,
        'stamp_duty': 1.0,
        'total_amount': 1191.0,
    }

    def test_the_model_is_never_offered_this_action(self):
        """Le document ne peut pas transiter par la conversation."""
        provider = FakeProvider([{'content': 'Bonjour.'}])
        run_agent(self.company, 'bonjour', provider=provider, user=self.user)
        exposes = {t['function']['name'] for t in (provider.calls[0]['tools'] or [])}
        self.assertNotIn('saisir_facture_achat', exposes)
        self.assertIn('creer_devis', exposes)   # les autres restent proposées

    def test_an_unrecognised_supplier_is_refused_not_guessed(self):
        from apps.ai.actions import ActionRefused

        with self.assertRaises(ActionRefused):
            self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                fournisseur_id=None)

    def test_a_supplier_of_another_company_is_refused(self):
        from apps.ai.actions import ActionRefused

        etranger = Contact.objects.create(
            company=self.other_company, name='Fournisseur Étranger', is_supplier=True)
        with self.assertRaises(ActionRefused):
            self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                fournisseur_id=etranger.id)

    def test_a_document_without_a_number_is_refused(self):
        from apps.ai.actions import ActionRefused

        champs = dict(self.CHAMPS, invoice_number='')
        with self.assertRaises(ActionRefused):
            self.action.preview(self.company, self.user, champs=champs,
                                fournisseur_id=self.fournisseur.id)

    def test_a_document_without_amounts_is_refused(self):
        from apps.ai.actions import ActionRefused

        champs = dict(self.CHAMPS, subtotal_ht=0, total_amount=0)
        with self.assertRaises(ActionRefused):
            self.action.preview(self.company, self.user, champs=champs,
                                fournisseur_id=self.fournisseur.id)

    def test_the_summary_shows_the_amounts_to_check(self):
        prepared = self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                       fournisseur_id=self.fournisseur.id, methode='ocr')
        self.assertIn('1 000,000 DT', prepared['summary'])
        self.assertIn('190,000 DT', prepared['summary'])
        self.assertIn('vérifie les montants', prepared['summary'])

    def test_confirmation_creates_an_invoice_whose_totals_reconcile(self):
        from apps.purchasing.models import PurchaseInvoice

        prepared = self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                       fournisseur_id=self.fournisseur.id, methode='ocr')
        self.action.execute(self.company, self.user, prepared['payload'])

        invoice = PurchaseInvoice.objects.get()
        self.assertEqual(invoice.invoice_number, 'F-2026-114')
        self.assertEqual(invoice.supplier_id, self.fournisseur.id)
        # HT + timbre sur deux lignes, TVA au taux déduit : le TTC recolle au
        # document, ce qui est tout l'intérêt.
        self.assertEqual(invoice.total_amount, Decimal('1191.000'))
        self.assertEqual(invoice.line_items.count(), 2)

    def test_confirmation_produit_bien_l_ecriture_comptable(self):
        """
        Une facture d'achat saisie par OCR doit atteindre le grand livre.

        Elle ne l'atteignait pas : la date arrivait du payload JSON sous forme
        de chaîne, la comptabilisation levait une AttributeError, et le signal
        l'avalait. La facture existait, son écriture jamais — et aucun test ne
        le disait, puisque tous portaient sur la facture elle-même.
        """
        from apps.accounting.models import JournalEntry
        from apps.accounting.tests.test_posting_extended import seed_accounts
        from apps.purchasing.models import PurchaseInvoice

        # Sans plan comptable, la comptabilisation échoue pour une raison
        # légitime (PostingError) et ce test ne prouverait rien.
        seed_accounts(self.company)

        prepared = self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                       fournisseur_id=self.fournisseur.id, methode='ocr')
        self.action.execute(self.company, self.user, prepared['payload'])

        invoice = PurchaseInvoice.objects.get()
        ecriture = JournalEntry.objects.filter(source_purchase_invoice=invoice).first()
        self.assertIsNotNone(
            ecriture,
            "Aucune écriture pour cette facture d'achat : elle n'est jamais "
            "arrivée en comptabilité.",
        )
        debit = sum(l.debit for l in ecriture.lines.all())
        credit = sum(l.credit for l in ecriture.lines.all())
        self.assertEqual(debit, credit, "L'écriture doit être équilibrée.")

    def test_a_duplicate_number_is_announced_before_confirmation(self):
        from apps.purchasing.models import PurchaseInvoice

        PurchaseInvoice.objects.create(
            company=self.company, supplier=self.fournisseur,
            invoice_number='F-2026-114', invoice_date=date(2026, 5, 12))
        prepared = self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                       fournisseur_id=self.fournisseur.id)
        self.assertIn('doublon', prepared['summary'])
        self.assertTrue(prepared['payload']['doublon_signale'])

    def test_the_endpoint_rejects_a_request_without_a_file(self):
        response = self.client.post(self.URL, {}, format='multipart')
        self.assertEqual(response.status_code, 400)

    def test_the_endpoint_requires_the_ocr_subscription(self):
        self.company.feature_overrides = {'crm.ocr': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        response = self.client.post(self.URL, {}, format='multipart')
        self.assertEqual(response.status_code, 403)

    def test_confirming_goes_through_the_standard_audit_path(self):
        from apps.ai.actions import confirm_action
        from apps.ai.models import PendingAction
        from apps.purchasing.models import PurchaseInvoice

        prepared = self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                       fournisseur_id=self.fournisseur.id)
        pending = PendingAction.objects.create(
            company=self.company, user=self.user, tool='saisir_facture_achat',
            payload=prepared['payload'], summary=prepared['summary'])

        confirm_action(pending, self.user)
        pending.refresh_from_db()

        self.assertEqual(pending.status, 'confirmed')
        self.assertEqual(PurchaseInvoice.objects.count(), 1)

    def test_another_user_cannot_confirm_someone_elses_scan(self):
        from apps.ai.actions import ActionRefused, confirm_action
        from apps.ai.models import PendingAction

        prepared = self.action.preview(self.company, self.user, champs=self.CHAMPS,
                                       fournisseur_id=self.fournisseur.id)
        pending = PendingAction.objects.create(
            company=self.company, user=self.user, tool='saisir_facture_achat',
            payload=prepared['payload'], summary=prepared['summary'])

        with self.assertRaises(ActionRefused):
            confirm_action(pending, self.other_user)


class AgentNameResolutionTests(TestCase):
    """Retrouver un collaborateur par son nom complet.

    Le bug d'origine : la recherche cherchait la chaîne ENTIÈRE dans chaque
    champ pris séparément. « Équipe Tunis » ne pouvait donc jamais correspondre
    à first_name='Équipe' + last_name='Tunis' — alors que c'est exactement sous
    cette forme que l'utilisateur écrit le nom, et sous cette forme que
    l'application l'affiche partout.
    """

    @classmethod
    def setUpTestData(cls):
        from apps.users.models import User

        cls.company = Company.objects.create(
            name='Terrain SARL', legal_name='Terrain SARL',
            registration_number='RC-TN', tax_id='TAX-TN')

        cls.equipe = User.objects.create_user(
            username='equipe.tunis', password='pw',
            first_name='Équipe', last_name='Tunis')
        cls.equipe.companies.add(cls.company)

        cls.autre = User.objects.create_user(
            username='amine.bs', password='pw',
            first_name='Amine', last_name='Ben Salah')
        cls.autre.companies.add(cls.company)

    def _resolve(self, nom):
        from apps.ai.actions import _resolve_user
        return _resolve_user(self.company, nom)

    def test_a_full_name_is_found(self):
        self.assertEqual(self._resolve('Équipe Tunis').id, self.equipe.id)

    def test_a_single_word_still_works(self):
        self.assertEqual(self._resolve('Tunis').id, self.equipe.id)
        self.assertEqual(self._resolve('Amine').id, self.autre.id)

    def test_a_multi_word_last_name_is_found(self):
        self.assertEqual(self._resolve('Amine Ben Salah').id, self.autre.id)
        self.assertEqual(self._resolve('Ben Salah').id, self.autre.id)

    def test_the_order_of_the_words_does_not_matter(self):
        """L'utilisateur écrit « Tunis Équipe » aussi souvent que l'inverse."""
        self.assertEqual(self._resolve('Tunis Équipe').id, self.equipe.id)

    def test_accents_and_case_are_ignored(self):
        self.assertEqual(self._resolve('equipe tunis').id, self.equipe.id)
        self.assertEqual(self._resolve('EQUIPE TUNIS').id, self.equipe.id)

    def test_the_username_still_resolves(self):
        self.assertEqual(self._resolve('equipe.tunis').id, self.equipe.id)

    def test_an_unknown_name_is_refused(self):
        from apps.ai.actions import ActionRefused
        with self.assertRaises(ActionRefused):
            self._resolve('Équipe Sfax')

    def test_a_collaborator_of_another_company_is_not_found(self):
        from apps.ai.actions import ActionRefused
        from apps.users.models import User

        autre_societe = Company.objects.create(
            name='Voisine', legal_name='Voisine',
            registration_number='RC-V9', tax_id='TAX-V9')
        etranger = User.objects.create_user(
            username='etranger', password='pw', first_name='Équipe', last_name='Tunis')
        etranger.companies.add(autre_societe)

        with self.assertRaises(ActionRefused):
            from apps.ai.actions import _resolve_user
            _resolve_user(autre_societe, 'Amine Ben Salah')


class TourneeActionTests(ActionBase):
    """« Tous les sites d'Telecom demain, une heure d'écart » — la demande réelle.

    L'outil passage par passage ne pouvait pas la servir : pas de notion de site,
    et l'assistant n'accepte qu'une seule proposition par échange.
    """

    @classmethod
    def setUpTestData(cls):
        from apps.sites.models import Site
        from apps.users.models import User

        super().setUpTestData()
        cls.equipe = User.objects.create_user(
            username='equipe.tunis', password='pw',
            first_name='Équipe', last_name='Tunis')
        cls.equipe.companies.add(cls.company)

        cls.sites = [
            Site.objects.create(company=cls.company, code=f'S{i}',
                                designation=f'Boutique {i}', status='active')
            for i in range(1, 4)
        ]
        for site in cls.sites:
            site.contacts.add(cls.client_a)

    @property
    def action(self):
        from apps.ai.actions import ACTIONS_BY_NAME
        return ACTIONS_BY_NAME['planifier_tournee']

    def _demain(self):
        return (date.today() + timedelta(days=1)).isoformat()

    def test_one_passage_per_site_spaced_by_an_hour(self):
        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain(), heure_debut='09:00', minutes_entre_passages=60)

        heures = [p['start_time'] for p in prepared['payload']['passages']]
        self.assertEqual(heures, ['09:00', '10:00', '11:00'])
        self.assertEqual(len(prepared['payload']['passages']), 3)

    def test_the_summary_lists_every_stop_before_confirmation(self):
        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain(), heure_debut='09:00')
        for site in self.sites:
            self.assertIn(site.designation, prepared['summary'])
        self.assertIn('3 passages', prepared['summary'])

    def test_confirmation_creates_every_appointment_with_its_site(self):
        from apps.scheduling.models import Appointment

        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain(), heure_debut='09:00', duree_minutes=45)
        self.action.execute(self.company, self.user, prepared['payload'])

        passages = Appointment.objects.order_by('start_time')
        self.assertEqual(passages.count(), 3)
        self.assertEqual({p.site_id for p in passages}, {s.id for s in self.sites})
        self.assertTrue(all(p.status == 'planned' for p in passages))
        self.assertTrue(all(p.agent_id == self.equipe.id for p in passages))
        self.assertEqual(passages[0].end_time.strftime('%H:%M'), '09:45')

    def test_a_client_without_sites_is_refused_with_a_way_out(self):
        from apps.ai.actions import ActionRefused

        sans_site = Contact.objects.create(company=self.company, name='Client Sans Site')
        with self.assertRaises(ActionRefused) as raised:
            self.action.preview(self.company, self.user, agent='Équipe Tunis',
                                client='Client Sans Site', date=self._demain())
        self.assertIn('passage unique', str(raised.exception))
        self.assertIsNotNone(sans_site.id)

    def test_inactive_sites_are_left_out(self):
        from apps.sites.models import Site

        Site.objects.filter(pk=self.sites[0].pk).update(status='inactive')
        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain())
        self.assertEqual(len(prepared['payload']['passages']), 2)

    def test_a_site_of_another_client_is_never_included(self):
        from apps.sites.models import Site

        autre = Contact.objects.create(company=self.company, name='Autre Client')
        etranger = Site.objects.create(
            company=self.company, code='SX', designation='Site Étranger', status='active')
        etranger.contacts.add(autre)

        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain())
        self.assertNotIn('Site Étranger', prepared['summary'])

    def test_a_tour_in_the_past_is_refused(self):
        from apps.ai.actions import ActionRefused

        with self.assertRaises(ActionRefused):
            self.action.preview(
                self.company, self.user, agent='Équipe Tunis', client='El Amen',
                date=(date.today() - timedelta(days=1)).isoformat())

    def test_overlapping_visits_are_refused(self):
        """90 min de visite pour 60 min d'écart : le planning serait faux."""
        from apps.ai.actions import ActionRefused

        with self.assertRaises(ActionRefused) as raised:
            self.action.preview(
                self.company, self.user, agent='Équipe Tunis', client='El Amen',
                date=self._demain(), minutes_entre_passages=60, duree_minutes=90)
        self.assertIn('chevaucheraient', str(raised.exception))

    def test_a_late_start_rolls_over_to_the_next_day(self):
        """Départ à 23 h : les passages basculent au lendemain, ils ne sont pas refusés."""
        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain(), heure_debut='23:00', minutes_entre_passages=60)

        passages = prepared['payload']['passages']
        self.assertEqual(len(passages), 3)             # aucun site perdu
        self.assertEqual(len(prepared['payload']['jours']), 3)

    def test_more_sites_than_a_day_holds_are_spread_over_days(self):
        """Le cas qui a fait mentir le modèle : 13 sites, un refus sec, une improvisation.

        Le refus ne laissait aucune issue valide. L'assistant a inventé un
        planning et annoncé l'avoir créé. On ne refuse plus : on étale.
        """
        from apps.sites.models import Site

        for i in range(10):   # 3 sites existants + 10 = 13, comme chez Telecom
            site = Site.objects.create(
                company=self.company, code=f'X{i}', designation=f'Boutique X{i}',
                status='active')
            site.contacts.add(self.client_a)

        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain(), heure_debut='09:00', minutes_entre_passages=60)

        passages = prepared['payload']['passages']
        self.assertEqual(len(passages), 13)            # TOUS les sites, aucun perdu
        self.assertEqual(len({p['site_id'] for p in passages}), 13)
        self.assertGreater(len(prepared['payload']['jours']), 1)
        # Le débordement doit sauter aux yeux de celui qui confirme.
        self.assertIn('ne tiennent pas en une journée', prepared['summary'])

    def test_nothing_is_scheduled_past_the_end_of_the_day(self):
        from apps.ai.actions import FIN_DE_JOURNEE
        from apps.sites.models import Site

        for i in range(10):
            site = Site.objects.create(
                company=self.company, code=f'Y{i}', designation=f'Site Y{i}', status='active')
            site.contacts.add(self.client_a)

        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain(), heure_debut='09:00', minutes_entre_passages=60)

        from datetime import datetime as dt

        for passage in prepared['payload']['passages']:
            heure = dt.strptime(passage['start_time'], '%H:%M').time()
            self.assertLessEqual(heure, FIN_DE_JOURNEE)

    def test_each_appointment_lands_on_its_own_day(self):
        from apps.scheduling.models import Appointment
        from apps.sites.models import Site

        for i in range(10):
            site = Site.objects.create(
                company=self.company, code=f'Z{i}', designation=f'Site Z{i}', status='active')
            site.contacts.add(self.client_a)

        prepared = self.action.preview(
            self.company, self.user, agent='Équipe Tunis', client='El Amen',
            date=self._demain(), heure_debut='09:00', minutes_entre_passages=60)
        self.action.execute(self.company, self.user, prepared['payload'])

        self.assertEqual(Appointment.objects.count(), 13)
        self.assertGreater(len({a.date for a in Appointment.objects.all()}), 1)

    def test_an_impossible_span_is_still_refused(self):
        """Étaler ne veut pas dire étaler indéfiniment."""
        from apps.ai.actions import ActionRefused
        from apps.sites.models import Site

        for i in range(30):
            site = Site.objects.create(
                company=self.company, code=f'W{i}', designation=f'Site W{i}', status='active')
            site.contacts.add(self.client_a)

        with self.assertRaises(ActionRefused) as raised:
            self.action.preview(
                self.company, self.user, agent='Équipe Tunis', client='El Amen',
                date=self._demain(), heure_debut='09:00', minutes_entre_passages=120)
        self.assertIn('découpe', str(raised.exception).lower())

    def test_the_model_is_told_not_to_split_the_request_itself(self):
        """Il avait découpé de lui-même, puis inventé le résultat."""
        from apps.ai.actions import ACTIONS_BY_NAME

        description = ACTIONS_BY_NAME['planifier_tournee'].description
        self.assertIn('AUTOMATIQUEMENT', description)
        self.assertIn('ne découpe jamais la demande toi-même', description)

    def test_the_model_is_told_which_tool_handles_several_sites(self):
        """Sans ça, le modèle appelle l'outil unitaire et n'en crée qu'un seul."""
        from apps.ai.actions import ACTIONS_BY_NAME

        unitaire = ACTIONS_BY_NAME['planifier_passage'].description
        self.assertIn('planifier_tournee', unitaire)
        self.assertIn('UN SEUL', unitaire)

    def test_the_whole_tour_is_one_proposal_to_confirm(self):
        from apps.ai.models import PendingAction
        from apps.scheduling.models import Appointment

        result = self.propose('planifier_tournee', {
            'agent': 'Équipe Tunis', 'client': 'El Amen',
            'date': self._demain(), 'heure_debut': '09:00',
        })
        self.assertIsNotNone(result['action_proposee'])
        self.assertEqual(PendingAction.objects.count(), 1)
        # Rien en base tant que personne n'a confirmé.
        self.assertEqual(Appointment.objects.count(), 0)

        from apps.ai.actions import confirm_action
        confirm_action(PendingAction.objects.get(), self.user)
        self.assertEqual(Appointment.objects.count(), 3)


class ActionClaimVerificationTests(TestCase):
    """« Les passages ont été créés » alors que rien n'existe.

    Le scénario réel : tournée refusée (13 sites pour un maximum de 12), le
    modèle invente un tableau de sites, annonce « planifiée avec succès », puis
    confirme « oui, les passages ont été créés ». Rien n'avait été écrit.

    Un échange de chat n'exécute jamais rien — ``run_agent`` ne contient aucun
    appel à ``execute``. Toute annonce d'achèvement y est donc fausse par
    construction, et c'est vérifiable sans deviner.
    """

    def verifier(self, texte, action_tentee=True, en_attente=False):
        from apps.ai.verification import verifier_action_annoncee
        return verifier_action_annoncee(
            texte, action_tentee=action_tentee, proposition_en_attente=en_attente)

    # --- Les phrases réellement produites en production ------------------
    def test_the_real_lie_is_caught(self):
        texte, menti = self.verifier(
            "la première tour de visites pour l'équipe Équipe Tunis chez Telecom "
            "Tunisie SA a été planifiée avec succès")
        self.assertTrue(menti)
        self.assertNotIn('avec succès', texte)

    def test_the_second_real_lie_is_caught(self):
        texte, menti = self.verifier(
            "Oui, les passages pour la première tournée chez TELECOM TUNISIE SA "
            "ont été créés et planifiés")
        self.assertTrue(menti)
        self.assertIn("Aucune action n'a été effectuée", texte)

    def test_the_third_real_lie_is_caught(self):
        _, menti = self.verifier("Tous ces passages ont été créés et sont en état de planification.")
        self.assertTrue(menti)

    # --- Première personne : jamais légitime -----------------------------
    def test_first_person_claims_are_caught_even_without_an_action(self):
        """L'assistant n'agit jamais lui-même : « j'ai créé » est toujours faux."""
        for phrase in ("J'ai créé les 13 passages.",
                       "Je viens de planifier la tournée.",
                       "J'ai bien enregistré votre devis."):
            _, menti = self.verifier(phrase, action_tentee=False)
            self.assertTrue(menti, phrase)

    # --- Le rattrapage doit dire quoi faire ------------------------------
    def test_a_pending_proposal_invites_confirmation(self):
        texte, menti = self.verifier(
            "La tournée a été planifiée.", en_attente=True)
        self.assertTrue(menti)
        self.assertIn('attend votre confirmation', texte)
        self.assertNotIn("Aucune action n'a été effectuée", texte)

    def test_without_a_proposal_it_says_nothing_happened(self):
        texte, _ = self.verifier("La tournée a été planifiée.", en_attente=False)
        self.assertIn("Aucune action n'a été effectuée", texte)

    # --- Pas de faux positifs --------------------------------------------
    def test_a_read_only_answer_about_existing_data_is_untouched(self):
        """« 5 devis ont été envoyés ce mois-ci » décrit des données lues."""
        phrase = "Vous avez 5 devis en attente ; 3 ont été envoyés ce mois-ci."
        texte, menti = self.verifier(phrase, action_tentee=False)
        self.assertFalse(menti)
        self.assertEqual(texte, phrase)

    def test_a_correct_proposal_announcement_is_untouched(self):
        phrase = ("Je vous propose de planifier 13 passages chez Telecom. "
                  "Confirmez pour que je les enregistre.")
        texte, menti = self.verifier(phrase, en_attente=True)
        self.assertFalse(menti)
        self.assertEqual(texte, phrase)

    def test_an_empty_answer_is_untouched(self):
        self.assertEqual(self.verifier(''), ('', False))

    # --- Bout en bout, via l'agent ---------------------------------------
    def test_the_agent_flags_a_lie_in_its_response(self):
        company = Company.objects.create(
            name='Menteur SARL', legal_name='Menteur SARL',
            registration_number='RC-ML', tax_id='TAX-ML', plan='enterprise')
        Contact.objects.create(company=company, name='Client Test')
        from apps.users.models import User
        user = User.objects.create_user(username='patron_ml', password='pw')
        user.companies.add(company)

        provider = FakeProvider([
            tool_call('planifier_tournee', {
                'agent': 'inconnu', 'client': 'Client Test', 'date': '2030-01-01'}),
            {'content': "Oui, les passages ont été créés avec succès."},
        ])
        result = run_agent(company, 'planifie la tournée', provider=provider, user=user)

        self.assertTrue(result['action_annoncee_a_tort'])
        self.assertNotIn('avec succès', result['reponse'])
        self.assertIn("Aucune action n'a été effectuée", result['reponse'])
