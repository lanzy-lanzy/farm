from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("", views.inventory_list, name="inventory_list"),
    path("sync/", views.inventory_sync, name="inventory_sync"),
    # Standalone print / Save-as-PDF preview of the current filtered list.
    path("print/", views.inventory_print, name="inventory_print"),
    path("create/", views.inventory_create, name="inventory_create"),
    path("<int:pk>/", views.inventory_detail, name="inventory_detail"),
    path("<int:pk>/edit/", views.inventory_update, name="inventory_update"),
    path("<int:pk>/delete/", views.inventory_delete, name="inventory_delete"),
    path("transaction/create/", views.transaction_create, name="transaction_create"),
    path("transaction/create/<int:item_id>/", views.transaction_create, name="transaction_create_item"),
    path("categories/", views.lookup_list, {"kind": "category"}, name="category_list"),
    path("categories/create/", views.lookup_form, {"kind": "category"}, name="category_create"),
    path("categories/<int:pk>/edit/", views.lookup_form, {"kind": "category"}, name="category_update"),
    path("categories/<int:pk>/delete/", views.lookup_delete, {"kind": "category"}, name="category_delete"),
    path("units/", views.lookup_list, {"kind": "unit"}, name="unit_list"),
    path("units/create/", views.lookup_form, {"kind": "unit"}, name="unit_create"),
    path("units/<int:pk>/edit/", views.lookup_form, {"kind": "unit"}, name="unit_update"),
    path("units/<int:pk>/delete/", views.lookup_delete, {"kind": "unit"}, name="unit_delete"),
]
