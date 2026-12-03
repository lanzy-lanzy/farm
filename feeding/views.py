from django.contrib import messages
from django.db.models import Count, Q
from django.urls import reverse
from accounts.access import admin_or_owner_required, internal_only
from django.shortcuts import get_object_or_404, redirect, render
from django.http import HttpResponse

from .forms import FeedCategoryForm, FeedingRecordForm
from .models import FeedCategory, FeedingRecord
from flocks.models import FlockBatch
from inventory.models import InventoryItem, Unit
from notifications.utils import log_activity


def is_htmx(request):
    return request.headers.get("HX-Request") == "true"


@internal_only
def feeding_list(request):
    records = FeedingRecord.objects.select_related(
        "flock", "feed_category", "feed_item", "feed_item__unit", "unit"
    ).all()
    return render(request, "feeding/feeding_list.html", {"records": records})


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
def feeding_create(request):
    flocks = FlockBatch.objects.filter(status="active")
    feed_items = _feed_items_qs()
    feed_categories = FeedCategory.objects.all()
    units = Unit.objects.all()
    if request.method == "POST":
        form = FeedingRecordForm(request.POST)
        if form.is_valid():
            record = form.save(commit=False)
            if record.unit_id is None and record.feed_item_id:
                record.unit = record.feed_item.unit
            record.recorded_by = request.user
            record.save()
            log_activity(request.user, "create", "FeedingRecord", record.pk, record.__str__(), "Created feeding record")
            messages.success(request, "Feeding record created successfully.")
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("feeding:feeding_list")
    else:
        form = FeedingRecordForm()
    template = "feeding/_form.html" if is_htmx(request) else "feeding/feeding_form.html"
    return render(
        request,
        template,
        {
            "form": form,
            "flocks": flocks,
            "feed_items": feed_items,
            "feed_categories": feed_categories,
            "units": units,
        },
    )


@internal_only
def feeding_update(request, pk):
    record = get_object_or_404(FeedingRecord, pk=pk)
    flocks = FlockBatch.objects.filter(status="active")
    feed_items = _feed_items_qs()
    feed_categories = FeedCategory.objects.all()
    units = Unit.objects.all()
    if request.method == "POST":
        form = FeedingRecordForm(request.POST, instance=record)
        if form.is_valid():
            updated = form.save(commit=False)
            if updated.unit_id is None and updated.feed_item_id:
                updated.unit = updated.feed_item.unit
            updated.save()
            log_activity(request.user, "update", "FeedingRecord", record.pk, record.__str__(), "Updated feeding record")
            messages.success(request, "Feeding record updated successfully.")
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("feeding:feeding_list")
    else:
        form = FeedingRecordForm(instance=record)
    template = "feeding/_form.html" if is_htmx(request) else "feeding/feeding_form.html"
    return render(
        request,
        template,
        {
            "form": form,
            "record": record,
            "flocks": flocks,
            "feed_items": feed_items,
            "feed_categories": feed_categories,
            "units": units,
        },
    )


@internal_only
def feeding_delete(request, pk):
    record = get_object_or_404(FeedingRecord, pk=pk)
    if request.method == "POST":
        log_activity(request.user, "delete", "FeedingRecord", record.pk, record.__str__(), "Deleted feeding record")
        record.delete()
        messages.success(request, "Feeding record deleted successfully.")
        if is_htmx(request):
            return HttpResponse(
                '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
            )
        return redirect("feeding:feeding_list")
    template = "feeding/_delete.html" if is_htmx(request) else "feeding/feeding_confirm_delete.html"
    return render(request, template, {"record": record})


@internal_only
def feeding_history(request, flock_id):
    records = FeedingRecord.objects.filter(flock_id=flock_id)
    return render(request, "feeding/feeding_history.html", {"records": records})


@admin_or_owner_required
def category_list(request):
    return render(
        request,
        "inventory/lookup_list.html",
        {
            "rows": FeedCategory.objects.annotate(item_count=Count("feeding_records")),
            "kind": "category",
            "form_title": "Feed Categories",
            "label": "Feed Category",
            "create_route": "feeding:category_create",
            "edit_route": "feeding:category_update",
            "delete_route": "feeding:category_delete",
            "back_url": reverse("feeding:feeding_list"),
        },
    )


@admin_or_owner_required
def category_create(request):
    form = FeedCategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        log_activity(request.user, "create", "FeedCategory", cat.pk, cat.name, "Created feed category")
        messages.success(request, f"Feed category '{cat.name}' created.")
        return redirect("feeding:category_list")
    return render(
        request,
        "inventory/_page_form.html",
        {
            "form": form,
            "form_title": "Add Feed Category",
            "back_url": reverse("feeding:category_list"),
        },
    )


@admin_or_owner_required
def category_update(request, pk):
    cat = get_object_or_404(FeedCategory, pk=pk)
    form = FeedCategoryForm(request.POST or None, instance=cat)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        log_activity(request.user, "update", "FeedCategory", cat.pk, cat.name, "Updated feed category")
        messages.success(request, f"Feed category '{cat.name}' updated.")
        return redirect("feeding:category_list")
    return render(
        request,
        "inventory/_page_form.html",
        {
            "form": form,
            "form_title": "Edit Feed Category",
            "back_url": reverse("feeding:category_list"),
        },
    )


@admin_or_owner_required
def category_delete(request, pk):
    cat = get_object_or_404(FeedCategory, pk=pk)
    error = "This category is used by feeding records and cannot be deleted." if cat.feeding_records.exists() else ""
    if request.method == "POST" and not error:
        name = cat.name
        cat.delete()
        log_activity(request.user, "delete", "FeedCategory", pk, name, "Deleted feed category")
        messages.success(request, f"Feed category '{name}' deleted.")
        return redirect("feeding:category_list")
    return render(
        request,
        "inventory/inventory_confirm_delete.html",
        {
            "delete_title": "Delete Feed Category",
            "object_name": cat.name,
            "delete_error": error,
            "back_url": reverse("feeding:category_list"),
        },
    )
