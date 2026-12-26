"""Tâches planifiées du moteur d'automatisation."""
import logging

from celery import shared_task

from apps.automations import engine

logger = logging.getLogger(__name__)


@shared_task
def run_date_automations():
    """Déclenche les règles basées sur une date.

    Les autres déclencheurs partent d'une sauvegarde ; celui-ci n'a aucun
    événement à écouter — une échéance qui arrive ne provoque aucune écriture.
    C'est aussi le seul dont la panne est silencieuse : rien ne casse, les
    rappels cessent simplement d'arriver.

    Planifiée tôt, mais après le briefing IA : les alertes du jour doivent être
    en place quand le dirigeant ouvre son tableau de bord.
    """
    joues = engine.executer_regles_de_date()
    logger.info("Automatisations de date : %s déclenchement(s).", joues)
    return joues
