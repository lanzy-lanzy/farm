"""Single entry point for inventory quantity changes and module synchronization.

Flocks, Feeding, Eggs, Medicine, Farm Products, Delivery Receipts, and Sales all
route through this module so stock quantities, transaction history, and low-stock
alerts stay consistent and traceable.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from notifications.utils import check_and_notify_inventory

from .models import InventoryCategory, InventoryItem, InventoryTransaction, Unit


def _get_or_create_category(name, description=""):
    cat = InventoryCategory.objects.filter(name__iexact=name).first()
    if cat is not None:
        return cat
    return InventoryCategory.objects.create(name=name, description=description)


def _get_or_create_unit(name, abbreviation):
    unit = Unit.objects.filter(name__iexact=name).first()
    if unit is not None:
        return unit
    unit = Unit.objects.filter(abbreviation__iexact=abbreviation).first()
    if unit is not None:
        return unit
    return Unit.objects.create(name=name, abbreviation=abbreviation[:10])


def _unit_for_label(label):
    cleaned = (label or "pc").strip()
    lower = cleaned.lower()
    known = {
        "pc": ("Piece", "pc"),
        "pcs": ("Piece", "pc"),
        "piece": ("Piece", "pc"),
        "pieces": ("Piece", "pc"),
        "tray": ("Tray", "tray"),
        "trays": ("Tray", "tray"),
        "kg": ("Kilogram", "kg"),
        "kilogram": ("Kilogram", "kg"),
        "sack": ("Sack", "sack"),
        "sacks": ("Sack", "sack"),
        "btl": ("Bottle", "btl"),
        "bottle": ("Bottle", "btl"),
        "l": ("Liter", "L"),
        "liter": ("Liter", "L"),
        "hd": ("Head", "hd"),
        "head": ("Head", "hd"),
    }
    if lower in known:
        return _get_or_create_unit(*known[lower])
    return _get_or_create_unit(cleaned.title()[:50], cleaned[:10])


def adjust_stock(item, transaction_type, quantity, reference, user=None, notes=None):
    with transaction.atomic():
        txn = InventoryTransaction.objects.create(
            item=item,
            transaction_type=transaction_type,
            quantity=quantity,
            reference=reference,
            notes=notes,
            created_by=user,
        )
    check_and_notify_inventory(txn.item)
    return txn


def mapped_item_for_product(product_type, product_name=None):
    """Find the InventoryItem whose stock sales draw from (product match first, then type)."""
    if product_name:
        cleaned = product_name.strip()
        # Match either InventoryItem.name (which stores product.display_name()) or product.name
        by_inv_name = InventoryItem.objects.filter(
            product__isnull=False,
            product__product_type=product_type,
            name__iexact=cleaned,
            is_active=True,
        ).select_related("product").first()
        if by_inv_name is not None:
            return by_inv_name
        by_product = InventoryItem.objects.filter(
            product__name__iexact=cleaned,
            product__product_type=product_type,
            is_active=True,
        ).select_related("product").first()
        if by_product is not None:
            return by_product
    return InventoryItem.objects.filter(sales_product_type=product_type, is_active=True).first()


def _infer_egg_size_from_name(name):
    lower = (name or "").lower()
    if "cracked" in lower:
        return "cracked"
    if "rejected" in lower or "reject" in lower:
        return "rejected"
    if "extra large" in lower or "(xl)" in lower:
        return "extra_large"
    if "jumbo" in lower:
        return "jumbo"
    if "large" in lower:
        return "large"
    if "medium" in lower:
        return "medium"
    if "small" in lower:
        return "small"
    return ""


def _safe_deduct(item, quantity, reference, user=None, notes=None):
    """Deduct quantity from item, clamping at 0 if current stock is smaller."""
    qty = Decimal(str(quantity or 0))
    if item is None or qty <= 0:
        return None
    if item.quantity >= qty:
        return adjust_stock(item, "out", qty, reference=reference, user=user, notes=notes)
    if item.quantity > 0:
        return adjust_stock(
            item,
            "adjustment",
            Decimal("0"),
            reference=reference,
            user=user,
            notes=notes or "Stock depleted by sale",
        )
    return None


def sale_stock_block_reason(product_type, quantity, product_name=None):
    """A reason the sale would oversell, or None. No mapped item means stock is untracked."""
    item = mapped_item_for_product(product_type, product_name=product_name)
    if item is None:
        return None
    if item.quantity < quantity:
        return (
            f"Only {item.quantity} {item.unit.abbreviation} of {item.name} in stock — "
            f"cannot sell {quantity}. Receive the delivery or adjust stock first."
        )
    return None


def egg_product_available_pieces(product):
    """Return available egg piece count for an egg Product, or None for non-egg products."""
    if product is None or product.product_type != "eggs":
        return None
    return _egg_stock_for_product(product)


def product_stock_block_reason(product, quantity=None, order_unit="default"):
    """Return a user-facing error if a catalog Product is out of stock or lacks requested quantity."""
    if product is None:
        return None

    if order_unit == "piece" and product.product_type == "eggs":
        avail_pcs = egg_product_available_pieces(product)
        if avail_pcs is None:
            return None
        if avail_pcs <= 0:
            return f"{product.display_name()} is currently out of stock and cannot be ordered."
        if quantity is not None:
            qty = Decimal(str(quantity))
            if qty > avail_pcs:
                avail_str = f"{int(avail_pcs)}" if avail_pcs == int(avail_pcs) else f"{avail_pcs:.2f}"
                return f"Only {avail_str} pcs of {product.display_name()} available in stock."
        return None

    item = (
        InventoryItem.objects.filter(product=product, is_active=True)
        .select_related("unit")
        .first()
    )
    if item is None:
        item = mapped_item_for_product(product.product_type, product_name=product.display_name())
    if item is None:
        return None
    unit_label = product.unit_label or (item.unit.abbreviation if item.unit_id else "unit")
    if item.quantity <= 0:
        return f"{product.display_name()} is currently out of stock and cannot be ordered."
    if quantity is not None:
        qty = Decimal(str(quantity))
        if qty > item.quantity:
            avail_str = f"{item.quantity:g}" if item.quantity == int(item.quantity) else f"{item.quantity:.2f}"
            return f"Only {avail_str} {unit_label} of {product.display_name()} available in stock."
    return None


def deduct_for_sale(sale, user=None):
    """Deduct sold quantity from Inventory and all linked source records (Eggs / Flocks / Products)."""
    ref = f"Sales Record #{sale.pk}"
    if InventoryTransaction.objects.filter(reference=ref).exists():
        return None

    item = mapped_item_for_product(sale.product_type, product_name=sale.product_name)
    qty = Decimal(str(sale.quantity or 0))
    if qty <= 0:
        return None

    # 1. Eggs sale -> deduct pieces from per-size + total Eggs inventory, then refresh egg Products
    if sale.product_type == "eggs":
        product = item.product if item and item.product_id else None
        unit_label = (product.unit_label if product else "").lower()
        egg_size = (product.egg_size if product else "") or _infer_egg_size_from_name(sale.product_name)

        if "per piece" in (sale.product_name or "").lower():
            pieces = qty
        elif "tray" in unit_label or "tray" in (sale.product_name or "").lower():
            pieces = qty * Decimal("30")
        elif "dozen" in unit_label or "dozen" in (sale.product_name or "").lower():
            pieces = qty * Decimal("12")
        else:
            pieces = qty

        txn = None
        if egg_size:
            sized_name = EGG_SIZE_INVENTORY_LABELS.get(egg_size)
            sized_item = (
                InventoryItem.objects.filter(source_module="eggs", name__iexact=sized_name, is_active=True).first()
                if sized_name
                else None
            )
            if sized_item is not None:
                txn = _safe_deduct(
                    sized_item,
                    pieces,
                    reference=f"{ref} ({egg_size})",
                    user=user,
                    notes=f"Sold {qty} {sale.product_name}",
                )

        total_egg_item = (
            InventoryItem.objects.filter(
                source_module="eggs", name__iexact="Farm Eggs (Good)", is_active=True
            ).first()
            if egg_size not in ("cracked", "rejected")
            else None
        )
        if total_egg_item is not None:
            total_txn = _safe_deduct(
                total_egg_item,
                pieces,
                reference=ref,
                user=user,
                notes=f"Sold {qty} {sale.product_name}",
            )
            txn = txn or total_txn

        sync_egg_products_from_inventory(user=user)
        return txn

    # 2. Live chicken sale -> deduct heads from linked FlockBatch (or product's flock, or FIFO active flocks)
    if sale.product_type == "chicken":
        from flocks.models import FlockBatch

        heads_remaining = int(qty)
        if heads_remaining > 0:
            product_flock = item.product.flock if (item and item.product_id and item.product.flock_id) else None
            if sale.flock_id:
                target_flocks = [sale.flock]
            elif product_flock is not None:
                target_flocks = [product_flock]
            else:
                target_flocks = list(
                    FlockBatch.objects.filter(status="active", current_quantity__gt=0).order_by("date_acquired", "pk")
                )
            for flock in target_flocks:
                if heads_remaining <= 0:
                    break
                take = min(flock.current_quantity or 0, heads_remaining)
                if take > 0:
                    flock.current_quantity = max(0, (flock.current_quantity or 0) - take)
                    flock.save()
                    heads_remaining -= take
            # FlockBatch.save() already syncs Flock inventory and Chicken Product inventory!
            return None

    # 3. Other products (dressed, manure, other) -> deduct directly from matched InventoryItem
    if item is None:
        return None
    return _safe_deduct(item, qty, reference=ref, user=user, notes=f"Sold {qty} {sale.product_name}")


def stock_target_for_notice(notice):
    """Explicit receive-time booking wins; then the catalog mapping; then no stock movement."""
    if notice.inventory_item_id:
        return notice.inventory_item
    if notice.supply_item_id:
        return notice.supply_item.inventory_item
    return None


def receive_for_notice(notice, user=None):
    item = stock_target_for_notice(notice)
    if item is None:
        return None
    return adjust_stock(
        item,
        "in",
        notice.quantity,
        reference=f"Delivery Notice #{notice.pk}",
        user=user,
    )


# ---------------------------------------------------------------------------
# Farm-operation & Product synchronization
# ---------------------------------------------------------------------------


DEFAULT_EGG_PRICES = {
    "small": Decimal("180.00"),
    "medium": Decimal("200.00"),
    "large": Decimal("220.00"),
    "extra_large": Decimal("240.00"),
    "jumbo": Decimal("260.00"),
    "cracked": Decimal("90.00"),
    "rejected": Decimal("60.00"),
}


def ensure_product_for_flock(flock, user=None):
    """Ensure every FlockBatch is reflected as a sellable Product in Farm Products."""
    from sales.models import Product

    prod_name = f"Live Chicken — {flock.breed} ({flock.batch_number})"
    should_be_active = flock.status == "active" and (flock.current_quantity or 0) > 0
    existing = Product.objects.filter(flock=flock).first()
    if existing is None:
        return Product.objects.create(
            name=prod_name,
            product_type="chicken",
            unit_label="head",
            unit_price=Decimal("190.00"),
            is_active=should_be_active,
            flock=flock,
            created_by=user or flock.created_by,
        )

    changed = []
    if existing.name != prod_name:
        existing.name = prod_name
        changed.append("name")
    if existing.is_active != should_be_active:
        existing.is_active = should_be_active
        changed.append("is_active")
    if changed:
        existing.save(update_fields=[*changed, "updated_at"])
        sync_product_to_inventory(existing, user=user or flock.created_by)
    return existing


def ensure_chicken_product_for_flocks(user=None):
    """Backwards-compatible helper (per-flock products are managed by ensure_product_for_flock)."""
    return None


def ensure_egg_product_for_size(size_code, user=None):
    """Ensure a sellable egg catalog Product exists for a harvested egg size/grade."""
    from sales.models import Product

    if size_code:
        if Product.objects.filter(product_type="eggs", egg_size=size_code).exists():
            return
        if size_code == "cracked":
            prod_name = "Cracked Eggs"
        elif size_code == "rejected":
            prod_name = "Rejected Eggs"
        else:
            prod_name = "Fresh Eggs"
        Product.objects.create(
            name=prod_name,
            product_type="eggs",
            egg_size=size_code,
            unit_label="tray",
            unit_price=DEFAULT_EGG_PRICES.get(size_code, Decimal("210.00")),
            is_active=True,
            created_by=user,
        )
    else:
        if Product.objects.filter(product_type="eggs").exists():
            return
        Product.objects.create(
            name="Fresh Eggs",
            product_type="eggs",
            egg_size="",
            unit_label="tray",
            unit_price=Decimal("210.00"),
            is_active=True,
            created_by=user,
        )


def sync_flock_to_inventory(flock, user=None):
    """Keep a FlockBatch synchronized with its InventoryItem under 'Flocks'."""
    category = _get_or_create_category("Flocks", "Live poultry flock batches")
    unit = _get_or_create_unit("Head", "hd")
    target_qty = Decimal(str(flock.current_quantity if flock.status == "active" else 0))
    item_name = f"{flock.batch_number} — {flock.breed}"
    desc = f"Flock batch {flock.batch_number} ({flock.get_growing_stage_display()}, {flock.get_status_display()})"

    item = InventoryItem.objects.filter(flock=flock).first()
    if item is None:
        item = InventoryItem.objects.create(
            category=category,
            name=item_name,
            description=desc,
            quantity=Decimal("0"),
            unit=unit,
            reorder_level=Decimal("20"),
            source_module="flocks",
            flock=flock,
            is_active=True,
            created_by=user or flock.created_by,
        )
        if target_qty > 0:
            adjust_stock(
                item,
                "in",
                target_qty,
                reference=f"Flock Batch #{flock.pk} ({flock.batch_number})",
                user=user or flock.created_by,
                notes="Initial flock inventory sync",
            )
        ensure_product_for_flock(flock, user=user or flock.created_by)
        sync_flock_products_from_inventory(user=user or flock.created_by)
        return item

    changed_fields = []
    if item.name != item_name:
        item.name = item_name
        changed_fields.append("name")
    if item.description != desc:
        item.description = desc
        changed_fields.append("description")
    if item.category_id != category.pk:
        item.category = category
        changed_fields.append("category")
    if item.source_module != "flocks":
        item.source_module = "flocks"
        changed_fields.append("source_module")
    if changed_fields:
        item.save(update_fields=[*changed_fields, "updated_at"])

    if item.quantity != target_qty:
        adjust_stock(
            item,
            "adjustment",
            target_qty,
            reference=f"Flock Sync #{flock.pk} ({flock.batch_number})",
            user=user or flock.created_by,
            notes=f"Synced flock quantity ({flock.get_status_display()})",
        )
    ensure_product_for_flock(flock, user=user or flock.created_by)
    sync_flock_products_from_inventory(user=user or flock.created_by)
    return item


def sync_flock_products_from_inventory(user=None):
    """Keep chicken-type Product inventory items in sync with their linked flock or total active flocks."""
    from flocks.models import FlockBatch

    chicken_items = InventoryItem.objects.filter(
        product__isnull=False,
        product__product_type="chicken",
    ).select_related("product", "product__flock")
    if not chicken_items.exists():
        return
    total_birds = Decimal(
        str(
            FlockBatch.objects.filter(status="active").aggregate(total=Sum("current_quantity"))["total"]
            or 0
        )
    )
    for prod_item in chicken_items:
        linked_flock = prod_item.product.flock
        if linked_flock is not None:
            target = Decimal(str(linked_flock.current_quantity if linked_flock.status == "active" else 0))
        else:
            target = total_birds
        if prod_item.quantity != target:
            adjust_stock(
                prod_item,
                "adjustment",
                target,
                reference=f"Flock Product Sync ({prod_item.product.name})",
                user=user,
                notes="Auto-synced from active flocks in inventory",
            )


EGG_SIZE_INVENTORY_LABELS = {
    "small": "Farm Eggs — Small",
    "medium": "Farm Eggs — Medium",
    "large": "Farm Eggs — Large",
    "extra_large": "Farm Eggs — Extra Large (XL)",
    "jumbo": "Farm Eggs — Jumbo",
    "cracked": "Farm Eggs — Cracked",
    "rejected": "Farm Eggs — Rejected",
}


def get_or_create_egg_inventory_item(user=None):
    """Return the canonical 'Farm Eggs (Good)' inventory item for total egg production."""
    category = _get_or_create_category("Eggs", "Collected farm egg inventory")
    unit = _get_or_create_unit("Piece", "pc")
    item = InventoryItem.objects.filter(
        source_module="eggs", name__iexact="Farm Eggs (Good)", is_active=True
    ).first()
    if item is None:
        item = InventoryItem.objects.filter(category=category, name__iexact="Farm Eggs (Good)").first()
    if item is None:
        eggs_type_taken = InventoryItem.objects.filter(sales_product_type="eggs").exists()
        item = InventoryItem.objects.create(
            category=category,
            name="Farm Eggs (Good)",
            description="Total good eggs collected from daily egg production records",
            quantity=Decimal("0"),
            unit=unit,
            reorder_level=Decimal("100"),
            source_module="eggs",
            sales_product_type=None if eggs_type_taken else "eggs",
            is_active=True,
            created_by=user,
        )
    elif item.source_module != "eggs":
        item.source_module = "eggs"
        item.save(update_fields=["source_module", "updated_at"])
    return item


def get_or_create_sized_egg_inventory_item(size_code, user=None):
    """Return or create the per-size egg inventory item (e.g. 'Farm Eggs — Large')."""
    item_name = EGG_SIZE_INVENTORY_LABELS.get(size_code)
    if not item_name:
        return None
    category = _get_or_create_category("Eggs", "Collected farm egg inventory")
    unit = _get_or_create_unit("Piece", "pc")
    item = InventoryItem.objects.filter(category=category, name__iexact=item_name).first()
    if item is None:
        item = InventoryItem.objects.create(
            category=category,
            name=item_name,
            description=f"Harvested good eggs ({item_name.split('— ')[-1]}) synced from Egg Production",
            quantity=Decimal("0"),
            unit=unit,
            reorder_level=Decimal("60"),
            source_module="eggs",
            is_active=True,
            created_by=user,
        )
    elif item.source_module != "eggs":
        item.source_module = "eggs"
        item.save(update_fields=["source_module", "updated_at"])
    return item


def _egg_stock_for_product(product):
    """Return available egg piece count for a given egg Product (size-specific if egg_size is set)."""
    if getattr(product, "egg_size", ""):
        sized_name = EGG_SIZE_INVENTORY_LABELS.get(product.egg_size)
        if sized_name:
            sized_item = InventoryItem.objects.filter(
                source_module="eggs", name__iexact=sized_name, is_active=True
            ).first()
            return sized_item.quantity if sized_item else Decimal("0")
    total_item = InventoryItem.objects.filter(
        source_module="eggs", name__iexact="Farm Eggs (Good)", is_active=True
    ).first()
    return total_item.quantity if total_item else Decimal("0")


def sync_egg_products_from_inventory(user=None):
    """Keep egg-type Product inventory items in sync with size-matched (or total) egg inventory."""
    egg_items = InventoryItem.objects.filter(
        product__isnull=False,
        product__product_type="eggs",
        is_active=True,
    ).select_related("product")
    if not egg_items.exists():
        return
    for prod_item in egg_items:
        available_eggs = _egg_stock_for_product(prod_item.product)
        label = (prod_item.product.unit_label or "").lower()
        if "tray" in label:
            target = available_eggs // Decimal("30")
        elif "dozen" in label:
            target = available_eggs // Decimal("12")
        else:
            target = available_eggs
        if prod_item.quantity != target:
            adjust_stock(
                prod_item,
                "adjustment",
                target,
                reference=f"Egg Product Sync ({prod_item.product.display_name()})",
                user=user,
                notes="Auto-synced from harvested eggs in inventory",
            )


def sync_egg_production_to_inventory(
    egg_record,
    previous_good_eggs=0,
    previous_sizes=None,
    previous_cracked_eggs=0,
    previous_rejected_eggs=0,
    user=None,
):
    """Synchronize an EggProduction record's total, per-size, cracked, and rejected eggs into Inventory & Products."""
    actor = user or egg_record.recorded_by
    item = get_or_create_egg_inventory_item(user=actor)
    delta = Decimal(str((egg_record.good_eggs or 0) - (previous_good_eggs or 0)))
    ref = f"Egg Production #{egg_record.pk} ({egg_record.flock.batch_number})"
    if delta > 0:
        adjust_stock(
            item,
            "in",
            delta,
            reference=ref,
            user=actor,
            notes=f"Collected on {egg_record.production_date}",
        )
    elif delta < 0:
        new_qty = max(Decimal("0"), item.quantity + delta)
        adjust_stock(
            item,
            "adjustment",
            new_qty,
            reference=ref,
            user=actor,
            notes=f"Adjusted from egg production update ({egg_record.production_date})",
        )

    # Sync each harvested egg size into its own Eggs inventory item & ensure sellable Product
    prev_map = dict(previous_sizes or {})
    curr_map = dict(egg_record.size_counts() if hasattr(egg_record, "size_counts") else {})
    any_sized = any((v or 0) > 0 for v in curr_map.values())

    # Include cracked and rejected eggs as sellable low-price grades
    prev_map["cracked"] = previous_cracked_eggs or 0
    curr_map["cracked"] = egg_record.cracked_eggs or 0
    prev_map["rejected"] = previous_rejected_eggs or 0
    curr_map["rejected"] = egg_record.rejected_eggs or 0

    for size_code, curr_qty in curr_map.items():
        old_qty = prev_map.get(size_code, 0) or 0
        size_delta = Decimal(str((curr_qty or 0) - old_qty))
        if size_delta == 0:
            continue
        sized_item = get_or_create_sized_egg_inventory_item(size_code, user=actor)
        if sized_item is None:
            continue
        size_ref = f"Egg Harvest #{egg_record.pk} ({egg_record.flock.batch_number} · {size_code})"
        if size_delta > 0:
            adjust_stock(
                sized_item,
                "in",
                size_delta,
                reference=size_ref,
                user=actor,
                notes=f"Harvested on {egg_record.production_date}",
            )
            ensure_egg_product_for_size(size_code, user=actor)
        else:
            new_size_qty = max(Decimal("0"), sized_item.quantity + size_delta)
            adjust_stock(
                sized_item,
                "adjustment",
                new_size_qty,
                reference=size_ref,
                user=actor,
                notes=f"Adjusted from egg harvest update ({egg_record.production_date})",
            )

    if not any_sized and delta > 0:
        ensure_egg_product_for_size("", user=actor)

    sync_egg_products_from_inventory(user=actor)
    return item


def sync_feeding_to_inventory(feeding_record, user=None):
    """Deduct feed used in a FeedingRecord from Inventory and tag source_module='feeding'."""
    item = feeding_record.feed_item
    if item is None:
        return None
    if item.source_module == "manual":
        item.source_module = "feeding"
        item.save(update_fields=["source_module", "updated_at"])
    ref = f"Feeding Record #{feeding_record.pk}"
    if not InventoryTransaction.objects.filter(reference=ref).exists():
        qty = Decimal(str(feeding_record.quantity_used or 0))
        if qty > 0:
            try:
                adjust_stock(
                    item,
                    "out",
                    qty,
                    reference=ref,
                    user=user or feeding_record.recorded_by,
                    notes=f"Fed to {feeding_record.flock.batch_number} on {feeding_record.feeding_date}",
                )
            except ValidationError:
                # If stock is already lower than quantity_used, clamp to 0 via adjustment
                adjust_stock(
                    item,
                    "adjustment",
                    Decimal("0"),
                    reference=ref,
                    user=user or feeding_record.recorded_by,
                    notes=f"Fed to {feeding_record.flock.batch_number} (stock depleted)",
                )
    return item


def sync_medicine_to_inventory(medicine_record, user=None):
    """Link & deduct a MedicineRecord from Inventory under Medicine/Vaccine/Vitamin."""
    category_map = {
        "medicine": "Medicine",
        "vaccine": "Vaccine",
        "vitamin": "Vitamin",
    }
    cat_name = category_map.get(medicine_record.medicine_type, "Medicine")
    item = medicine_record.medicine_item

    if item is None and medicine_record.medicine_name:
        item = InventoryItem.objects.filter(name__iexact=medicine_record.medicine_name.strip()).first()
        if item is None:
            category = _get_or_create_category(cat_name, f"Poultry {cat_name.lower()} supplies")
            unit = _get_or_create_unit("Bottle", "btl")
            item = InventoryItem.objects.create(
                category=category,
                name=medicine_record.medicine_name.strip(),
                description=f"Auto-synced from {cat_name} record",
                quantity=Decimal("0"),
                unit=unit,
                reorder_level=Decimal("5"),
                source_module="medicine",
                is_active=True,
                created_by=user or medicine_record.recorded_by,
            )
        # Persist FK without re-triggering MedicineRecord.save()
        type(medicine_record).objects.filter(pk=medicine_record.pk).update(medicine_item=item)
        medicine_record.medicine_item = item

    if item is None:
        return None

    if item.source_module == "manual":
        item.source_module = "medicine"
        item.save(update_fields=["source_module", "updated_at"])

    ref = f"Medicine Record #{medicine_record.pk}"
    qty = Decimal(str(medicine_record.quantity_used or 0))
    if qty > 0 and not InventoryTransaction.objects.filter(reference=ref).exists():
        if item.quantity >= qty:
            adjust_stock(
                item,
                "out",
                qty,
                reference=ref,
                user=user or medicine_record.recorded_by,
                notes=f"Administered to {medicine_record.flock.batch_number} on {medicine_record.date_administered}",
            )
        elif item.quantity > 0:
            adjust_stock(
                item,
                "adjustment",
                Decimal("0"),
                reference=ref,
                user=user or medicine_record.recorded_by,
                notes=f"Administered to {medicine_record.flock.batch_number} (stock depleted)",
            )
    return item


def _sync_source_inventory_price(product):
    """Propagate a Product's selling unit_price to its linked source InventoryItem (Eggs / Flock)."""
    price = product.unit_price or Decimal("0")
    if product.product_type == "eggs" and product.egg_size:
        sized_name = EGG_SIZE_INVENTORY_LABELS.get(product.egg_size)
        if sized_name:
            label = (product.unit_label or "").lower()
            if "tray" in label:
                per_piece = (price / Decimal("30")).quantize(Decimal("0.01"))
            elif "dozen" in label:
                per_piece = (price / Decimal("12")).quantize(Decimal("0.01"))
            else:
                per_piece = price
            InventoryItem.objects.filter(
                source_module="eggs", name__iexact=sized_name
            ).update(cost_per_unit=per_piece)
    elif product.product_type == "chicken" and product.flock_id:
        InventoryItem.objects.filter(flock_id=product.flock_id).update(cost_per_unit=price)


def sync_product_to_inventory(product, user=None):
    """Reflect a sales.Product in Inventory with its exact name, unit, price, and quantity."""
    category = _get_or_create_category("Products", "Sellable farm products from the sales catalog")
    unit = _unit_for_label(product.unit_label)

    item = InventoryItem.objects.filter(product=product).first()
    inv_name = product.display_name()
    if item is None:
        # Compute sensible initial quantity for newly synced products
        initial_qty = Decimal("0")
        if product.product_type == "eggs":
            available_eggs = _egg_stock_for_product(product)
            if available_eggs > 0:
                label = (product.unit_label or "").lower()
                if "tray" in label:
                    initial_qty = available_eggs // Decimal("30")
                elif "dozen" in label:
                    initial_qty = available_eggs // Decimal("12")
                else:
                    initial_qty = available_eggs
        elif product.product_type == "chicken":
            from flocks.models import FlockBatch

            total_birds = (
                FlockBatch.objects.filter(status="active").aggregate(total=Sum("current_quantity"))["total"]
                or 0
            )
            initial_qty = Decimal(str(total_birds))

        item = InventoryItem.objects.create(
            category=category,
            name=inv_name,
            description=f"Catalog product ({product.get_product_type_display()})",
            quantity=Decimal("0"),
            unit=unit,
            cost_per_unit=product.unit_price or Decimal("0"),
            reorder_level=Decimal("10"),
            source_module="products",
            product=product,
            is_active=product.is_active,
            created_by=user or product.created_by,
        )
        if initial_qty > 0:
            adjust_stock(
                item,
                "in",
                initial_qty,
                reference=f"Product Sync #{product.pk} ({inv_name})",
                user=user or product.created_by,
                notes="Initial stock synced from farm records",
            )
        _sync_source_inventory_price(product)
        return item

    changed_fields = []
    if item.name != inv_name:
        item.name = inv_name
        changed_fields.append("name")
    if item.cost_per_unit != product.unit_price:
        item.cost_per_unit = product.unit_price
        changed_fields.append("cost_per_unit")
    if item.unit_id != unit.pk:
        item.unit = unit
        changed_fields.append("unit")
    if item.is_active != product.is_active:
        item.is_active = product.is_active
        changed_fields.append("is_active")
    if item.source_module != "products":
        item.source_module = "products"
        changed_fields.append("source_module")
    if changed_fields:
        item.save(update_fields=[*changed_fields, "updated_at"])
    _sync_source_inventory_price(product)
    return item


def sync_deaths_to_inventory(flock, user=None, death_record=None):
    """Track recorded mortality/deaths for a FlockBatch inside Inventory under 'Deaths'."""
    from deaths.models import DeathRecord

    if flock is None:
        return None

    category = _get_or_create_category("Deaths / Mortality", "Recorded poultry mortality counts by flock batch")
    unit = _get_or_create_unit("Head", "hd")
    agg = DeathRecord.objects.filter(flock=flock).aggregate(total=Sum("quantity"))
    total_deaths = Decimal(str(agg["total"] or 0))
    record_count = DeathRecord.objects.filter(flock=flock).count()

    item_name = f"Deaths — {flock.batch_number} ({flock.breed})"
    latest = death_record or DeathRecord.objects.filter(flock=flock).order_by("-date_recorded", "-pk").first()
    cause_suffix = f" · Latest cause: {latest.cause_of_death}" if latest and latest.cause_of_death else ""
    desc = f"Recorded deaths for flock {flock.batch_number} ({record_count} record{'s' if record_count != 1 else ''}){cause_suffix}"

    item = InventoryItem.objects.filter(
        source_module="deaths",
        name__iexact=item_name,
    ).first()
    if item is None:
        # Also check by prefix in case breed was renamed
        item = InventoryItem.objects.filter(
            source_module="deaths",
            name__istartswith=f"Deaths — {flock.batch_number}",
        ).first()

    if item is None:
        if total_deaths <= 0:
            return None
        item = InventoryItem.objects.create(
            category=category,
            name=item_name,
            description=desc,
            quantity=Decimal("0"),
            unit=unit,
            cost_per_unit=Decimal("0"),
            reorder_level=Decimal("0"),
            source_module="deaths",
            is_active=True,
            created_by=user or (latest.recorded_by if latest else flock.created_by),
        )
        adjust_stock(
            item,
            "in",
            total_deaths,
            reference=f"Death Record Sync — {flock.batch_number}",
            user=user or (latest.recorded_by if latest else flock.created_by),
            notes=f"Recorded {int(total_deaths)} dead bird(s) in {flock.batch_number}"
            + (f" ({latest.cause_of_death})" if latest and latest.cause_of_death else ""),
        )
        return item

    should_be_active = total_deaths > 0
    changed_fields = []
    if item.name != item_name:
        item.name = item_name
        changed_fields.append("name")
    if item.description != desc:
        item.description = desc
        changed_fields.append("description")
    if item.category_id != category.pk:
        item.category = category
        changed_fields.append("category")
    if item.is_active != should_be_active:
        item.is_active = should_be_active
        changed_fields.append("is_active")
    if changed_fields:
        item.save(update_fields=[*changed_fields, "updated_at"])

    if item.quantity != total_deaths:
        delta = total_deaths - item.quantity
        if delta > 0:
            adjust_stock(
                item,
                "in",
                delta,
                reference=f"Death Record #{death_record.pk} ({flock.batch_number})" if death_record else f"Death Sync — {flock.batch_number}",
                user=user or (latest.recorded_by if latest else flock.created_by),
                notes=f"+{int(delta)} dead bird(s) recorded"
                + (f" ({latest.cause_of_death})" if latest and latest.cause_of_death else ""),
            )
        else:
            adjust_stock(
                item,
                "adjustment",
                total_deaths,
                reference=f"Death Sync — {flock.batch_number}",
                user=user or (latest.recorded_by if latest else flock.created_by),
                notes=f"Updated total deaths to {int(total_deaths)} head(s)",
            )
    return item


def sync_all_inventory(user=None):
    """Idempotent full sync across Flocks, Feeding, Eggs, Deaths, Medicine, and Products."""
    from deaths.models import DeathRecord
    from eggs.models import EggProduction
    from flocks.models import FlockBatch
    from medicine.models import MedicineRecord
    from sales.models import Product

    summary = {"flocks": 0, "eggs": 0, "deaths": 0, "feeds": 0, "medicine": 0, "products": 0}

    # 1. Classify existing feed & medicine items by category
    summary["feeds"] = InventoryItem.objects.filter(
        source_module="manual", category__name__icontains="feed"
    ).update(source_module="feeding")
    summary["medicine"] = InventoryItem.objects.filter(
        source_module="manual",
        category__name__iregex=r"medicine|vaccine|vitamin",
    ).update(source_module="medicine")

    # 2. Sync all flocks
    for flock in FlockBatch.objects.all():
        sync_flock_to_inventory(flock, user=user)
        summary["flocks"] += 1

    # 3. Sync any egg production records not yet recorded in inventory transactions
    for egg in EggProduction.objects.select_related("flock").all():
        ref = f"Egg Production #{egg.pk} ({egg.flock.batch_number})"
        if egg.good_eggs and not InventoryTransaction.objects.filter(reference=ref).exists():
            sync_egg_production_to_inventory(egg, previous_good_eggs=0, user=user)
            summary["eggs"] += 1

    # 4. Sync recorded deaths per flock into Inventory
    death_flock_ids = DeathRecord.objects.values_list("flock_id", flat=True).distinct()
    for flock in FlockBatch.objects.filter(pk__in=death_flock_ids):
        if sync_deaths_to_inventory(flock, user=user) is not None:
            summary["deaths"] += 1

    # 5. Sync any unlinked medicine records
    for med in MedicineRecord.objects.select_related("flock", "medicine_item").all():
        sync_medicine_to_inventory(med, user=user)

    # 6. Sync all catalog products (and refresh egg/flock derived product quantities)
    for product in Product.objects.all():
        sync_product_to_inventory(product, user=user)
        summary["products"] += 1
    sync_egg_products_from_inventory(user=user)
    sync_flock_products_from_inventory(user=user)

    return summary
