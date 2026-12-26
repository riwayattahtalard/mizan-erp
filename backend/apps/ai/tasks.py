# backend/apps/ai/tasks.py
from celery import shared_task


@shared_task
def generate_daily_briefings():
    """Briefing du matin de chaque société, préparé avant l'arrivée au bureau.

    Programmé tôt (voir ``CELERY_BEAT_SCHEDULE``) pour que le tableau de bord
    l'affiche instantanément : un modèle auto-hébergé met plusieurs secondes par
    société, ce n'est pas un temps qu'on fait attendre à un utilisateur.
    """
    from apps.ai.briefing import generate_all

    return generate_all()
