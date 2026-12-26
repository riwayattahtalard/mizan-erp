from rest_framework import serializers
from .models import Contact, ContactCategory, ContactTag, ContactAddress, Convention
from apps.core.models import Document
from apps.fiscal.serializers import FiscalDataSerializer
from apps.customfields.serializers import CustomDataSerializerMixin


class ContactCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactCategory
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class ContactTagSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactTag
        fields = '__all__'
        read_only_fields = ['company', 'created_at', 'updated_at']


class ConventionSerializer(serializers.ModelSerializer):
    article_name = serializers.SerializerMethodField()
    monthly_values = serializers.SerializerMethodField()
    
    class Meta:
        model = Convention
        fields = [
            'id', 'date_convention', 'date_start', 'date_end', 'article',
            'article_name', 'january', 'february', 'march', 'april', 'may',
            'june', 'july', 'august', 'september', 'october', 'november',
            'december', 'monthly_values', 'created_at', 'updated_at'
        ]
        read_only_fields = ['contact', 'company', 'created_at', 'updated_at', 'article_name', 'monthly_values']
    
    def get_article_name(self, obj):
        return obj.article.name if obj.article else None
    
    def get_monthly_values(self, obj):
        return obj.get_monthly_values()


class ContactAddressSerializer(serializers.ModelSerializer):
    country_name = serializers.SerializerMethodField()
    formatted_address = serializers.SerializerMethodField()
    
    class Meta:
        model = ContactAddress
        fields = [
            'id', 'address_type', 'name', 'street', 'street2', 'city',
            'zip_code', 'state', 'country', 'country_name', 'is_primary',
            'is_active', 'formatted_address'
        ]
        read_only_fields = ['formatted_address', 'country_name']
    
    def get_country_name(self, obj):
        return obj.country.name if obj.country else None
    
    def get_formatted_address(self, obj):
        return obj.get_formatted_address()


class ContactSerializer(CustomDataSerializerMixin, serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()
    full_address = serializers.SerializerMethodField()
    country_name = serializers.SerializerMethodField()
    category_name = serializers.SerializerMethodField()
    assigned_user_name = serializers.SerializerMethodField()
    tags_display = serializers.SerializerMethodField()
    fiscal_data = FiscalDataSerializer(read_only=True)
    addresses = ContactAddressSerializer(many=True, read_only=True)
    conventions = ConventionSerializer(many=True, read_only=True)
    sites_count = serializers.SerializerMethodField()
    contracts_count = serializers.SerializerMethodField()
    company = serializers.SerializerMethodField()  # Map linked_company to company for frontend
    
    class Meta:
        model = Contact
        fields = [
            'custom_data',
            'id', 'name', 'company_name', 'display_name', 'is_company', 'active',
            'client_type', 'contact_person_name', 'contact_person_title', 'contact_person_email',
            'contact_person_phone', 'street', 'street2', 'city', 'zip_code',
            'state', 'country', 'country_name', 'phone', 'mobile', 'fax',
            'email', 'website', 'linkedin_url', 'facebook_url', 'twitter_handle',
            'cin_number', 'cin_issue_date', 'cin_document',
            'is_customer', 'is_supplier', 'is_partner', 'category', 'category_name',
            'tags', 'tags_display', 'customer_code', 'supplier_code', 'credit_limit',
            'payment_terms', 'parent', 'commercial_partner', 'assigned_user',
            'assigned_user_name', 'sales_team', 'industry', 'employee_count', 'annual_revenue',
            'language', 'preferred_contact_method', 'status', 'first_contact_date',
            'last_contact_date', 'next_action_date', 'notes', 'internal_notes',
            'full_address', 'fiscal_data', 'addresses', 'conventions', 'company', 'sites_count',
            'contracts_count', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'created_by', 'created_at', 'updated_at', 'display_name',
            'full_address', 'country_name', 'category_name', 'assigned_user_name',
            'tags_display', 'sites_count', 'contracts_count'
        ]
    
    def get_display_name(self, obj):
        return obj.get_display_name()
    
    def get_full_address(self, obj):
        return obj.get_primary_address()
    
    def get_country_name(self, obj):
        return obj.country.name if obj.country else None
    
    def get_category_name(self, obj):
        return obj.category.name if obj.category else None
    
    def get_assigned_user_name(self, obj):
        return obj.assigned_user.get_full_name() if obj.assigned_user else None
    
    def get_tags_display(self, obj):
        return [tag.name for tag in obj.tags.all()]
    
    def get_sites_count(self, obj):
        return obj.sites.filter(status='active').count()
    
    def get_contracts_count(self, obj):
        return obj.contracts.count()
    
    def get_company(self, obj):
        """Return linked_company ID if exists, for frontend compatibility"""
        return obj.linked_company.id if obj.linked_company else None

    def validate_email(self, value):
        """Reject an email already used by another contact of the same company.

        The DB enforces a per-company uniqueness constraint (unique_email_per_company).
        We check it here so the user gets a clear message instead of a 500 IntegrityError.
        """
        email = (value or '').strip()
        if not email:
            return value

        request = self.context.get('request')
        if request is None:
            return value

        from apps.core.tenant import get_request_company_id
        company_id = get_request_company_id(request, raise_exception=False)
        if not company_id:
            return value

        qs = Contact.objects.filter(company_id=company_id, email__iexact=email)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                f"Un contact avec l'adresse email « {email} » existe déjà pour cette société."
            )
        return value
    
    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Valider le matricule AVANT de créer le contact : FiscalData.save()
        # concatène les parties dans des colonnes de 50 caractères.
        fd = self.initial_data.get('fiscal_data')
        if isinstance(fd, dict):
            parts = ['unique_identifier', 'control_key', 'tva_code',
                     'category_code', 'establishment_number']
            if sum(len(str(fd.get(p) or '').strip()) for p in parts) > 50:
                raise serializers.ValidationError(
                    {'fiscal_data': "Matricule fiscal invalide (trop long)."})
        return attrs

    def _save_fiscal(self, contact):
        """Upsert the contact's fiscal data (matricule) from the write payload."""
        fd = self.initial_data.get('fiscal_data')
        if not isinstance(fd, dict):
            return
        from apps.fiscal.models import FiscalData
        matricule = str(fd.get('unique_identifier') or '').strip()
        if not matricule:
            # No matricule -> remove any existing fiscal record.
            FiscalData.objects.filter(contact=contact).delete()
            return
        defaults = dict(
            company=contact.company,
            unique_identifier=matricule[:20],
            control_key=str(fd.get('control_key') or '').strip().upper()[:20],
            tva_code=str(fd.get('tva_code') or '').strip().upper()[:20],
            category_code=str(fd.get('category_code') or '').strip().upper()[:20],
            establishment_number=str(fd.get('establishment_number') or '').strip()[:10],
            commerce_register=str(fd.get('commerce_register') or '').strip()[:50],
        )
        # FiscalData.save() recomputes fiscal_registration / vat_number.
        FiscalData.objects.update_or_create(contact=contact, defaults=defaults)

    def update(self, instance, validated_data):
        """Handle company field mapping to linked_company"""
        company_id = validated_data.pop('company', None)
        tags_data = validated_data.pop('tags', None)

        # Handle linked_company assignment
        if company_id is not None:
            if company_id:
                from apps.companies.models import Company
                try:
                    linked_company = Company.objects.get(id=company_id)
                    instance.linked_company = linked_company
                except Company.DoesNotExist:
                    instance.linked_company = None
            else:
                instance.linked_company = None

        # Update other fields (excluding many-to-many)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.save()

        # Handle many-to-many fields
        if tags_data is not None:
            instance.tags.set(tags_data)

        self._save_fiscal(instance)
        return instance

    def create(self, validated_data):
        """Handle company field mapping to linked_company"""
        company_id = validated_data.pop('company', None)
        tags_data = validated_data.pop('tags', None)

        # Create the contact first
        contact = Contact.objects.create(**validated_data)

        # Handle linked_company assignment
        if company_id:
            from apps.companies.models import Company
            try:
                linked_company = Company.objects.get(id=company_id)
                contact.linked_company = linked_company
                contact.save()
            except Company.DoesNotExist:
                pass

        # Handle many-to-many fields
        if tags_data is not None:
            contact.tags.set(tags_data)

        self._save_fiscal(contact)
        return contact


class ContactDocumentSerializer(serializers.ModelSerializer):
    """
    Documents d'un contact, stockés dans ``core.Document``.

    Les quatre modèles de documents ont fusionné, mais l'API garde exactement
    les mêmes noms de champs — ``contact``, ``name``, ``expires_at`` — pour ne
    pas casser l'interface : une refonte du stockage n'a pas à se voir depuis
    l'écran qui l'utilise.
    """

    name = serializers.CharField(source='title')
    expires_at = serializers.DateField(source='expiry_date', required=False, allow_null=True)
    contact = serializers.IntegerField(source='object_id', read_only=True)

    uploaded_by_name = serializers.SerializerMethodField()
    file_extension = serializers.SerializerMethodField()
    is_image = serializers.SerializerMethodField()
    is_pdf = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            'id', 'contact', 'name', 'description', 'document_type', 'file', 'file_size',
            'file_extension', 'is_image', 'is_pdf', 'expires_at', 'is_confidential',
            'uploaded_by', 'uploaded_by_name', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'contact', 'company', 'uploaded_by', 'file_size', 'uploaded_by_name',
            'file_extension', 'is_image', 'is_pdf', 'created_at', 'updated_at',
        ]

    def get_uploaded_by_name(self, obj):
        return obj.uploaded_by.get_full_name() if obj.uploaded_by else None

    def get_file_extension(self, obj):
        import os
        return os.path.splitext(obj.file.name)[1].lower() if obj.file else ''

    def get_is_image(self, obj):
        return self.get_file_extension(obj) in (
            '.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp')

    def get_is_pdf(self, obj):
        return self.get_file_extension(obj) == '.pdf'
