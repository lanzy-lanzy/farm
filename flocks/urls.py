from django.urls import path

from . import views

app_name = "flocks"

urlpatterns = [
    path("", views.flock_list, name="flock_list"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/create/", views.category_create, name="category_create"),
    path("categories/<int:pk>/edit/", views.category_update, name="category_update"),
    path("categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    path("create/", views.flock_create, name="flock_create"),
    path("<int:pk>/", views.flock_detail, name="flock_detail"),
    path("<int:pk>/edit/", views.flock_update, name="flock_update"),
    path("<int:pk>/delete/", views.flock_delete, name="flock_delete"),
]
