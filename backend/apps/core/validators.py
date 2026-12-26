# backend/apps/core/validators.py
from django.core.exceptions import ValidationError
import re


def validate_tunisian_phone(value):
    """Validate Tunisian phone numbers"""
    if not value:
        return
    
    # Remove spaces and special characters
    cleaned = re.sub(r'[^\d+]', '', value)
    
    # Tunisian phone patterns
    patterns = [
        r'^\+216\d{8}$',  # +216 followed by 8 digits
        r'^216\d{8}$',    # 216 followed by 8 digits
        r'^\d{8}$',       # 8 digits (local format)
    ]
    
    if not any(re.match(pattern, cleaned) for pattern in patterns):
        raise ValidationError(
            'Invalid Tunisian phone number. Expected formats: +216XXXXXXXX, 216XXXXXXXX, or XXXXXXXX'
        )


def validate_fiscal_identifier(value):
    """Validate Tunisian fiscal identifier"""
    if not value:
        return
    
    # Should be 6 digits
    if not re.match(r'^\d{6}$', value):
        raise ValidationError('Fiscal identifier must be exactly 6 digits')


def validate_vat_number(value):
    """Validate Tunisian VAT number"""
    if not value:
        return
    
    # Format: 6 digits + 3 letters + 3 digits (e.g., 123456ABC123)
    if not re.match(r'^\d{6}[A-Z]{3}\d{3}$', value.upper()):
        raise ValidationError('Invalid VAT number format. Expected: 6 digits + 3 letters + 3 digits')


def validate_company_registration(value):
    """Validate company registration number"""
    if not value:
        return
    
    # Basic validation - can be customized based on Tunisian requirements
    if len(value) < 5 or len(value) > 20:
        raise ValidationError('Registration number must be between 5 and 20 characters')


class BoundsValidationMixin:
    """Contrôles de bornes communs pour les serializers DRF.

    ``non_negative_fields`` : champs numériques qui ne peuvent pas être négatifs.
    ``date_ranges`` : couples (début, fin) où la fin ne peut précéder le début.
    """

    non_negative_fields = ()
    date_ranges = ()

    def validate(self, attrs):
        from rest_framework import serializers

        attrs = super().validate(attrs)
        valeur = lambda f: attrs.get(f, getattr(self.instance, f, None))
        errors = {}
        for field in self.non_negative_fields:
            v = attrs.get(field)
            if v is not None and v < 0:
                errors[field] = "Cette valeur ne peut pas être négative."
        for debut, fin in self.date_ranges:
            d, f = valeur(debut), valeur(fin)
            if d and f and f < d:
                errors[fin] = "La date de fin ne peut pas précéder la date de début."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
