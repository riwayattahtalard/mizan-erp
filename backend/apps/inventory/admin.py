from django.contrib import admin

from apps.inventory.models import Warehouse, StockLot, StockMove

admin.site.register(Warehouse)
admin.site.register(StockLot)
admin.site.register(StockMove)
