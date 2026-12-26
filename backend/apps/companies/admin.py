# backend/apps/companies/admin.py
from django import forms
from django.contrib import admin
from django.utils.html import format_html
from .entitlements import CLIENT_APPS, normalize_apps
from .features import FEATURES, PLAN_LABELS, get_company_features, normalize_overrides
from .models import Company, CompanyInvitation, CompanySubscription


class CompanyAdminForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = '__all__'

    def clean_feature_overrides(self):
        """Refuse une clé inconnue : elle ouvrirait ou fermerait un produit facturé."""
        try:
            return normalize_overrides(self.cleaned_data.get('feature_overrides'))
        except ValueError as exc:
            raise forms.ValidationError(str(exc))

    def clean_enabled_apps(self):
        """Refuse une clé d'app inconnue : une faute de frappe couperait l'accès."""
        value = self.cleaned_data.get('enabled_apps')
        if value in (None, '', []):
            return None if value != [] else []
        if not isinstance(value, list):
            raise forms.ValidationError("Attendu : une liste JSON, par exemple [\"web\", \"agent\"].")
        try:
            return normalize_apps(value)
        except ValueError as exc:
            raise forms.ValidationError(str(exc))


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    form = CompanyAdminForm
    list_display = ['name', 'legal_name', 'plan', 'is_active', 'is_verified', 'created_at']
    list_filter = ['plan', 'is_active', 'is_verified', 'created_at']
    search_fields = ['name', 'legal_name', 'email', 'registration_number']
    readonly_fields = ['created_at', 'updated_at', 'active_features']

    @admin.display(description="Fonctionnalités actives")
    def active_features(self, obj):
        """Ce à quoi la société a réellement droit, plan et dérogations résolus.

        Évite d'avoir à recomposer mentalement « plan + JSON » pour répondre à
        un client qui demande pourquoi un bouton n'apparaît pas.
        """
        if not obj.pk:
            return "—"
        active = get_company_features(obj.pk)
        overrides = obj.feature_overrides or {}
        lines = []
        for key, feature in sorted(FEATURES.items()):
            if key in active:
                mark = "★" if key in overrides else "✓"
            elif key in overrides:
                mark = "✕"  # coupée explicitement
            else:
                continue
            lines.append(f"{mark} {key} — {feature.label}")
        legend = "✓ incluse au plan · ★ ajoutée à la carte · ✕ coupée"
        return format_html("<p style='color:#666'>{}</p><pre style='margin:0'>{}</pre>",
                           legend, "\n".join(lines))


    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'legal_name', 'description', 'logo')
        }),
        ('Registration', {
            'fields': ('registration_number', 'tax_id')
        }),
        ('Address', {
            'fields': ('street', 'street2', 'city', 'zip_code', 'state', 'country')
        }),
        ('Contact Information', {
            'fields': ('phone', 'mobile', 'email', 'website')
        }),
        ('Business Settings', {
            'fields': ('default_currency', 'fiscal_year_start', 'business_sector')
        }),
        ('Profil fiscal', {
            'fields': ('taxpayer_type', 'is_vat_registered', 'has_employees'),
            'description': "Pilote le calendrier des échéances légales du tableau de bord.",
        }),
        ('Abonnement', {
            'fields': ('plan', 'plan_expires_at', 'enabled_apps'),
            'description': (
                "Applications souscrites : liste JSON parmi "
                f"{', '.join(sorted(CLIENT_APPS))} — vide (null) = toutes."
            ),
        }),
        ('Fonctionnalités à la carte', {
            'fields': ('feature_overrides', 'active_features'),
            'description': (
                "Déroge à la grille du plan, sans changer de plan. Exemples :<br>"
                "<code>{\"billing.esign\": true}</code> — option vendue à part<br>"
                "<code>{\"ai.actions\": {\"enabled\": true, \"until\": \"2026-12-31\"}}</code>"
                " — avant-première ou promo à échéance<br>"
                "<code>{\"stock.core\": false}</code> — fonction coupée malgré le plan"
            ),
        }),
        ('Status', {
            'fields': ('is_active', 'is_verified', 'verified_at')
        }),
        ('Metadata', {
            'fields': ('created_by', 'created_at', 'updated_at')
        }),
    )


@admin.register(CompanyInvitation)
class CompanyInvitationAdmin(admin.ModelAdmin):
    list_display = ['email', 'company_name', 'status', 'invited_by', 'created_at']
    list_filter = ['status', 'created_at']
    search_fields = ['email', 'company_name']
    readonly_fields = ['token', 'created_at', 'accepted_at']


@admin.register(CompanySubscription)
class CompanySubscriptionAdmin(admin.ModelAdmin):
    list_display = ['company', 'plan', 'status', 'current_period_end', 'monthly_price']
    list_filter = ['plan', 'status']
    search_fields = ['company__name']
    readonly_fields = ['created_at', 'updated_at']