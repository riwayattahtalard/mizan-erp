"""Articles ouverts aux champs propres à la société."""
from apps.customfields import registry

registry.register(
    key='articles.article', label='Article du catalogue',
    model_label='articles.Article', module='articles')
