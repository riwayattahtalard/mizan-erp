# backend/apps/ai/actions.py
"""
Outils d'écriture de l'assistant : proposer, jamais exécuter.

Chaque outil se décompose en deux temps qui ne se confondent jamais :

* ``preview(company, user, **args)`` — résout les références (un nom de client
  devient un identifiant), valide, calcule les montants, et rend un résumé
  lisible plus une charge utile. **Aucune écriture.**
* ``execute(company, user, payload)`` — rejoue la charte utile préparée par la
  prévisualisation, après confirmation humaine.

Trois limites volontaires, qui définissent ce que l'assistant a le droit d'être :

1. **Il ne produit que des brouillons.** Un devis créé par l'assistant est un
   brouillon sans numéro légal ; un passage est planifié, pas pointé. Rien de
   juridiquement engageant, rien d'irréversible.
2. **Un seul envoi vers l'extérieur, et il est lu avant de partir.** La relance
   d'impayé (``relancer_client``) est la seule action qui sort de l'entreprise.
   Le texte complet de l'email figure dans le récapitulatif : l'utilisateur lit
   mot pour mot ce qui partira avant de confirmer, et le corps est rédigé en
   Python — pas par le modèle — donc les montants sont exacts par construction.
   Rien d'autre ne sort : ni SMS, ni dépôt TTN.
3. **Il ne supprime ni ne modifie l'existant.** Uniquement de la création.

Ces limites tiennent parce qu'elles sont structurelles — il n'existe pas
d'outil de suppression à appeler — et pas parce qu'une consigne le demande
gentiment au modèle.
"""
import unicodedata
from dataclasses import dataclass, field
from datetime import date as date_cls, datetime, time as time_cls, timedelta
from decimal import Decimal, InvalidOperation
from typing import Callable

from django.db.models import Q
from django.utils.timezone import now

from apps.core.money import format_tnd, to_millime


class ActionRefused(Exception):
    """Refus de préparer l'action. Le message repart vers le modèle, qui reformule."""


# --------------------------------------------------------------------------- #
# Helpers de résolution
# --------------------------------------------------------------------------- #
def _decimal(value, label):
    try:
        return Decimal(str(value).replace(',', '.').strip())
    except (InvalidOperation, AttributeError, TypeError):
        raise ActionRefused(f"« {label} » n'est pas un nombre valide : {value!r}.")


def _parse_date(value, label, default=None):
    if not value:
        if default is not None:
            return default
        raise ActionRefused(f"« {label} » est obligatoire (format AAAA-MM-JJ).")
    for pattern in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(str(value).strip(), pattern).date()
        except ValueError:
            continue
    raise ActionRefused(f"Date « {label} » illisible : {value!r}. Utilise AAAA-MM-JJ.")


def _resolve_contact(company, nom):
    """Un nom approximatif vers un client unique, ou un refus explicite.

    L'ambiguïté n'est jamais tranchée à la place de l'utilisateur : si deux
    clients correspondent, on renvoie la liste et on laisse préciser. Un devis
    adressé au mauvais client est exactement le genre d'erreur qu'un assistant
    ne doit pas pouvoir commettre tout seul.
    """
    from apps.contacts.models import Contact

    if not nom or not str(nom).strip():
        raise ActionRefused("Le nom du client est obligatoire.")

    matches = list(Contact.objects.filter(
        company_id=company.id, name__icontains=str(nom).strip(),
    ).only('id', 'name')[:6])

    if not matches:
        raise ActionRefused(f"Aucun client ne correspond à « {nom} ».")
    if len(matches) > 1:
        exact = [c for c in matches if c.name.lower() == str(nom).strip().lower()]
        if len(exact) != 1:
            noms = ', '.join(c.name for c in matches)
            raise ActionRefused(
                f"Plusieurs clients correspondent à « {nom} » : {noms}. Précise lequel.")
        return exact[0]
    return matches[0]


def _fold(text):
    """Minuscules sans accents : « Équipe » et « equipe » doivent se valoir."""
    decompose = unicodedata.normalize('NFKD', str(text or ''))
    return ''.join(c for c in decompose if not unicodedata.combining(c)).lower()


def _resolve_user(company, nom):
    """Un nom approximatif vers un utilisateur de la société.

    Le rapprochement se fait en Python, pas en SQL, pour deux raisons que la
    version précédente ne couvrait pas :

    * **Le nom complet est à cheval sur deux colonnes.** Chercher la chaîne
      entière dans chaque champ séparément ne pouvait jamais faire correspondre
      « Équipe Tunis » à ``first_name='Équipe'`` + ``last_name='Tunis'`` — alors
      que c'est sous cette forme que l'application affiche le nom partout, donc
      sous cette forme que l'utilisateur l'écrit.
    * **Les accents.** ``icontains`` reste sensible aux accents sur PostgreSQL
      comme sur SQLite ; « equipe tunis » ne trouvait rien. Replier les accents
      ici évite d'imposer l'extension ``unaccent`` au déploiement.

    L'effectif d'une société se compte en dizaines : le charger pour le
    rapprocher en mémoire est sans conséquence, et rend la règle lisible.
    """
    from apps.users.models import User

    if not nom or not str(nom).strip():
        raise ActionRefused("Le nom de l'agent est obligatoire.")

    needle = str(nom).strip()
    tokens = [t for t in _fold(needle).split() if t]
    if not tokens:
        raise ActionRefused("Le nom de l'agent est obligatoire.")

    candidats = list(User.objects.filter(
        companies__id=company.id, is_active=True,
    ).only('id', 'first_name', 'last_name', 'username').distinct())

    # Tous les mots doivent se retrouver, dans n'importe quel ordre et
    # n'importe quel champ : « Tunis Équipe » vaut « Équipe Tunis ».
    matches = [
        u for u in candidats
        if all(token in _fold(f'{u.first_name} {u.last_name} {u.username}') for token in tokens)
    ]

    if not matches:
        # Le texte du refus repart vers le modèle : lui donner les noms réels
        # lui permet de proposer une correction au lieu de répéter « introuvable ».
        connus = ', '.join(sorted(
            (u.get_full_name() or u.username) for u in candidats[:8]
        ))
        raise ActionRefused(
            f"Aucun collaborateur ne correspond à « {nom} »."
            + (f" Collaborateurs enregistrés : {connus}." if connus
               else " Aucun collaborateur n'est enregistré dans cette société.")
        )
    if len(matches) > 1:
        exact = [u for u in matches if _fold(u.get_full_name()) == _fold(needle)]
        if len(exact) == 1:
            return exact[0]
        noms = ', '.join(u.get_full_name() or u.username for u in matches[:6])
        raise ActionRefused(f"Plusieurs collaborateurs correspondent : {noms}. Précise lequel.")
    return matches[0]


def _resolve_project(company, nom):
    from apps.projects.models import Project

    if not nom or not str(nom).strip():
        raise ActionRefused("Le nom du projet est obligatoire.")

    needle = str(nom).strip()
    matches = list(Project.objects.filter(company_id=company.id).filter(
        Q(name__icontains=needle) | Q(code__icontains=needle),
    ).only('id', 'name', 'code')[:6])

    if not matches:
        raise ActionRefused(f"Aucun projet ne correspond à « {nom} ».")
    if len(matches) > 1:
        noms = ', '.join(f'{p.code} {p.name}' for p in matches)
        raise ActionRefused(f"Plusieurs projets correspondent : {noms}. Précise lequel.")
    return matches[0]


# --------------------------------------------------------------------------- #
# Devis (brouillon)
# --------------------------------------------------------------------------- #
def preview_devis(company, user, client=None, lignes=None, validite_jours=30):
    if not lignes or not isinstance(lignes, list):
        raise ActionRefused("Il faut au moins une ligne : description, quantité, prix unitaire.")

    contact = _resolve_contact(company, client)

    prepared, total_ht = [], Decimal('0')
    for index, raw in enumerate(lignes, start=1):
        if not isinstance(raw, dict):
            raise ActionRefused(f"Ligne {index} illisible.")
        description = (raw.get('description') or '').strip()
        if not description:
            raise ActionRefused(f"Ligne {index} : description manquante.")
        quantity = _decimal(raw.get('quantite', 1), f'quantité (ligne {index})')
        unit_price = _decimal(raw.get('prix_unitaire'), f'prix unitaire (ligne {index})')
        if quantity <= 0 or unit_price < 0:
            raise ActionRefused(f"Ligne {index} : quantité ou prix invalide.")

        line_total = to_millime(quantity * unit_price)
        total_ht += line_total
        prepared.append({
            'description': description[:500],
            'quantity': str(quantity),
            'unit_price': str(to_millime(unit_price)),
            'line_total': str(line_total),
        })

    total_ht = to_millime(total_ht)
    lignes_txt = '\n'.join(
        f"  • {l['description']} — {l['quantity']} × {format_tnd(l['unit_price'])} "
        f"= {format_tnd(l['line_total'])}"
        for l in prepared
    )
    summary = (
        f"Créer un devis en brouillon pour {contact.name} :\n{lignes_txt}\n"
        f"Total HT : {format_tnd(total_ht)} — validité {validite_jours} jours.\n"
        "Le devis restera en brouillon, sans numéro définitif et sans envoi au client."
    )
    return {
        'summary': summary,
        'payload': {
            'contact_id': contact.id,
            'contact_name': contact.name,
            'lignes': prepared,
            'validite_jours': int(validite_jours or 30),
            'total_ht': str(total_ht),
        },
    }


def execute_devis(company, user, payload):
    from apps.billing.models import SalesOrder, SalesOrderItem

    order = SalesOrder.objects.create(
        company=company,
        contact_id=payload['contact_id'],
        order_date=now(),
        validity_date=date_cls.today() + timedelta(days=payload['validite_jours']),
        status='draft',
        vendor=user,
        notes="Préparé par l'assistant IA, à relire avant envoi.",
    )
    for index, line in enumerate(payload['lignes'], start=1):
        SalesOrderItem.objects.create(
            sales_order=order,
            description=line['description'],
            quantity=Decimal(line['quantity']),
            unit_price=Decimal(line['unit_price']),
            sequence=index,
        )
    order.refresh_from_db()
    return {
        'message': f"Devis {order.order_number} créé en brouillon pour {payload['contact_name']}.",
        'objet_id': order.id,
        'ou_trouver': 'Facturation → Devis, filtre Brouillons',
    }


# --------------------------------------------------------------------------- #
# Passage (planifié)
# --------------------------------------------------------------------------- #
def preview_passage(company, user, agent=None, client=None, date=None, heure=None,
                    duree_minutes=None):
    contact = _resolve_contact(company, client)
    worker = _resolve_user(company, agent)
    when = _parse_date(date, 'date')

    if when < date_cls.today():
        raise ActionRefused("On ne planifie pas un passage dans le passé.")

    try:
        start = datetime.strptime((heure or '08:00').strip(), '%H:%M').time()
    except ValueError:
        raise ActionRefused(f"Heure illisible : {heure!r}. Utilise HH:MM.")

    end = None
    if duree_minutes:
        minutes = int(_decimal(duree_minutes, 'durée'))
        end = (datetime.combine(when, start) + timedelta(minutes=minutes)).time()

    who = worker.get_full_name() or worker.username
    summary = (
        f"Planifier un passage de {who} chez {contact.name} "
        f"le {when.strftime('%d/%m/%Y')} à {start.strftime('%H:%M')}"
        + (f" (durée prévue {duree_minutes} min)." if end else ".")
    )
    return {
        'summary': summary,
        'payload': {
            'agent_id': worker.id, 'agent_name': who,
            'client_id': contact.id, 'client_name': contact.name,
            'date': when.isoformat(),
            'start_time': start.strftime('%H:%M'),
            'end_time': end.strftime('%H:%M') if end else None,
        },
    }


def execute_passage(company, user, payload):
    from apps.scheduling.models import Appointment

    appointment = Appointment.objects.create(
        company=company,
        agent_id=payload['agent_id'],
        client_id=payload['client_id'],
        date=payload['date'],
        start_time=payload['start_time'],
        end_time=payload['end_time'],
        status='planned',
        created_by=user,
        notes="Planifié via l'assistant IA.",
    )
    return {
        'message': (f"Passage planifié : {payload['agent_name']} chez "
                    f"{payload['client_name']} le {payload['date']}."),
        'objet_id': appointment.id,
        'ou_trouver': 'Planning',
    }


# --------------------------------------------------------------------------- #
# Tournée : un passage par site d'un même client
# --------------------------------------------------------------------------- #
# Fin de journée : au-delà, on passe au lendemain plutôt que de poser un
# passage à 21 h. Un refus sec serait pire — mesuré en production : confronté à
# « 13 sites, maximum 12 », le modèle a inventé un planning de toutes pièces et
# annoncé l'avoir créé. Une impasse n'est jamais neutre, elle pousse à improviser.
FIN_DE_JOURNEE = time_cls(18, 0)

# Bornes hautes, pour que le récapitulatif reste relisible d'un coup d'œil et
# qu'une erreur de saisie ne pose pas trois semaines de planning.
MAX_JOURS_TOURNEE = 5
MAX_PASSAGES_TOURNEE = 40

_JOURS_FR = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']


def _jour_en_français(jour):
    return f"{_JOURS_FR[jour.weekday()]} {jour.strftime('%d/%m/%Y')}"


def _sites_du_client(company, contact):
    """Sites actifs rattachés à ce client, dans un ordre stable."""
    from apps.sites.models import Site

    return list(Site.objects.filter(
        company_id=company.id, contacts=contact, status='active',
    ).only('id', 'code', 'designation').order_by('code', 'designation'))


def preview_tournee(company, user, agent=None, client=None, date=None,
                    heure_debut=None, minutes_entre_passages=60, duree_minutes=None):
    """Prépare un passage par site d'un client, espacés dans la journée.

    C'est la demande réelle du terrain — « l'équipe passe demain sur tous les
    sites d'Telecom, une heure d'écart » — que l'outil passage par passage ne
    savait pas exprimer : il fallait douze échanges, et l'assistant n'accepte
    qu'une proposition à la fois.
    """
    contact = _resolve_contact(company, client)
    worker = _resolve_user(company, agent)
    when = _parse_date(date, 'date')

    if when < date_cls.today():
        raise ActionRefused("On ne planifie pas une tournée dans le passé.")

    sites = _sites_du_client(company, contact)
    if not sites:
        raise ActionRefused(
            f"Aucun site actif n'est rattaché à {contact.name}. Pour un passage "
            "unique au siège du client, utilise la planification d'un passage.")
    if len(sites) > MAX_PASSAGES_TOURNEE:
        raise ActionRefused(
            f"{contact.name} compte {len(sites)} sites actifs, au-delà des "
            f"{MAX_PASSAGES_TOURNEE} passages qu'une même tournée peut couvrir. "
            "Découpe la demande, par exemple par ville.")

    try:
        depart = datetime.strptime((heure_debut or '08:00').strip(), '%H:%M').time()
    except ValueError:
        raise ActionRefused(f"Heure illisible : {heure_debut!r}. Utilise HH:MM.")

    ecart = int(_decimal(minutes_entre_passages or 60, 'écart entre passages'))
    if ecart <= 0:
        raise ActionRefused("L'écart entre deux passages doit être d'au moins une minute.")

    duree = int(_decimal(duree_minutes, 'durée')) if duree_minutes else None
    if duree and duree > ecart:
        raise ActionRefused(
            f"Chaque passage durerait {duree} min alors que les départs sont espacés de "
            f"{ecart} min : les interventions se chevaucheraient.")

    # Ce qui ne tient pas dans la journée bascule au lendemain, à la même heure
    # de départ. « Tous les sites » veut dire tous les sites — pas les douze
    # premiers, et surtout pas un refus.
    jour = when
    curseur = datetime.combine(jour, depart)
    prepared = []
    for site in sites:
        fin_visite = curseur + timedelta(minutes=duree or 0)
        if fin_visite.time() > FIN_DE_JOURNEE or fin_visite.date() != jour:
            jour += timedelta(days=1)
            if (jour - when).days >= MAX_JOURS_TOURNEE:
                raise ActionRefused(
                    f"Il faudrait plus de {MAX_JOURS_TOURNEE} jours pour couvrir les "
                    f"{len(sites)} sites de {contact.name} avec {ecart} min d'écart. "
                    "Augmente le rythme, ou découpe la demande.")
            curseur = datetime.combine(jour, depart)

        prepared.append({
            'site_id': site.id,
            'site_label': f'{site.code} — {site.designation}'.strip(' —'),
            'date': jour.isoformat(),
            'start_time': curseur.strftime('%H:%M'),
            'end_time': ((curseur + timedelta(minutes=duree)).strftime('%H:%M')
                         if duree else None),
        })
        curseur += timedelta(minutes=ecart)

    jours = sorted({p['date'] for p in prepared})

    who = worker.get_full_name() or worker.username

    blocs = []
    for date_iso in jours:
        du_jour = [p for p in prepared if p['date'] == date_iso]
        entete = _jour_en_français(date_cls.fromisoformat(date_iso))
        lignes = '\n'.join(
            f"    • {p['start_time']}" + (f"–{p['end_time']}" if p['end_time'] else '')
            + f" — {p['site_label']}"
            for p in du_jour
        )
        blocs.append(f"  {entete} ({len(du_jour)} passages) :\n{lignes}")

    etalement = (f"sur {len(jours)} jours" if len(jours) > 1
                 else f"le {_jour_en_français(when)}")
    summary = (
        f"Planifier {len(prepared)} passages pour {who} chez {contact.name}, "
        f"un par site, {ecart} min d'écart, {etalement} :\n"
        + '\n'.join(blocs)
        + "\nTous les passages seront créés au statut « planifié » — le pointage reste "
        "à faire sur place."
    )
    if len(jours) > 1:
        # Le débordement est une décision, pas un détail : il doit sauter aux
        # yeux de celui qui confirme, week-end compris.
        summary += (f"\n⚠️ Les {len(sites)} sites ne tiennent pas en une journée : "
                    f"la tournée s'étale jusqu'au {_jour_en_français(date_cls.fromisoformat(jours[-1]))}.")
    return {
        'summary': summary,
        'payload': {
            'agent_id': worker.id, 'agent_name': who,
            'client_id': contact.id, 'client_name': contact.name,
            'date': when.isoformat(),
            'jours': jours,
            'passages': prepared,
        },
    }


def execute_tournee(company, user, payload):
    from apps.scheduling.models import Appointment

    # ``confirm_action`` enveloppe déjà l'exécution dans une transaction : la
    # tournée s'écrit en entier ou pas du tout. Un planning à moitié posé serait
    # pire que pas de planning.
    crees = Appointment.objects.bulk_create([
        Appointment(
            company=company,
            agent_id=payload['agent_id'],
            client_id=payload['client_id'],
            site_id=passage['site_id'],
            date=passage['date'],
            start_time=passage['start_time'],
            end_time=passage['end_time'],
            status='planned',
            created_by=user,
            notes="Planifié via l'assistant IA (tournée).",
        )
        for passage in payload['passages']
    ])
    jours = payload.get('jours') or [payload['date']]
    quand = (f"le {payload['date']}" if len(jours) == 1
             else f"du {jours[0]} au {jours[-1]}")
    return {
        'message': (f"{len(crees)} passages planifiés pour {payload['agent_name']} "
                    f"chez {payload['client_name']} {quand}."),
        'objet_id': crees[0].id if crees else None,
        'ou_trouver': 'Planning',
    }


# --------------------------------------------------------------------------- #
# Tâche de projet
# --------------------------------------------------------------------------- #
def preview_tache(company, user, projet=None, intitule=None, echeance=None, assigne_a=None):
    project = _resolve_project(company, projet)
    if not intitule or not str(intitule).strip():
        raise ActionRefused("L'intitulé de la tâche est obligatoire.")

    due = _parse_date(echeance, 'échéance') if echeance else None
    assignee = _resolve_user(company, assigne_a) if assigne_a else None

    summary = f"Ajouter la tâche « {intitule.strip()} » au projet {project.code} — {project.name}"
    if assignee:
        summary += f", assignée à {assignee.get_full_name() or assignee.username}"
    if due:
        summary += f", échéance {due.strftime('%d/%m/%Y')}"
    return {
        'summary': summary + '.',
        'payload': {
            'project_id': project.id, 'project_label': f'{project.code} {project.name}',
            'name': str(intitule).strip()[:255],
            'due_date': due.isoformat() if due else None,
            'assignee_id': assignee.id if assignee else None,
        },
    }


def execute_tache(company, user, payload):
    from apps.projects.models import ProjectTask

    task = ProjectTask.objects.create(
        company=company,
        project_id=payload['project_id'],
        name=payload['name'],
        due_date=payload['due_date'],
        assignee_id=payload['assignee_id'],
    )
    return {
        'message': f"Tâche « {payload['name']} » ajoutée au projet {payload['project_label']}.",
        'objet_id': task.id,
        'ou_trouver': 'Projets → fiche du projet',
    }


# --------------------------------------------------------------------------- #
# Saisie de temps
# --------------------------------------------------------------------------- #
def preview_temps(company, user, projet=None, minutes=None, date=None, note=None):
    project = _resolve_project(company, projet)
    when = _parse_date(date, 'date', default=date_cls.today())
    duration = int(_decimal(minutes, 'minutes'))

    if duration <= 0:
        raise ActionRefused("La durée doit être supérieure à zéro.")
    if duration > 24 * 60:
        raise ActionRefused("Plus de 24 h sur une journée : vérifie la durée.")

    hours = round(duration / 60, 2)
    summary = (
        f"Enregistrer {hours} h ({duration} min) sur le projet "
        f"{project.code} — {project.name}, au {when.strftime('%d/%m/%Y')}, à ton nom."
    )
    return {
        'summary': summary,
        'payload': {
            'project_id': project.id, 'project_label': f'{project.code} {project.name}',
            'minutes': duration, 'date': when.isoformat(),
            'note': (note or '').strip()[:255],
        },
    }


def execute_temps(company, user, payload):
    from apps.projects.models import TimeEntry

    entry = TimeEntry.objects.create(
        company=company,
        project_id=payload['project_id'],
        user=user,
        date=payload['date'],
        minutes=payload['minutes'],
        note=payload['note'] or "Saisi via l'assistant",
        source='manual',
    )
    return {
        'message': (f"{round(payload['minutes'] / 60, 2)} h enregistrées sur "
                    f"{payload['project_label']}."),
        'objet_id': entry.id,
        'ou_trouver': 'Projets → fiche du projet → Temps passé',
    }


# --------------------------------------------------------------------------- #
# Relance d'impayé (le seul envoi vers l'extérieur)
# --------------------------------------------------------------------------- #
# Au-delà, l'email devient illisible : on détaille les plus anciennes et on
# renvoie au total, qui lui reste exact.
MAX_LIGNES_RELANCE = 20


def _factures_impayees(company, contact):
    """Factures ouvertes d'un client, les plus en retard d'abord.

    Mêmes critères que le rapport « encours clients » (``reports.unpaid_invoices``)
    : une relance qui n'annonce pas le montant de la page Facturation serait
    contestée par le client, et à raison.
    """
    from apps.billing.models import Invoice

    return list(Invoice.objects.filter(
        company_id=company.id, contact_id=contact.id, document_type='invoice',
        is_archived=False, remaining_amount__gt=0,
    ).exclude(status__in=['draft', 'cancelled']).order_by('due_date', 'invoice_date'))


def _corps_relance(company, contact, factures, total, today):
    """Rédige l'email. En Python, délibérément.

    Le modèle n'écrit pas une ligne de ce texte. Il déforme les millimes (voir
    ``apps.ai.verification``), et une relance est un document contractuel : le
    montant réclamé doit être celui de la facture, au millime, sans exception.
    L'assistant sert à décider QUI relancer, pas à rédiger les chiffres.
    """
    lignes = []
    for facture in factures[:MAX_LIGNES_RELANCE]:
        ligne = f"  • Facture {facture.invoice_number or '(sans numéro)'}"
        if facture.invoice_date:
            ligne += f" du {facture.invoice_date.strftime('%d/%m/%Y')}"
        if facture.due_date:
            retard = (today - facture.due_date).days
            ligne += (f", échéance {facture.due_date.strftime('%d/%m/%Y')}"
                      + (f" (dépassée de {retard} j)" if retard > 0 else ''))
        lignes.append(ligne + f" : {format_tnd(facture.remaining_amount)}")

    reste = len(factures) - len(lignes)
    if reste > 0:
        lignes.append(f"  • … et {reste} autre(s) facture(s).")

    emetteur = company.legal_name or company.name
    corps = [
        f"Bonjour {contact.name},",
        '',
        "Sauf erreur ou règlement croisé avec ce message, les factures suivantes "
        "restent à ce jour en attente de règlement :",
        '',
        *lignes,
        '',
        f"Total restant dû : {format_tnd(total)}",
        '',
        "Nous vous remercions de bien vouloir procéder au règlement, ou de nous "
        "indiquer la date à laquelle il interviendra.",
        '',
        "Cordialement,",
        emetteur,
    ]
    if company.phone:
        corps.append(company.phone)
    return '\n'.join(corps)


def preview_relance(company, user, nom_client=None):
    contact = _resolve_contact(company, nom_client)

    email = (contact.email or contact.contact_person_email or '').strip()
    if not email:
        raise ActionRefused(
            f"{contact.name} n'a pas d'adresse email dans sa fiche : impossible de "
            "préparer une relance par email.")

    factures = _factures_impayees(company, contact)
    total = to_millime(sum((f.remaining_amount for f in factures), Decimal('0')))
    if not factures or total <= 0:
        raise ActionRefused(f"{contact.name} n'a aucune facture impayée : rien à relancer.")

    today = date_cls.today()
    sujet = f"Relance : {len(factures)} facture(s) en attente — {company.legal_name or company.name}"
    corps = _corps_relance(company, contact, factures, total, today)

    # Le récapitulatif contient l'email COMPLET, pas un résumé. C'est ce que
    # l'utilisateur valide : il doit lire ce qui partira, mot pour mot, et à qui.
    summary = (
        f"Envoyer un email de relance de {format_tnd(total)} à {contact.name} "
        f"<{email}>, portant sur {len(factures)} facture(s).\n\n"
        f"Objet : {sujet}\n\n{corps}"
    )
    return {
        'summary': summary,
        'payload': {
            'contact_id': contact.id,
            'contact_name': contact.name,
            'email': email,
            'sujet': sujet,
            'corps': corps,
            'total': str(total),
            # Niveau de relance par facture, pour la trace anti-doublon.
            'factures': [{
                'id': f.id,
                'niveau_jours': max((today - f.due_date).days, 0) if f.due_date else 0,
            } for f in factures],
        },
    }


def execute_relance(company, user, payload):
    from apps.billing.models import InvoiceReminder
    from apps.core.emailing import EmailNotConfigured, send_company_email

    try:
        send_company_email(
            company, payload['email'], payload['sujet'], payload['corps'],
            reply_to=user.email or None,
        )
    except EmailNotConfigured as exc:
        # Message actionnable plutôt qu'une trace SMTP : la cause est un réglage
        # manquant, et l'utilisateur peut aller le corriger.
        raise ActionRefused(str(exc))

    # Trace anti-doublon, partagée avec les relances automatiques : une facture
    # ne reçoit qu'une relance par niveau. ``ignore_conflicts`` parce que le
    # mail est DÉJÀ parti — échouer ici ne le rattraperait pas, et ferait
    # basculer la proposition en « échec » alors qu'elle a abouti.
    InvoiceReminder.objects.bulk_create([
        InvoiceReminder(company=company, invoice_id=f['id'], level_days=f['niveau_jours'],
                        sent_to=payload['email'], success=True)
        for f in payload['factures']
    ], ignore_conflicts=True)

    return {
        'message': (f"Relance de {format_tnd(Decimal(payload['total']))} envoyée à "
                    f"{payload['contact_name']} ({payload['email']})."),
        'objet_id': payload['contact_id'],
        'ou_trouver': f"Contacts → {payload['contact_name']}, onglet Factures",
    }


# --------------------------------------------------------------------------- #
# Facture d'achat depuis un document (OCR)
# --------------------------------------------------------------------------- #
def preview_facture_achat(company, user, champs=None, fournisseur_id=None,
                          document=None, nom_document='', methode=''):
    """Prépare la saisie d'une facture fournisseur lue par l'OCR.

    L'extraction (``apps.purchasing.ocr``) est faite avant d'arriver ici, et
    elle est heuristique : le rôle de cette fonction est de refuser tout ce qui
    n'est pas exploitable plutôt que de laisser passer une facture à moitié
    lue. Ce qui manque est nommé, pour que l'utilisateur sache quoi corriger.
    """
    from apps.contacts.models import Contact

    champs = champs or {}

    supplier = Contact.objects.filter(
        id=fournisseur_id, company_id=company.id, is_supplier=True,
    ).first() if fournisseur_id else None
    if supplier is None:
        raise ActionRefused(
            "Le fournisseur n'a pas été reconnu sur le document. Indique-le "
            "avant de valider la saisie.")

    numero = (champs.get('invoice_number') or '').strip()
    if not numero:
        raise ActionRefused("Le numéro de facture n'a pas été lu sur le document.")

    when = _parse_date(champs.get('invoice_date'), 'date de facture')

    total_ttc = _decimal(champs.get('total_amount') or 0, 'total TTC')
    total_ht = _decimal(champs.get('subtotal_ht') or 0, 'total HT')
    tva = _decimal(champs.get('total_tax') or 0, 'TVA')
    timbre = _decimal(champs.get('stamp_duty') or 0, 'droit de timbre')
    if total_ttc <= 0 and total_ht <= 0:
        raise ActionRefused("Aucun montant exploitable n'a été lu sur le document.")
    if total_ht <= 0:
        total_ht = to_millime(total_ttc - tva - timbre)

    # Taux déduit du couple (HT, TVA) plutôt que de la valeur devinée par
    # l'OCR : les totaux doivent se reconstituer à partir des lignes, sinon la
    # facture enregistrée ne correspond plus au document.
    taux = to_millime(tva / total_ht) if total_ht > 0 and tva > 0 else Decimal('0')

    duplicata = _facture_achat_existante(company, supplier, numero)

    lignes = [{
        'description': f"Facture {numero} — saisie assistée par OCR, à ventiler",
        'quantite': '1', 'cout_unitaire': str(to_millime(total_ht)), 'taux_tva': str(taux),
    }]
    if timbre > 0:
        # Le modèle de facture d'achat n'a pas de champ « timbre » : sur sa
        # propre ligne à 0 %, le total reconstitué colle au document.
        lignes.append({
            'description': 'Droit de timbre', 'quantite': '1',
            'cout_unitaire': str(to_millime(timbre)), 'taux_tva': '0',
        })

    summary = (
        f"Enregistrer la facture d'achat {numero} de {supplier.name}, "
        f"datée du {when.strftime('%d/%m/%Y')} :\n"
        f"  HT {format_tnd(total_ht)} + TVA {format_tnd(tva)}"
        + (f" + timbre {format_tnd(timbre)}" if timbre > 0 else '')
        + f" = {format_tnd(total_ttc or (total_ht + tva + timbre))}\n"
        f"Lecture par {'OCR' if methode == 'ocr' else 'texte du PDF'} : "
        "vérifie les montants sur le document avant de confirmer."
    )
    if duplicata:
        summary += (f"\n⚠️ Une facture {numero} de ce fournisseur existe déjà "
                    f"(du {duplicata.invoice_date.strftime('%d/%m/%Y')}) — "
                    "confirmer créerait un doublon.")

    return {
        'summary': summary,
        'payload': {
            'supplier_id': supplier.id, 'supplier_name': supplier.name,
            'invoice_number': numero[:100],
            'invoice_date': when.isoformat(),
            'lignes': lignes,
            'document': document or '',
            'nom_document': nom_document[:255],
            'methode': methode,
            'doublon_signale': bool(duplicata),
        },
    }


def _facture_achat_existante(company, supplier, numero):
    """Même numéro chez le même fournisseur : le doublon classique du scan.

    On ne bloque pas — un fournisseur peut recycler ses numéros d'une année sur
    l'autre — mais on le dit dans le récapitulatif, avant la confirmation.
    """
    from apps.purchasing.models import PurchaseInvoice

    return PurchaseInvoice.objects.filter(
        company_id=company.id, supplier_id=supplier.id, invoice_number__iexact=numero,
    ).first()


def execute_facture_achat(company, user, payload):
    from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem

    # Le payload d'une action en attente est stocké en JSON : la date y est
    # une chaîne ISO. La repasser telle quelle à create() laisse une chaîne
    # dans l'instance en mémoire — Django ne convertit qu'à l'écriture — et la
    # comptabilisation déclenchée par la première ligne échoue alors sur
    # ``date.year``. L'échec était avalé par le signal : la facture d'achat
    # existait, son écriture comptable jamais.
    invoice = PurchaseInvoice.objects.create(
        company=company,
        supplier_id=payload['supplier_id'],
        invoice_number=payload['invoice_number'],
        invoice_date=date_cls.fromisoformat(payload['invoice_date']),
        notes=(f"Saisie assistée depuis « {payload['nom_document']} » "
               f"({payload['methode']}), à relire."),
        created_by=user,
    )
    if payload.get('document'):
        # Le justificatif a été rangé au moment de la proposition ; on ne fait
        # que le rattacher. C'est la pièce que réclame le contrôle fiscal.
        invoice.attachment.name = payload['document']
        invoice.save(update_fields=['attachment'])

    for ligne in payload['lignes']:
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=invoice,
            description=ligne['description'],
            quantity=Decimal(ligne['quantite']),
            unit_cost=Decimal(ligne['cout_unitaire']),
            tax_rate=Decimal(ligne['taux_tva']),
        )
    invoice.refresh_from_db()
    return {
        'message': (f"Facture d'achat {invoice.invoice_number} de "
                    f"{payload['supplier_name']} enregistrée "
                    f"({format_tnd(invoice.total_amount)})."),
        'objet_id': invoice.id,
        'ou_trouver': 'Achats → Factures fournisseurs',
    }


# --------------------------------------------------------------------------- #
# Registre
# --------------------------------------------------------------------------- #
@dataclass
class ActionTool:
    """Un outil d'écriture. ``preview`` prépare, ``execute`` applique."""

    name: str
    description: str
    parameters: dict
    preview: Callable
    execute: Callable
    modules: set = field(default_factory=set)   # permissions par section
    features: set = field(default_factory=set)  # fonctionnalités souscrites
    # Faux pour les actions que le SERVEUR propose sans passer par la
    # conversation — la saisie OCR part d'un fichier, que le modèle ne peut ni
    # produire ni décrire. Elles ne sont pas exposées au modèle, mais suivent
    # exactement le même chemin de confirmation, d'audit et de contrôle des
    # droits que les autres.
    llm_callable: bool = True

    def schema(self):
        return {
            'type': 'function',
            'function': {
                'name': self.name,
                'description': self.description,
                'parameters': self.parameters,
            },
        }


_STR = {'type': 'string'}
_NUM = {'type': 'number'}

ACTIONS = [
    ActionTool(
        name='creer_devis',
        description=(
            "Prépare un devis EN BROUILLON pour un client, à partir de lignes "
            "(description, quantité, prix unitaire HT). Le devis n'est ni numéroté "
            "définitivement ni envoyé : l'utilisateur devra le confirmer puis le relire. "
            "Utilise cet outil quand on te demande de créer, préparer ou établir un devis."
        ),
        parameters={
            'type': 'object',
            'properties': {
                'client': dict(_STR, description="Nom du client"),
                'lignes': {
                    'type': 'array',
                    'description': "Lignes du devis",
                    'items': {
                        'type': 'object',
                        'properties': {
                            'description': dict(_STR, description="Désignation de la prestation"),
                            'quantite': dict(_NUM, description="Quantité"),
                            'prix_unitaire': dict(_NUM, description="Prix unitaire HT en dinars"),
                        },
                        'required': ['description', 'prix_unitaire'],
                    },
                },
                'validite_jours': dict(_NUM, description="Durée de validité en jours (défaut 30)"),
            },
            'required': ['client', 'lignes'],
        },
        preview=preview_devis,
        execute=execute_devis,
        modules={'billing'},
    ),
    ActionTool(
        name='planifier_passage',
        description=(
            "Planifie UN SEUL passage d'un agent chez un client, à une date et une heure. "
            "Le passage est créé au statut « planifié » — le pointage reste à faire sur place. "
            "Utilise cet outil pour une intervention isolée. Si la demande porte sur plusieurs "
            "sites ou sur une tournée, utilise « planifier_tournee » à la place."
        ),
        parameters={
            'type': 'object',
            'properties': {
                'agent': dict(_STR, description="Nom de l'agent"),
                'client': dict(_STR, description="Nom du client"),
                'date': dict(_STR, description="Date au format AAAA-MM-JJ"),
                'heure': dict(_STR, description="Heure d'arrivée au format HH:MM (défaut 08:00)"),
                'duree_minutes': dict(_NUM, description="Durée prévue en minutes"),
            },
            'required': ['agent', 'client', 'date'],
        },
        preview=preview_passage,
        execute=execute_passage,
        modules={'planning', 'passages'},
    ),
    ActionTool(
        name='planifier_tournee',
        description=(
            "Planifie une TOURNÉE : un passage sur CHAQUE site d'un même client, espacés d'un "
            "intervalle régulier. S'il y a plus de sites que la journée n'en peut tenir, l'outil "
            "étale AUTOMATIQUEMENT la tournée sur les jours suivants — ne découpe jamais la "
            "demande toi-même, appelle l'outil une seule fois avec tous les sites. "
            "Utilise-le dès que la demande porte sur PLUSIEURS sites, sur « tous les sites » "
            "d'un client, ou sur une tournée."
        ),
        parameters={
            'type': 'object',
            'properties': {
                'agent': dict(_STR, description="Nom de l'agent ou de l'équipe"),
                'client': dict(_STR, description="Nom du client dont on visite les sites"),
                'date': dict(_STR, description="Date au format AAAA-MM-JJ"),
                'heure_debut': dict(_STR, description="Heure du premier passage, format HH:MM (défaut 08:00)"),
                'minutes_entre_passages': dict(_NUM, description="Écart entre deux départs en minutes (défaut 60)"),
                'duree_minutes': dict(_NUM, description="Durée prévue de chaque passage en minutes"),
            },
            'required': ['agent', 'client', 'date'],
        },
        preview=preview_tournee,
        execute=execute_tournee,
        modules={'planning', 'passages'},
    ),
    ActionTool(
        name='creer_tache_projet',
        description=(
            "Ajoute une tâche à un projet existant, avec échéance et responsable optionnels. "
            "Utilise cet outil quand on te demande de noter, ajouter ou créer une tâche."
        ),
        parameters={
            'type': 'object',
            'properties': {
                'projet': dict(_STR, description="Nom ou code du projet"),
                'intitule': dict(_STR, description="Intitulé de la tâche"),
                'echeance': dict(_STR, description="Échéance au format AAAA-MM-JJ"),
                'assigne_a': dict(_STR, description="Nom du responsable"),
            },
            'required': ['projet', 'intitule'],
        },
        preview=preview_tache,
        execute=execute_tache,
        modules={'projects'},
        features={'projects.tasks'},
    ),
    ActionTool(
        name='saisir_temps',
        description=(
            "Enregistre du temps passé sur un projet, au nom de l'utilisateur connecté. "
            "Utilise cet outil quand on te dit avoir passé un certain temps sur un chantier."
        ),
        parameters={
            'type': 'object',
            'properties': {
                'projet': dict(_STR, description="Nom ou code du projet"),
                'minutes': dict(_NUM, description="Durée en minutes"),
                'date': dict(_STR, description="Date au format AAAA-MM-JJ (défaut aujourd'hui)"),
                'note': dict(_STR, description="Précision sur le travail effectué"),
            },
            'required': ['projet', 'minutes'],
        },
        preview=preview_temps,
        execute=execute_temps,
        modules={'projects'},
        features={'projects.time'},
    ),
    ActionTool(
        name='relancer_client',
        description=(
            "Prépare un email de relance pour un client qui a des factures impayées. "
            "Le texte complet est rédigé par le serveur et montré à l'utilisateur : "
            "RIEN n'est envoyé tant qu'il n'a pas confirmé. "
            "Utilise cet outil quand on te demande de relancer un client, de lui "
            "réclamer un règlement ou de préparer un email de recouvrement."
        ),
        parameters={
            'type': 'object',
            'properties': {
                'nom_client': dict(_STR, description="Nom du client à relancer"),
            },
            'required': ['nom_client'],
        },
        preview=preview_relance,
        execute=execute_relance,
        modules={'billing'},
        # Adossé à l'abonnement « relances d'impayés » : une société qui paie la
        # relance automatique peut aussi en déclencher une à la demande.
        features={'billing.reminders'},
    ),
    ActionTool(
        name='saisir_facture_achat',
        description=(
            "Enregistre une facture fournisseur à partir d'un document scanné ou photographié. "
            "Proposée par le serveur après lecture du document, jamais par la conversation."
        ),
        # Le document ne peut pas transiter par le modèle : les paramètres sont
        # construits par la vue OCR, pas par un appel d'outil.
        parameters={'type': 'object', 'properties': {}, 'required': []},
        preview=preview_facture_achat,
        execute=execute_facture_achat,
        modules={'purchasing'},
        features={'crm.ocr'},
        llm_callable=False,
    ),
]

ACTIONS_BY_NAME = {a.name: a for a in ACTIONS}


def confirm_action(pending, user):
    """Exécute une action confirmée. Retourne le résultat de l'outil.

    Tous les contrôles sont refaits ici, et pas seulement à la proposition :
    entre les deux, l'abonnement a pu être résilié, les permissions révoquées,
    ou la proposition périmée. Confirmer ne doit jamais valoir laissez-passer.
    """
    from django.db import transaction

    from apps.users.modules import get_user_modules

    if pending.user_id != user.id:
        raise ActionRefused("Seule la personne qui a demandé cette action peut la confirmer.")
    if pending.status != 'pending':
        raise ActionRefused(f"Action déjà traitée ({pending.get_status_display().lower()}).")
    if pending.is_expired:
        pending.status = 'expired'
        pending.resolved_at = now()
        pending.save(update_fields=['status', 'resolved_at', 'updated_at'])
        raise ActionRefused("Cette proposition a expiré. Redemande-la à l'assistant.")

    allowed = actions_for(pending.company_id, get_user_modules(user, pending.company_id))
    action = next((a for a in allowed if a.name == pending.tool), None)
    if action is None:
        raise ActionRefused("Cette action n'est plus disponible pour votre compte.")

    try:
        with transaction.atomic():
            result = action.execute(pending.company, user, pending.payload)
            pending.status = 'confirmed'
            pending.result = result
            pending.resolved_at = now()
            pending.save(update_fields=['status', 'result', 'resolved_at', 'updated_at'])
    except Exception as exc:
        # L'échec est tracé sur la proposition : l'utilisateur a cliqué, il a
        # droit à autre chose qu'un message générique disparu au rechargement.
        pending.status = 'failed'
        pending.error = str(exc)[:255]
        pending.resolved_at = now()
        pending.save(update_fields=['status', 'error', 'resolved_at', 'updated_at'])
        raise
    return result


def cancel_action(pending, user):
    """Abandonne une proposition."""
    if pending.user_id != user.id:
        raise ActionRefused("Seule la personne qui a demandé cette action peut l'annuler.")
    if pending.status != 'pending':
        raise ActionRefused("Action déjà traitée.")
    pending.status = 'cancelled'
    pending.resolved_at = now()
    pending.save(update_fields=['status', 'resolved_at', 'updated_at'])
    return pending


def actions_for(company_id, allowed_modules):
    """Outils d'écriture réellement disponibles ici et maintenant.

    Trois filtres se cumulent, et un outil qui en rate un n'est même pas décrit
    au modèle — il ne peut donc pas l'appeler :

    * la société a souscrit ``ai.actions`` ;
    * elle a souscrit la fonctionnalité que l'outil alimente ;
    * l'utilisateur a la permission de section correspondante.
    """
    from apps.companies.features import company_has_feature

    if not company_has_feature(company_id, 'ai.actions'):
        return []

    available = []
    for action in ACTIONS:
        if allowed_modules is not None and action.modules and not (action.modules & allowed_modules):
            continue
        if any(not company_has_feature(company_id, key) for key in action.features):
            continue
        available.append(action)
    return available
