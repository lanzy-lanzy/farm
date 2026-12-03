from django.contrib import messages
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from accounts.access import admin_or_owner_required, internal_only
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.http import HttpResponse

from inventory.models import InventoryItem
from .forms import FlockBatchForm, FlockCategoryForm
from .models import FlockBatch, FlockCategory
from notifications.utils import log_activity


def is_htmx(request):
    return request.headers.get("HX-Request") == "true"


def _feed_items_qs():
    qs = (
        InventoryItem.objects.filter(
            Q(category__name__icontains="feed") | Q(source_module="feeding"),
            is_active=True,
        )
        .select_related("unit")
        .order_by("name")
    )
    if qs.exists():
        return qs
    return (
        InventoryItem.objects.filter(is_active=True)
        .exclude(source_module__in=["flocks", "eggs", "products"])
        .select_related("unit")
        .order_by("name")
    )


@internal_only
def flock_list(request):
    flocks = FlockBatch.objects.select_related("category", "feed_item").all()
    status_filter = request.GET.get("status", "")
    if status_filter:
        flocks = flocks.filter(status=status_filter)
    return render(request, "flocks/flock_list.html", {"flocks": flocks, "status_filter": status_filter})


@internal_only
def flock_detail(request, pk):
    flock = get_object_or_404(FlockBatch, pk=pk)
    return render(request, "flocks/flock_detail.html", {"flock": flock})


@internal_only
def flock_create(request):
    if request.method == "POST":
        form = FlockBatchForm(request.POST)
        if form.is_valid():
            flock = form.save(commit=False)
            flock.created_by = request.user
            flock.save()
            log_activity(request.user, "create", "FlockBatch", flock.pk, flock.batch_number, "Created flock batch")
            messages.success(request, "Flock batch created successfully.")
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("flocks:flock_list")
    else:
        form = FlockBatchForm()
    template = "flocks/_form.html" if is_htmx(request) else "flocks/flock_form.html"
    return render(
        request,
        template,
        {
            "form": form,
            "categories": FlockCategory.objects.all(),
            "feed_items": _feed_items_qs(),
            "today_iso": timezone.localdate().isoformat(),
        },
    )


@internal_only
def flock_update(request, pk):
    flock = get_object_or_404(FlockBatch, pk=pk)
    if request.method == "POST":
        form = FlockBatchForm(request.POST, instance=flock)
        if form.is_valid():
            form.save()
            log_activity(request.user, "update", "FlockBatch", flock.pk, flock.batch_number, "Updated flock batch")
            messages.success(request, "Flock batch updated successfully.")
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("flocks:flock_list")
    else:
        form = FlockBatchForm(instance=flock)
    template = "flocks/_form.html" if is_htmx(request) else "flocks/flock_form.html"
    return render(
        request,
        template,
        {
            "form": form,
            "flock": flock,
            "categories": FlockCategory.objects.all(),
            "feed_items": _feed_items_qs(),
            "today_iso": timezone.localdate().isoformat(),
        },
    )


@internal_only
def flock_delete(request, pk):
    flock = get_object_or_404(FlockBatch, pk=pk)
    if request.method == "POST":
        log_activity(request.user, "delete", "FlockBatch", flock.pk, flock.batch_number, "Deleted flock batch")
        flock.delete()
        messages.success(request, "Flock batch deleted successfully.")
        if is_htmx(request):
            return HttpResponse(
                '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
            )
        return redirect("flocks:flock_list")
    template = "flocks/_delete.html" if is_htmx(request) else "flocks/flock_confirm_delete.html"
    return render(request, template, {"flock": flock})


@admin_or_owner_required
def category_list(request):
    return render(
        request,
        "inventory/lookup_list.html",
        {
            "rows": FlockCategory.objects.annotate(item_count=Count("flocks")),
            "kind": "category",
            "form_title": "Flock Categories",
            "label": "Flock Category",
            "create_route": "flocks:category_create",
            "edit_route": "flocks:category_update",
            "delete_route": "flocks:category_delete",
            "back_url": reverse("flocks:flock_list"),
        },
    )


@admin_or_owner_required
def category_create(request):
    form = FlockCategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        log_activity(request.user, "create", "FlockCategory", cat.pk, cat.name, "Created flock category")
        messages.success(request, f"Flock category '{cat.name}' created.")
        return redirect("flocks:category_list")
    return render(
        request,
        "inventory/_page_form.html",
        {
            "form": form,
            "form_title": "Add Flock Category",
            "back_url": reverse("flocks:category_list"),
        },
    )


@admin_or_owner_required
def category_update(request, pk):
    cat = get_object_or_404(FlockCategory, pk=pk)
    form = FlockCategoryForm(request.POST or None, instance=cat)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        log_activity(request.user, "update", "FlockCategory", cat.pk, cat.name, "Updated flock category")
        messages.success(request, f"Flock category '{cat.name}' updated.")
        return redirect("flocks:category_list")
    return render(
        request,
        "inventory/_page_form.html",
        {
            "form": form,
            "form_title": "Edit Flock Category",
            "back_url": reverse("flocks:category_list"),
        },
    )


@admin_or_owner_required
def category_delete(request, pk):
    cat = get_object_or_404(FlockCategory, pk=pk)
    error = "This category is assigned to one or more flocks and cannot be deleted." if cat.flocks.exists() else ""
    if request.method == "POST" and not error:
        name = cat.name
        cat.delete()
        log_activity(request.user, "delete", "FlockCategory", pk, name, "Deleted flock category")
        messages.success(request, f"Flock category '{name}' deleted.")
        return redirect("flocks:category_list")
    return render(
        request,
        "inventory/inventory_confirm_delete.html",
        {
            "delete_title": "Delete Flock Category",
            "object_name": cat.name,
            "delete_error": error,
            "back_url": reverse("flocks:category_list"),
        },
    )
