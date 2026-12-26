# backend/apps/sites/models.py
from django.db import models
from django.core.exceptions import ValidationError
from django.contrib.postgres.search import SearchVectorField
from django.contrib.postgres.indexes import GinIndex
from apps.core.models import TimeStampedModel
from apps.customfields.mixins import CustomDataModel


class Site(CustomDataModel, TimeStampedModel):
    """Site/Location model with company isolation"""
    
    # Company and Contact Association
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='sites')
    contacts = models.ManyToManyField('contacts.Contact', related_name='sites', blank=True)
    
    # Basic Information
    code = models.CharField(max_length=10, help_text="Unique code within company")
    designation = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    
    # Address Information
    address = models.TextField(blank=True)
    street = models.CharField(max_length=255, blank=True)
    street2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    zip_code = models.CharField(max_length=50, blank=True)
    state = models.CharField(max_length=100, blank=True)
    country = models.ForeignKey('core.Country', on_delete=models.SET_NULL, null=True, blank=True)
    
    # Geographic Information
    latitude = models.DecimalField(max_digits=10, decimal_places=8, null=True, blank=True)
    longitude = models.DecimalField(max_digits=11, decimal_places=8, null=True, blank=True)
    # Provenance/précision des coordonnées : 'gps' (relevé terrain au pointage,
    # précis) > 'manual' (saisi) > 'region' (géocodage approximatif ville/zone).
    # Le GPS ne doit jamais être écrasé par un géocodage région.
    GEO_SOURCES = [
        ('', 'Aucune'),
        ('gps', 'GPS terrain (précis)'),
        ('manual', 'Saisie manuelle'),
        ('region', 'Géocodage région (approx.)'),
    ]
    geo_source = models.CharField(max_length=10, choices=GEO_SOURCES, blank=True, default='')
    geo_updated_at = models.DateTimeField(null=True, blank=True)
    
    # Contact Information
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    contact_person = models.CharField(max_length=255, blank=True)
    
    # Site Type and Category
    SITE_TYPES = [
        ('office', 'Office'),
        ('warehouse', 'Warehouse'),
        ('shop', 'Shop'),
        ('factory', 'Factory'),
        ('branch', 'Branch'),
        ('atm', 'ATM'),
        ('kiosk', 'Kiosk'),
        ('service_center', 'Service Center'),
        ('other', 'Other'),
    ]
    site_type = models.CharField(max_length=50, choices=SITE_TYPES, default='office')
    category = models.ForeignKey('SiteCategory', on_delete=models.SET_NULL, null=True, blank=True)
    
    # Operational Information
    opening_hours = models.JSONField(default=dict, blank=True, help_text="Opening hours for each day")
    capacity = models.IntegerField(null=True, blank=True, help_text="Site capacity (people, vehicles, etc.)")
    area_sqm = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, help_text="Area in square meters")
    
    # Financial Information
    unit_price_per_passage_per_month = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)  # millimes
    monthly_rent = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)  # millimes
    security_deposit = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    
    # Service Information (for cleaning/maintenance services)
    service_frequency = models.CharField(max_length=50, default='monthly', choices=[
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('on_demand', 'On Demand'),
    ])
    
    # Equipment and Features
    has_security = models.BooleanField(default=False)
    has_parking = models.BooleanField(default=False)
    has_wifi = models.BooleanField(default=False)
    has_ac = models.BooleanField(default=False)
    equipment_list = models.JSONField(default=list, blank=True)
    
    # Assignment and Access
    assigned_user = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_sites')
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, related_name='created_sites')
    
    # Status and Dates
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('maintenance', 'Under Maintenance'),
        ('closed', 'Closed'),
        ('pending', 'Pending Activation'),
    ]
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='active')
    
    activation_date = models.DateField(null=True, blank=True)
    deactivation_date = models.DateField(null=True, blank=True)
    last_visit_date = models.DateField(null=True, blank=True)
    next_visit_date = models.DateField(null=True, blank=True)
    
    # Search
    search_vector = SearchVectorField(null=True, blank=True)
    
    # Internal Notes
    notes = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True)
    
    class Meta:
        db_table = 'sites'
        indexes = [
            models.Index(fields=['company', 'code']),
            models.Index(fields=['site_type', 'status']),
            models.Index(fields=['assigned_user']),
            models.Index(fields=['next_visit_date']),
            models.Index(fields=['latitude', 'longitude']),
            GinIndex(fields=['search_vector']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'code'],
                name='unique_site_code_per_company'
            ),
        ]
    
    def __str__(self):
        return f"{self.code} - {self.designation}"
    
    def clean(self):
        # Validate geographic coordinates
        if self.latitude is not None and not (-90 <= self.latitude <= 90):
            raise ValidationError("Latitude must be between -90 and 90")
        
        if self.longitude is not None and not (-180 <= self.longitude <= 180):
            raise ValidationError("Longitude must be between -180 and 180")
    
    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        
        # Validate contacts belong to same company (after save for many-to-many)
        for contact in self.contacts.all():
            if contact.company != self.company:
                raise ValidationError(f"Contact {contact.name} must belong to the same company")
    
    def get_full_address(self):
        """Get formatted full address"""
        if self.address:
            return self.address
        
        address_parts = [
            self.street,
            self.street2,
            f"{self.zip_code} {self.city}".strip(),
            self.state,
            self.country.name if self.country else None
        ]
        return ', '.join(filter(None, address_parts))
    
    def get_coordinates(self):
        """Get latitude and longitude as tuple"""
        if self.latitude and self.longitude:
            return (float(self.latitude), float(self.longitude))
        return None
    
    def is_open_now(self):
        """Check if site is currently open based on opening hours"""
        from datetime import datetime
        import json
        
        if not self.opening_hours:
            return True  # Assume open if no hours specified
        
        now = datetime.now()
        day_name = now.strftime('%A').lower()
        current_time = now.strftime('%H:%M')
        
        day_hours = self.opening_hours.get(day_name)
        if not day_hours:
            return False
        
        if day_hours.get('closed', False):
            return False
        
        open_time = day_hours.get('open')
        close_time = day_hours.get('close')
        
        if open_time and close_time:
            return open_time <= current_time <= close_time
        
        return True
    
    def get_distance_from(self, latitude, longitude):
        """Calculate distance from given coordinates in kilometers"""
        if not self.latitude or not self.longitude:
            return None
        
        from math import radians, cos, sin, asin, sqrt
        
        # Convert decimal degrees to radians
        lat1, lon1, lat2, lon2 = map(radians, [latitude, longitude, float(self.latitude), float(self.longitude)])
        
        # Haversine formula
        dlon = lon2 - lon1
        dlat = lat2 - lat1
        a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
        c = 2 * asin(sqrt(a))
        r = 6371  # Radius of earth in kilometers
        return c * r
    
    def get_monthly_revenue(self):
        """Calculate monthly revenue from this site"""
        from apps.contracts.models import ContractLine
        
        # Get contract lines for this site where the contract is active
        active_contract_lines = ContractLine.objects.filter(
            site=self,
            contract__status='active'
        ).select_related('contract')
        
        total_revenue = 0
        for line in active_contract_lines:
            # Calculate monthly amount from contract value
            monthly_value = line.contract.get_monthly_value() if hasattr(line.contract, 'get_monthly_value') else 0
            # Proportionate to this line's contribution to total contract value
            if line.contract.total_value > 0:
                line_proportion = line.line_total / line.contract.total_value
                total_revenue += monthly_value * line_proportion
        
        return total_revenue


class SiteCategory(TimeStampedModel):
    """Categories for organizing sites"""
    
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='site_categories')
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    color = models.CharField(max_length=7, default='#3B82F6', help_text="Hex color code")
    icon = models.CharField(max_length=50, blank=True, help_text="Icon class name")
    
    # Hierarchy
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='children')
    
    # Settings
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    
    class Meta:
        db_table = 'site_categories'
        unique_together = ['company', 'name']
        ordering = ['sort_order', 'name']
    
    def __str__(self):
        return f"{self.name} ({self.company.name})"


class SiteEquipment(TimeStampedModel):
    """Equipment and assets at sites"""
    
    EQUIPMENT_TYPES = [
        ('cleaning', 'Cleaning Equipment'),
        ('security', 'Security Equipment'),
        ('it', 'IT Equipment'),
        ('hvac', 'HVAC Equipment'),
        ('furniture', 'Furniture'),
        ('vehicle', 'Vehicle'),
        ('tool', 'Tool'),
        ('other', 'Other'),
    ]
    
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('maintenance', 'Under Maintenance'),
        ('broken', 'Broken'),
        ('retired', 'Retired'),
    ]
    
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name='equipment')
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    
    # Equipment Details
    equipment_type = models.CharField(max_length=20, choices=EQUIPMENT_TYPES)
    name = models.CharField(max_length=255)
    brand = models.CharField(max_length=100, blank=True)
    model = models.CharField(max_length=100, blank=True)
    serial_number = models.CharField(max_length=100, blank=True)
    
    # Financial
    purchase_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    purchase_date = models.DateField(null=True, blank=True)
    warranty_expiry = models.DateField(null=True, blank=True)
    
    # Status
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    last_maintenance_date = models.DateField(null=True, blank=True)
    next_maintenance_date = models.DateField(null=True, blank=True)
    
    # Metadata
    notes = models.TextField(blank=True)
    
    class Meta:
        db_table = 'site_equipment'
        indexes = [
            models.Index(fields=['site', 'equipment_type']),
            models.Index(fields=['status']),
            models.Index(fields=['next_maintenance_date']),
        ]
    
    def __str__(self):
        return f"{self.name} - {self.site.designation}"