# backend/apps/ai/providers.py
"""Accès au modèle de langage, via une API compatible OpenAI.

Ollama, vLLM, llama.cpp et LM Studio exposent tous ``/v1/chat/completions`` au
même format. En parlant ce dialecte, le choix du moteur devient une variable
d'environnement (``AI_BASE_URL``) plutôt qu'une réécriture : on démarre en
auto-hébergé sur une machine à nous, et rien n'empêche d'en changer plus tard.

Configuration (voir ``config/settings/base.py``) :

    AI_ENABLED   activation de l'assistant (désactivé par défaut)
    AI_BASE_URL  racine de l'API, ex. http://192.168.1.20:11434/v1
    AI_MODEL     nom du modèle servi, ex. qwen3:14b
    AI_API_KEY   optionnel — inutile pour Ollama, requis par certains serveurs
    AI_TIMEOUT   secondes ; un modèle local qui charge ses poids est lent au
                 premier appel

Aucune donnée ne sort de l'infrastructure tant que ``AI_BASE_URL`` pointe sur
une machine à soi : c'est l'argument produit (« vos données ne quittent jamais
la Tunisie »), et il n'est vrai que si cette URL reste interne.
"""
import json
import logging
import re

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

# Les modèles « raisonneurs » (Qwen3, DeepSeek-R1…) émettent leur réflexion dans
# un champ `reasoning` séparé, que l'on ignore. Mais selon le moteur et les
# options, elle finit parfois dans le contenu lui-même, entre balises. On la
# retire : l'utilisateur veut une réponse, pas le monologue du modèle.
_THINK_BLOCK = re.compile(r'<(think|thinking|reasoning)>.*?</\1>', re.DOTALL | re.IGNORECASE)
# Bloc de réflexion jamais refermé (réponse tronquée par la limite de tokens).
_THINK_OPEN = re.compile(r'<(think|thinking|reasoning)>.*$', re.DOTALL | re.IGNORECASE)


def strip_reasoning(text):
    """Retire les blocs de réflexion d'une réponse."""
    if not text:
        return ''
    cleaned = _THINK_BLOCK.sub('', text)
    cleaned = _THINK_OPEN.sub('', cleaned)
    return cleaned.strip()


class AIUnavailable(Exception):
    """Le moteur d'inférence est injoignable ou mal configuré."""


class ChatProvider:
    """Client minimal pour une API de chat compatible OpenAI, avec outils."""

    def __init__(self, base_url=None, model=None, api_key=None, timeout=None):
        self.base_url = (base_url or getattr(settings, 'AI_BASE_URL', '')).rstrip('/')
        self.model = model or getattr(settings, 'AI_MODEL', '')
        self.api_key = api_key or getattr(settings, 'AI_API_KEY', '')
        self.timeout = timeout or getattr(settings, 'AI_TIMEOUT', 120)

    @property
    def configured(self):
        return bool(self.base_url and self.model)

    def chat(self, messages, tools=None, temperature=0.1, model=None):
        """Un aller-retour avec le modèle. Retourne le message de l'assistant.

        ``temperature`` est volontairement basse : on veut un assistant qui
        choisit le bon outil et rapporte des chiffres, pas qui improvise.

        ``model`` permet de viser un autre modèle que celui par défaut, sur le
        même moteur — c'est ce qui rend possible le routage rapide/précis.
        """
        if not self.configured:
            raise AIUnavailable(
                "Assistant non configuré : renseignez AI_BASE_URL et AI_MODEL."
            )

        payload = {
            'model': model or self.model,
            'messages': messages,
            'temperature': temperature,
            'stream': False,
        }
        if tools:
            payload['tools'] = tools

        headers = {'Content-Type': 'application/json'}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'

        try:
            response = requests.post(
                f'{self.base_url}/chat/completions',
                json=payload, headers=headers, timeout=self.timeout,
            )
        except requests.Timeout as exc:
            # Distinct d'une panne : le moteur répond, mais trop lentement. La
            # cause la plus fréquente est un modèle qu'Ollama doit recharger en
            # mémoire — typiquement quand deux modèles se disputent une VRAM
            # trop petite pour les héberger ensemble.
            logger.warning(
                "Moteur IA trop lent (%s, modèle %s, limite %s s)",
                self.base_url, payload['model'], self.timeout,
            )
            raise AIUnavailable(
                f"L'assistant a mis plus de {self.timeout} s à répondre. "
                "Le modèle est probablement en cours de chargement — réessayez dans un instant."
            ) from exc
        except requests.RequestException as exc:
            logger.warning("Moteur IA injoignable (%s) : %s", self.base_url, exc)
            raise AIUnavailable(
                "Le moteur d'IA ne répond pas. Vérifiez qu'il est démarré et joignable."
            ) from exc

        if response.status_code >= 400:
            logger.warning("Moteur IA en erreur %s : %s", response.status_code, response.text[:500])
            raise AIUnavailable(
                f"Le moteur d'IA a renvoyé une erreur ({response.status_code})."
            )

        try:
            data = response.json()
            message = data['choices'][0]['message']
        except (ValueError, KeyError, IndexError) as exc:
            logger.warning("Réponse IA illisible : %s", response.text[:500])
            raise AIUnavailable("Réponse du moteur d'IA illisible.") from exc

        message['content'] = strip_reasoning(message.get('content'))
        return message


def parse_tool_calls(message):
    """Extrait les appels d'outils d'un message assistant.

    Renvoie une liste de ``(id, nom, arguments)``. Les arguments sont fournis
    par le modèle sous forme de JSON dans une chaîne — un petit modèle produit
    parfois du JSON invalide, auquel cas on retourne un dict vide plutôt que de
    faire échouer tout le tour : l'outil s'exécutera avec ses valeurs par défaut.
    """
    calls = []
    for call in (message.get('tool_calls') or []):
        fn = call.get('function') or {}
        raw = fn.get('arguments')
        if isinstance(raw, dict):
            args = raw
        else:
            try:
                args = json.loads(raw) if raw else {}
            except (ValueError, TypeError):
                logger.info("Arguments d'outil illisibles pour %s : %r", fn.get('name'), raw)
                args = {}
        if not isinstance(args, dict):
            args = {}
        calls.append((call.get('id') or fn.get('name'), fn.get('name'), args))
    return calls
