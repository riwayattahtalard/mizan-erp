# backend/apps/users/signals.py
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from .models import UserCompanyRole

User = get_user_model()


@receiver(post_save, sender=UserCompanyRole)
def update_user_last_login_company(sender, instance, created, raw=False, **kwargs):
    """Update user's last login company when role is activated"""
    if raw:
        return
        
    if instance.is_active and not instance.user.last_login_company:
        instance.user.last_login_company = instance.company
        instance.user.save()
