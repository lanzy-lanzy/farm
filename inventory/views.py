from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.access import admin_or_owner_required
from config.htmx import is_htmx, modal_closed
from notifications.utils import check_and_notify_inventory, log_activity
from reports.views import _farm_context

from .forms import InventoryCategoryForm, InventoryItemForm, InventoryTransactionForm, UnitForm
from .models import InventoryCategory, InventoryItem, Unit, stock_status_filters
from .services import adjust_stock, sync_all_inventory


# Rows per page on the on-screen list; the print/PDF view never paginates.
INVENTORY_PAGE_SIZE = 20

# Maps the ?status= value to a human label for the print subtitle.
STATUS_LABELS = {"in_stock": "In Stock", "low_stock": "Low Stock", "expired": "Expired"}

SOURCE_TABS = [
    ("", "All Stock"),
    ("flocks", "Flocks"),
    ("feeding", "Feeds"),
    ("eggs", "Eggs"),
    ("deaths", "Deaths"),
    ("medicine", "Medicine"),
    ("products", "Products"),
    ("manual", "Supplies & Other"),
]
VALID_SOURCES = {code for code, _ in SOURCE_TABS if code}


def _inventory_scope(request):
    """Apply search, source module, and category before the status cards narrow the list."""
    items = InventoryItem.objects.filter(is_active=True).select_related(
        "category", "unit", "supplier", "flock", "product"
    ).order_by("source_module", "category", "name", "pk")
    search = request.GET.get("search", "").strip()
    source = request.GET.get("source", "").strip().lower()
    if source not in VALID_SOURCES:
        source = ""
    category = request.GET.get("category", "")
    if not (category.isascii() and category.isdecimal()
            and len(category) <= 19 and 0 < int(category) <= 2**63 - 1):
        category = ""
    status = request.GET.get("status", "")
    if status not in STATUS_LABELS:
        status = ""

    if search:
        items = items.filter(name__icontains=search)
    if source == "manual":
        items = items.filter(source_module__in=["manual", "delivery"])
    elif source:
        items = items.filter(source_module=source)
    if category:
        items = items.filter(category_id=category)
    params = {
        "search": search,
        "source": source,
        "category": category,
        "status": status,
        "has_filters": bool(search or source or category or status),
    }
    return items, params


def _inventory_stats(items):
    statuses = stock_status_filters()
    return items.aggregate(
        stat_total=Count("pk"),
        stat_low_stock=Count("pk", filter=statuses["low_stock"]),
        stat_expired=Count("pk", filter=statuses["expired"]),
        stat_total_value=Sum(F("quantity") * F("cost_per_unit"), default=0),
    )


@admin_or_owner_required
def inventory_list(request):
    scope, params = _inventory_scope(request)
    items = scope.filter(stock_status_filters().get(params["status"], Q()))
    paginator = Paginator(items, INVENTORY_PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page"))
    categories = InventoryCategory.objects.all()

    active_all = InventoryItem.objects.filter(is_active=True)
    raw_counts = dict(
        active_all.values_list("source_module").annotate(c=Count("pk"))
    )
    source_tabs = []
    for code, label in SOURCE_TABS:
        if code == "":
            cnt = active_all.count()
        elif code == "manual":
            cnt = raw_counts.get("manual", 0) + raw_counts.get("delivery", 0)
        else:
            cnt = raw_counts.get(code, 0)
        source_tabs.append({"code": code, "label": label, "count": cnt})

    # Query string without the page number, so pagination and print keep filters.
    filters = {k: params[k] for k in ("search", "source", "category") if params[k]}
    query = urlencode({**filters, "status": params["status"]} if params["status"] else filters)
    context = {
        "items": page_obj,
        "paginator": paginator,
        "page_obj": page_obj,
        "categories": categories,
        "source_tabs": source_tabs,
        "query": query,
        "low_stock_query": urlencode({**filters, "status": "low_stock"}),
        "expired_query": urlencode({**filters, "status": "expired"}),
        "print_url": reverse("inventory:inventory_print") + (f"?{query}" if query else ""),
        **params,
        **_inventory_stats(scope),
    }
    return render(request, "inventory/inventory_list.html", context)


@admin_or_owner_required
def inventory_sync(request):
    if request.method == "POST":
        summary = sync_all_inventory(user=request.user)
        log_activity(
            request.user,
            "update",
            "InventoryItem",
            0,
            "Full Inventory Sync",
            f"Synced {summary['flocks']} flocks, {summary['eggs']} egg records, {summary['deaths']} death logs, {summary['products']} products",
        )
        messages.success(
            request,
            f"Inventory synchronized: {summary['flocks']} flock(s), "
            f"{summary['deaths']} death log(s), "
            f"{summary['products']} product(s), and farm operations are up to date.",
        )
    return redirect("inventory:inventory_list")


@admin_or_owner_required
def inventory_print(request):
    """Standalone, filter-aware print preview: the source for Print / Save as PDF."""
    scope_items, params = _inventory_scope(request)
    items = scope_items.filter(stock_status_filters().get(params["status"], Q()))
    today = timezone.localdate()
    scope = "Complete on-hand inventory snapshot"
    if params["has_filters"]:
        parts = []
        if params["search"]:
            parts.append(f"name matching \u201c{params['search']}\u201d")
        if params["category"]:
            cat = InventoryCategory.objects.filter(pk=params["category"]).first()
            if cat:
                parts.append(f"category {cat.name}")
        if params["status"]:
            parts.append(f"status {STATUS_LABELS.get(params['status'], params['status'])}")
        scope = "Filtered inventory (" + ", ".join(parts) + ")"
    context = {
        "items": items,
        "report_title": "Inventory List",
        "report_subtitle": scope,
        "date_range": f"{today:%B %d, %Y}",  # base prints it under a "Period:" label
        "back_url": reverse("inventory:inventory_list"),
        **_inventory_stats(items),
        **_farm_context(request),
    }
    return render(request, "inventory/inventory_print.html", context)


@admin_or_owner_required
def inventory_detail(request, pk):
    item = get_object_or_404(
        InventoryItem.objects.select_related("category", "unit", "supplier"), pk=pk
    )
    movements = Paginator(item.transactions.select_related("created_by").order_by("-created_at", "-pk"), 20)
    return render(request, "inventory/inventory_detail.html", {
        "item": item,
        "movements": movements.get_page(request.GET.get("page")),
    })


@admin_or_owner_required
def inventory_create(request):
    return _inventory_form(request)


@admin_or_owner_required
def inventory_update(request, pk):
    return _inventory_form(request, get_object_or_404(InventoryItem, pk=pk))


def _inventory_form(request, item=None):
    data = request.POST if request.method == "POST" else None
    form = InventoryItemForm(data, instance=item)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            saved_item = form.save(commit=False)
            if item is None:
                saved_item.created_by = request.user
                saved_item.save()
                action = "create"
                messages.success(request, "Inventory item created successfully.")
            else:
                # A concurrent stock movement must not be overwritten by a metadata edit.
                saved_item.save(update_fields=[*form.fields, "updated_at"])
                saved_item.refresh_from_db(fields=["quantity"])
                action = "update"
                messages.success(request, "Inventory item updated successfully.")
            log_activity(request.user, action, "InventoryItem", saved_item.pk, saved_item.name)
            check_and_notify_inventory(saved_item, request)
        if is_htmx(request):
            if item is None:
                return HttpResponse(headers={"HX-Redirect": reverse("inventory:inventory_list")})
            return modal_closed()
        return redirect("inventory:inventory_list")

    template = "inventory/_form.html" if is_htmx(request) else "inventory/inventory_form.html"
    context = {
        "form": form, "item": item, "form_title": "Edit Item" if item else "Add New Item",
        "back_url": reverse("inventory:inventory_list"),
    }
    return render(request, template, context)


def _item_delete_error(item):
    if item.transactions.exists():
        return "This item has stock movement history and cannot be deleted."
    if item.supply_items.exists() or item.delivery_notices.exists():
        return "This item is linked to a supplier product or delivery and cannot be deleted."
    if item.feeding_records.exists() or item.medicine_records.exists():
        return "This item is linked to feeding or medicine records and cannot be deleted."
    return ""


@admin_or_owner_required
def inventory_delete(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            item = get_object_or_404(InventoryItem.objects.select_for_update(), pk=pk)
            error = _item_delete_error(item)
            if not error:
                try:
                    with transaction.atomic():
                        item_id, item_name = item.pk, item.name
                        item.delete()
                        log_activity(request.user, "delete", "InventoryItem", item_id, item_name)
                except ProtectedError:
                    error = "This item is used by other records and cannot be deleted."
                else:
                    messages.success(request, "Inventory item deleted successfully.")
                    return modal_closed() if is_htmx(request) else redirect("inventory:inventory_list")
    else:
        item = get_object_or_404(InventoryItem, pk=pk)
        error = _item_delete_error(item)

    template = "inventory/_delete.html" if is_htmx(request) else "inventory/inventory_confirm_delete.html"
    return render(request, template, {
        "delete_title": "Delete Item", "object_name": item.name, "delete_error": error,
        "delete_url": reverse("inventory:inventory_delete", args=[item.pk]),
        "back_url": reverse("inventory:inventory_list"),
    })


@admin_or_owner_required
def transaction_create(request, item_id=None):
    item = get_object_or_404(InventoryItem, pk=item_id, is_active=True) if item_id else None
    data = request.POST if request.method == "POST" else None
    form = InventoryTransactionForm(data, item=item)
    if request.method == "POST" and form.is_valid():
        movement = form.cleaned_data
        try:
            with transaction.atomic():
                stock_movement = adjust_stock(
                    movement["item"], movement["transaction_type"], movement["quantity"],
                    reference=movement["reference"], user=request.user, notes=movement["notes"],
                )
                log_activity(request.user, "create", "InventoryTransaction", stock_movement.pk, stock_movement)
        except InventoryItem.DoesNotExist:
            form.add_error("item", "This item is no longer available.")
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "Stock movement recorded successfully.")
            return redirect("inventory:inventory_detail", pk=movement["item"].pk)
    context = {
        "form": form, "form_title": "Record Stock Movement", "item": item,
        "back_url": reverse("inventory:inventory_detail", args=[item.pk]) if item
        else reverse("inventory:inventory_list"),
    }
    return render(request, "inventory/transaction_form.html", context)


LOOKUPS = {
    "category": (InventoryCategory, InventoryCategoryForm, "Category", "Categories"),
    "unit": (Unit, UnitForm, "Unit", "Units"),
}


@admin_or_owner_required
def lookup_list(request, kind):
    model, _, label, title = LOOKUPS[kind]
    return render(request, "inventory/lookup_list.html", {
        "rows": model.objects.annotate(item_count=Count("items")), "kind": kind,
        "form_title": title, "label": label,
        "create_route": f"inventory:{kind}_create", "edit_route": f"inventory:{kind}_update",
        "delete_route": f"inventory:{kind}_delete",
    })


@admin_or_owner_required
def lookup_form(request, kind, pk=None):
    model, form_class, label, _ = LOOKUPS[kind]
    instance = get_object_or_404(model, pk=pk) if pk is not None else None
    back_route = f"inventory:{kind}_list"
    data = request.POST if request.method == "POST" else None
    form = form_class(data, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"{label} saved successfully.")
        return redirect(back_route)
    return render(request, "inventory/_page_form.html", {
        "form": form, "form_title": f"{'Edit' if instance else 'Add'} {label}",
        "back_url": reverse(back_route),
    })


@admin_or_owner_required
def lookup_delete(request, kind, pk):
    model, _, label, _ = LOOKUPS[kind]
    back_route = f"inventory:{kind}_list"
    with transaction.atomic():
        instance = get_object_or_404(model.objects.select_for_update(), pk=pk)
        if instance.items.exists() or (kind == "unit" and instance.supply_items.exists()):
            error = f"This {label.lower()} is in use and cannot be deleted."
        elif request.method == "POST":
            try:
                with transaction.atomic():
                    instance.delete()
            except ProtectedError:
                error = f"This {label.lower()} is in use and cannot be deleted."
            else:
                messages.success(request, f"{label} deleted successfully.")
                return redirect(back_route)
        else:
            error = ""
    return render(request, "inventory/inventory_confirm_delete.html", {
        "delete_title": f"Delete {label}", "object_name": instance.name,
        "delete_error": error, "back_url": reverse(back_route),
    })
