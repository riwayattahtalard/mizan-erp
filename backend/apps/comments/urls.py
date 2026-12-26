from django.urls import path

from apps.comments.views import CommentViewSet

# Une route paramétrée par la fiche visée plutôt qu'un routeur par type d'objet :
# le contrôle d'accès reste écrit à un seul endroit.
liste = CommentViewSet.as_view({'get': 'list', 'post': 'create'})
detail = CommentViewSet.as_view({'patch': 'partial_update', 'delete': 'destroy'})
mentionnables = CommentViewSet.as_view({'get': 'mentionable'})

urlpatterns = [
    path('<str:target_key>/<int:object_id>/', liste, name='comment-list'),
    path('<str:target_key>/<int:object_id>/mentionable/', mentionnables,
         name='comment-mentionable'),
    path('<str:target_key>/<int:object_id>/<int:pk>/', detail, name='comment-detail'),
]
