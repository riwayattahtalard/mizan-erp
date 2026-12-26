"""Fiches de site ouvertes aux champs propres à la société.

C'est le point d'extension le plus sollicité en verticalisation : un syndic y
met le numéro de lot, un exploitant agricole la parcelle, une clinique le
service.
"""
from apps.customfields import registry

registry.register(
    key='sites.site', label='Site du client',
    model_label='sites.Site', module='sites')
