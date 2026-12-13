from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("", views.sales_list, name="sales_list"),
    path("print/", views.sales_print, name="sales_print"),
    path("export-pdf/", views.sales_export_pdf, name="sales_export_pdf"),
    path("requests/", views.order_request_queue, name="order_request_queue"),
    path("requests/create-on-behalf/", views.order_request_create_internal, name="order_request_create_internal"),
    path("requests/<int:pk>/", views.order_request_review, name="order_request_review"),
    path("requests/<int:pk>/receipt/", views.order_request_receipt_print, name="order_request_receipt_print"),
    path("requests/<int:pk>/convert/", views.order_request_convert, name="order_request_convert"),
    path("products/", views.product_list, name="product_list"),
    path("products/create/", views.product_create, name="product_create"),
    path("products/<int:pk>/edit/", views.product_update, name="product_update"),
    path("products/<int:pk>/toggle/", views.product_toggle, name="product_toggle"),
    path("create/", views.sales_create, name="sales_create"),
    path("bulk-delete/", views.sales_bulk_delete, name="sales_bulk_delete"),
    path("<int:pk>/", views.sales_detail, name="sales_detail"),
    path("<int:pk>/edit/", views.sales_update, name="sales_update"),
    path("<int:pk>/delete/", views.sales_delete, name="sales_delete"),
]
