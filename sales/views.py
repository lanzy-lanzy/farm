from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from accounts.access import admin_or_owner_required, internal_only
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.http import HttpResponse

from inventory.services import deduct_for_sale, sale_stock_block_reason
from .forms import (
    OrderRequestOnBehalfForm,
    OrderRequestQuoteForm,
    ProductForm,
    SalesRecordForm,
)
from .models import Product, SalesRecord
from buyers.models import Buyer, OrderRequest
from buyers.workflow import WorkflowError, advance_order, complete_order
from flocks.models import FlockBatch
from notifications.utils import log_activity, notify_user


def is_htmx(request):
    return request.headers.get("HX-Request") == "true"


def is_elevated(user):
    """Owner/admin: may correct financials, override quotes and credit limits."""
    return user.is_admin_user() or user.is_owner()


def credit_block_reason(buyer, new_unpaid):
    """Return a human-readable reason the sale breaches the buyer's credit limit, or None."""
    if buyer is None or buyer.credit_limit is None or new_unpaid is None or new_unpaid <= 0:
        return None
    projected = buyer.outstanding_balance + new_unpaid
    if projected > buyer.credit_limit:
        return (
            f"{buyer.name} would owe ₱{projected:,.2f} against a credit limit of "
            f"₱{buyer.credit_limit:,.2f}."
        )
    return None


def _sales_filter_scope(request):
    """Filter SalesRecord and matching ExpenseRecord by search, period (daily/monthly/yearly), and date range."""
    from expenses.models import ExpenseRecord

    today = timezone.localdate()
    search = request.GET.get("search", "").strip()
    period = request.GET.get("period", "").strip().lower()
    if period not in ("", "daily", "monthly", "yearly", "custom"):
        period = ""

    raw_start = request.GET.get("start_date", "").strip()
    raw_end = request.GET.get("end_date", "").strip()
    start_date = parse_date(raw_start) if raw_start else None
    end_date = parse_date(raw_end) if raw_end else None

    if period == "daily":
        start_date = today
        end_date = today
        period_label = f"Daily — {today:%B %d, %Y}"
    elif period == "monthly":
        start_date = today.replace(day=1)
        end_date = today
        period_label = f"Monthly — {today:%B %Y}"
    elif period == "yearly":
        start_date = today.replace(month=1, day=1)
        end_date = today
        period_label = f"Yearly — {today:%Y}"
    else:
        if start_date and end_date and start_date > end_date:
            start_date, end_date = end_date, start_date
        if start_date and end_date:
            period = "custom"
            period_label = f"{start_date:%B %d, %Y} – {end_date:%B %d, %Y}"
        elif start_date:
            period = "custom"
            period_label = f"From {start_date:%B %d, %Y}"
        elif end_date:
            period = "custom"
            period_label = f"Up to {end_date:%B %d, %Y}"
        else:
            period_label = "All Time"

    records = SalesRecord.objects.select_related("buyer", "flock").all()
    expenses_qs = ExpenseRecord.objects.all()

    if search:
        records = records.filter(
            Q(product_name__icontains=search)
            | Q(buyer__name__icontains=search)
            | Q(product_type__icontains=search)
            | Q(notes__icontains=search)
        )
    if start_date:
        records = records.filter(date_sold__gte=start_date)
        expenses_qs = expenses_qs.filter(expense_date__gte=start_date)
    if end_date:
        records = records.filter(date_sold__lte=end_date)
        expenses_qs = expenses_qs.filter(expense_date__lte=end_date)

    total_sales = records.aggregate(total=Sum("total_amount"))["total"] or Decimal("0.00")
    total_expenses = expenses_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    net_income = total_sales - total_expenses

    query_params = {}
    if search:
        query_params["search"] = search
    if period in ("daily", "monthly", "yearly"):
        query_params["period"] = period
    elif period == "custom":
        if start_date:
            query_params["start_date"] = start_date.isoformat()
        if end_date:
            query_params["end_date"] = end_date.isoformat()
    query_str = urlencode(query_params)

    subtitle_parts = [period_label]
    if search:
        subtitle_parts.append(f'Search: "{search}"')

    return {
        "records": records,
        "total_sales": total_sales,
        "total_expenses": total_expenses,
        "net_income": net_income,
        "search": search,
        "period": period,
        "start_date": start_date.isoformat() if start_date else "",
        "end_date": end_date.isoformat() if end_date else "",
        "start_date_obj": start_date,
        "end_date_obj": end_date,
        "today_iso": today.isoformat(),
        "date_range": period_label,
        "report_subtitle": " · ".join(subtitle_parts),
        "has_filters": bool(search or period or start_date or end_date),
        "query": query_str,
        "print_url": reverse("sales:sales_print") + (f"?{query_str}" if query_str else ""),
        "pdf_url": reverse("sales:sales_export_pdf") + (f"?{query_str}" if query_str else ""),
    }


@admin_or_owner_required
def sales_list(request):
    ctx = _sales_filter_scope(request)
    return render(request, "sales/sales_list.html", ctx)


@admin_or_owner_required
def sales_print(request):
    from reports.views import _farm_context

    scope = _sales_filter_scope(request)
    ctx = {
        **scope,
        **_farm_context(request),
        "report_title": "Sales Records Report",
        "back_url": reverse("sales:sales_list") + (f"?{scope['query']}" if scope["query"] else ""),
        "show_date_filter": False,
    }
    return render(request, "sales/sales_print.html", ctx)


@admin_or_owner_required
def sales_export_pdf(request):
    from reports import pdfs
    from reports.views import _farm_context

    scope = _sales_filter_scope(request)
    today = timezone.localdate()
    ctx = {
        **scope,
        **_farm_context(request),
        "start_date": scope["start_date_obj"] or today,
        "end_date": scope["end_date_obj"] or today,
        "report_title": "Sales Records Report",
    }
    return pdfs.response("sales", ctx)


@admin_or_owner_required
def sales_bulk_delete(request):
    if request.method != "POST":
        return redirect("sales:sales_list")
    raw_ids = request.POST.getlist("selected_ids")
    ids = [int(i) for i in raw_ids if str(i).isdigit()]
    if not ids:
        messages.warning(request, "Select at least one sales record to delete.")
        return redirect("sales:sales_list")
    with transaction.atomic():
        qs = SalesRecord.objects.filter(pk__in=ids)
        count = qs.count()
        qs.delete()
    if count:
        log_activity(
            request.user,
            "delete",
            "SalesRecord",
            0,
            f"Bulk deleted {count} sales record(s)",
            f"Deleted IDs: {ids}",
        )
        messages.success(request, f"Deleted {count} sales record{'s' if count != 1 else ''}.")
    else:
        messages.info(request, "No matching sales records were found.")
    return redirect("sales:sales_list")


@admin_or_owner_required
def sales_detail(request, pk):
    record = get_object_or_404(SalesRecord, pk=pk)
    return render(request, "sales/sales_detail.html", {"record": record})


@admin_or_owner_required
def sales_create(request):
    flocks = FlockBatch.objects.filter(status="active")
    buyers_list = Buyer.objects.filter(is_active=True)
    linked_order = None
    order_id = request.POST.get("order_request") or request.GET.get("order_request")
    if order_id:
        linked_order = OrderRequest.objects.filter(pk=order_id).first()
    if request.method == "POST":
        form = SalesRecordForm(request.POST)
        if form.is_valid():
            record = form.save(commit=False)
            # total_amount is only computed inside save(), so derive it for the gate.
            new_unpaid = record.quantity * record.unit_price - record.amount_paid
            reason = (
                credit_block_reason(record.buyer, new_unpaid)
                if record.payment_status != "paid"
                else None
            )
            stock_reason = sale_stock_block_reason(
                record.product_type, record.quantity, product_name=record.product_name
            )
            if stock_reason:
                form.add_error(None, f"Insufficient stock — {stock_reason}")
            elif reason and not is_elevated(request.user):
                form.add_error(
                    None,
                    f"Credit limit exceeded — {reason} Ask an owner or administrator to record this sale.",
                )
            else:
                converted_here = False
                with transaction.atomic():
                    record.recorded_by = request.user
                    record.save()
                    deduct_for_sale(record, user=request.user)
                    if linked_order and linked_order.can_convert():
                        linked_order.sales_record = record
                        linked_order.status = "converted"
                        linked_order.save()
                        converted_here = True
                if reason and is_elevated(request.user):
                    log_activity(
                        request.user, "update", "SalesRecord", record.pk,
                        record.__str__(), f"Credit limit override: {reason}",
                    )
                if linked_order and converted_here:
                    notify_user(
                        linked_order.buyer.user,
                        "order_request",
                        f"Order {linked_order.request_number} recorded as sold",
                        f"Sale of {record.quantity} {record.product_name} for {record.total_amount} has been recorded.",
                        link=f"/portal/buyer/requests/{linked_order.pk}/",
                        target=f"order_request:{linked_order.pk}",
                    )
                log_activity(request.user, "create", "SalesRecord", record.pk, record.__str__(), "Created sales record")
                messages.success(request, "Sales record created successfully.")
                if is_htmx(request):
                    return HttpResponse(
                        '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                    )
                return redirect("sales:sales_list")
    else:
        initial = {}
        if linked_order:
            initial = {
                "product_type": linked_order.product_type,
                "product_name": linked_order.product_name,
                "quantity": linked_order.quantity,
                "unit_price": linked_order.effective_unit_price,
                "buyer": linked_order.buyer,
                "date_sold": timezone.localdate(),
                "notes": f"From order request {linked_order.request_number}",
            }
        form = SalesRecordForm(initial=initial)
    template = "sales/_form.html" if is_htmx(request) else "sales/sales_form.html"
    return render(
        request,
        template,
        {
            "form": form,
            "flocks": flocks,
            "buyers": buyers_list,
            "order_request_id": linked_order.pk if linked_order else "",
        },
    )


@admin_or_owner_required
def sales_update(request, pk):
    record = get_object_or_404(SalesRecord, pk=pk)
    flocks = FlockBatch.objects.filter(status="active")
    buyers_list = Buyer.objects.filter(is_active=True)
    if request.method == "POST":
        old_total = record.total_amount
        form = SalesRecordForm(request.POST, instance=record)
        if form.is_valid():
            updated = form.save(commit=False)
            new_unpaid = updated.quantity * updated.unit_price - updated.amount_paid
            reason = (
                credit_block_reason(updated.buyer, new_unpaid)
                if updated.payment_status != "paid"
                else None
            )
            if reason:
                form.add_error(None, f"Credit limit exceeded — {reason}")
            else:
                updated.save()
                diff = (
                    f" (₱{old_total:,.2f} → ₱{updated.total_amount:,.2f})"
                    if old_total != updated.total_amount
                    else ""
                )
                log_activity(request.user, "update", "SalesRecord", record.pk, record.__str__(), f"Corrected sales record{diff}")
                messages.success(request, "Sales record updated successfully.")
                if is_htmx(request):
                    return HttpResponse(
                        '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                    )
                return redirect("sales:sales_list")
    else:
        form = SalesRecordForm(instance=record)
    template = "sales/_form.html" if is_htmx(request) else "sales/sales_form.html"
    return render(request, template, {"form": form, "record": record, "flocks": flocks, "buyers": buyers_list})


@admin_or_owner_required
def sales_delete(request, pk):
    record = get_object_or_404(SalesRecord, pk=pk)
    if request.method == "POST":
        log_activity(request.user, "delete", "SalesRecord", record.pk, record.__str__(), f"Deleted sales record (total ₱{record.total_amount:,.2f})")
        record.delete()
        messages.success(request, "Sales record deleted successfully.")
        if is_htmx(request):
            return HttpResponse(
                '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
            )
        return redirect("sales:sales_list")
    template = "sales/_delete.html" if is_htmx(request) else "sales/sales_confirm_delete.html"
    return render(request, template, {"record": record})


@admin_or_owner_required
def product_list(request):
    products = Product.objects.select_related("created_by")
    return render(request, "sales/product_list.html", {"products": products})


@admin_or_owner_required
def product_create(request):
    if request.method == "POST":
        form = ProductForm(request.POST, request.FILES)
        if form.is_valid():
            product = form.save(commit=False)
            product.created_by = request.user
            if not product.static_image:
                product.static_image = product.default_static_path()
            product.save()
            log_activity(
                request.user, "create", "Product", product.pk, product.__str__(),
                "Created product",
            )
            messages.success(
                request,
                f'Product "{product.name}" added.'
                + ("" if product.is_active else " It is inactive, so buyers will not see it."),
            )
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("sales:product_list")
    else:
        form = ProductForm()
    template = "sales/_product_form.html" if is_htmx(request) else "sales/product_form.html"
    return render(request, template, {"form": form})


@admin_or_owner_required
def product_update(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == "POST":
        old_price = product.unit_price
        form = ProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            updated = form.save(commit=False)
            if not updated.static_image:
                updated.static_image = updated.default_static_path()
            updated.save()
            diff = (
                f" (₱{old_price:,.2f} → ₱{updated.unit_price:,.2f})"
                if old_price != updated.unit_price
                else ""
            )
            log_activity(
                request.user, "update", "Product", product.pk, product.__str__(),
                f"Updated product{diff}",
            )
            messages.success(request, f'Product "{product.name}" updated.')
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("sales:product_list")
    else:
        form = ProductForm(instance=product)
    template = "sales/_product_form.html" if is_htmx(request) else "sales/product_form.html"
    return render(request, template, {"form": form, "product": product})


@admin_or_owner_required
def product_toggle(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method != "POST":
        return redirect("sales:product_list")
    product.is_active = not product.is_active
    product.save()
    state = "activated" if product.is_active else "deactivated"
    log_activity(
        request.user, "update", "Product", product.pk, product.__str__(),
        f"Product {state}",
    )
    messages.success(request, f'Product "{product.name}" {state}.')
    if is_htmx(request):
        response = HttpResponse(status=204)
        response["HX-Redirect"] = reverse("sales:product_list")
        return response
    return redirect("sales:product_list")


@admin_or_owner_required
def order_request_queue(request):
    orders = OrderRequest.objects.select_related("buyer")
    status_filter = request.GET.get("status", "")
    if status_filter == "completed":
        orders = orders.filter(status__in=["completed", "converted"])
    elif status_filter:
        orders = orders.filter(status=status_filter)
    open_count = OrderRequest.objects.filter(
        status__in=OrderRequest.OPEN_STATUSES
    ).count()
    return render(
        request,
        "sales/order_request_queue.html",
        {
            "orders": orders,
            "open_count": open_count,
            "status_filter": status_filter,
            "statuses": OrderRequest.QUEUE_FILTER_STATUSES,
        },
    )


@admin_or_owner_required
def order_request_create_internal(request):
    """Staff records a phone/walk-in order on behalf of a buyer — enters at Approved."""
    if request.method == "POST":
        form = OrderRequestOnBehalfForm(request.POST)
        if form.is_valid():
            order = form.save(commit=False)
            order.source = "staff"
            order.status = "approved"
            order.created_by = request.user
            order.save()
            log_activity(request.user, "create", "OrderRequest", order.pk, order.request_number, "Created on behalf of buyer")
            messages.success(request, f"Order {order.request_number} recorded as Approved.")
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("sales:order_request_queue")
    else:
        form = OrderRequestOnBehalfForm()
    template = "sales/_onbehalf_form.html" if is_htmx(request) else "sales/order_request_onbehalf.html"
    return render(request, template, {"form": form})


@admin_or_owner_required
def order_request_review(request, pk):
    order = get_object_or_404(OrderRequest.objects.select_related("buyer"), pk=pk)
    if request.method == "GET" and is_htmx(request) and request.GET.get("form") in ("quote", "requote", "reject"):
        modal_form = request.GET.get("form")
        allowed = {
            "quote": order.can_quote(),
            "requote": order.can_requote(),
            "reject": order.status in OrderRequest.OPEN_STATUSES,
        }[modal_form]
        if not allowed:
            return redirect("sales:order_request_review", pk=order.pk)
        return render(
            request,
            "sales/_review_modal.html",
            {"order": order, "modal_form": modal_form, "form": OrderRequestQuoteForm(instance=order)},
        )
    if request.method == "POST":
        action = request.POST.get("action")
        next_url = request.POST.get("next") or ""
        redirect_target = next_url if next_url.startswith("/") else reverse("sales:order_request_review", args=[order.pk])

        if action in ("approve", "process", "out_for_delivery", "deliver"):
            try:
                _, msg = advance_order(
                    order,
                    action,
                    request.user,
                    note=request.POST.get("staff_note", "").strip() or None,
                )
                messages.success(request, msg)
            except WorkflowError as exc:
                messages.error(request, str(exc))
            return redirect(redirect_target)
        elif action == "complete" and order.status in ("delivered", "accepted", "approved"):
            try:
                complete_order(order, request.user)
                messages.success(request, f"Order {order.request_number} marked Completed.")
            except WorkflowError as exc:
                messages.error(request, str(exc))
            return redirect(redirect_target)
        elif action in ("quote", "requote") and (
            (action == "quote" and order.can_quote()) or (action == "requote" and order.can_requote())
        ):
            form = OrderRequestQuoteForm(request.POST, instance=order)
            if form.is_valid():
                order = form.save(commit=False)
                order.status = "quoted"
                order.save()
                notify_user(
                    order.buyer.user,
                    "order_request",
                    f"Quote ready for {order.request_number}",
                    f"The farm quoted {order.quoted_unit_price} per unit. Review and accept or decline in your portal.",
                    link=f"/portal/buyer/requests/{order.pk}/",
                    target=f"order_request:{order.pk}",
                )
                messages.success(request, f"Quote sent to {order.buyer.name}.")
                if is_htmx(request):
                    return HttpResponse(
                        '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                    )
                return redirect("sales:order_request_queue")
            if is_htmx(request):
                return render(
                    request,
                    "sales/_review_modal.html",
                    {"order": order, "modal_form": action, "form": form},
                )
        elif action == "start_review" and order.can_quote():
            order.status = "under_review"
            order.save()
            messages.success(request, "Request marked as under review.")
            return redirect("sales:order_request_review", pk=order.pk)
        elif action == "reject":
            order.status = "rejected"
            order.staff_note = request.POST.get("staff_note", "").strip() or order.staff_note
            order.save()
            notify_user(
                order.buyer.user,
                "order_request",
                f"Request {order.request_number} declined",
                order.staff_note or "The farm could not fulfil this request.",
                link=f"/portal/buyer/requests/{order.pk}/",
                target=f"order_request:{order.pk}",
            )
            messages.success(request, "Request rejected.")
            if is_htmx(request):
                return HttpResponse(
                    '<script>document.getElementById("modal-overlay").remove();window.location.reload()</script>'
                )
            return redirect("sales:order_request_queue")
        else:
            form = OrderRequestQuoteForm(instance=order)
    else:
        form = OrderRequestQuoteForm(instance=order)
    return render(
        request, "sales/order_request_review.html", {"order": order, "form": form}
    )


@admin_or_owner_required
def order_request_receipt_print(request, pk):
    """Admin-only printable Delivery Verification Receipt for delivered/completed orders."""
    from reports.views import _farm_context

    order = get_object_or_404(
        OrderRequest.objects.select_related("buyer", "sales_record"), pk=pk
    )
    if order.status not in ("delivered", "completed", "converted"):
        messages.error(
            request,
            "Delivery receipt can only be printed once an order is Delivered or Completed.",
        )
        return redirect("sales:order_request_review", pk=order.pk)

    unit_price = (
        order.sales_record.unit_price
        if order.sales_record_id
        else (order.effective_unit_price or Decimal("0.00"))
    )
    total_amount = (
        order.sales_record.total_amount
        if order.sales_record_id
        else (order.quantity * unit_price)
    )
    ctx = {
        **_farm_context(request),
        "order": order,
        "unit_price": unit_price,
        "total_amount": total_amount,
        "report_title": "Delivery Verification Receipt",
        "report_subtitle": f"Official proof of product delivery for order {order.request_number}",
        "date_range": f"{(order.sales_record.date_sold if order.sales_record_id else timezone.localdate()):%B %d, %Y}",
        "back_url": reverse("sales:order_request_review", args=[order.pk]),
        "show_date_filter": False,
    }
    return render(request, "sales/order_request_receipt_print.html", ctx)


@admin_or_owner_required
def order_request_convert(request, pk):
    """Explicit conversion of an accepted request into a SalesRecord, with credit + price gates."""
    order = get_object_or_404(OrderRequest.objects.select_related("buyer"), pk=pk)
    if not order.can_convert():
        messages.error(request, "This request is not ready to be converted.")
        return redirect("sales:order_request_review", pk=order.pk)

    flocks = FlockBatch.objects.filter(status="active")
    buyers_list = Buyer.objects.filter(is_active=True)
    elevated = is_elevated(request.user)

    if request.method == "POST":
        form = SalesRecordForm(request.POST)
        if form.is_valid():
            record = form.save(commit=False)
            if (
                not elevated
                and order.effective_unit_price is not None
                and record.unit_price != order.effective_unit_price
            ):
                form.add_error(
                    "unit_price",
                    "Only an owner or administrator may change the accepted quote price.",
                )
            else:
                new_unpaid = record.quantity * record.unit_price - record.amount_paid
                reason = (
                    credit_block_reason(record.buyer, new_unpaid)
                    if record.payment_status != "paid"
                    else None
                )
                if reason and not elevated:
                    form.add_error(
                        None,
                        f"Credit limit exceeded — {reason} Record as paid, take a partial payment, or ask an owner/administrator to override.",
                    )
                else:
                    stock_reason = sale_stock_block_reason(
                record.product_type, record.quantity, product_name=record.product_name
            )
                    if stock_reason:
                        form.add_error(None, f"Insufficient stock — {stock_reason}")
                    else:
                        with transaction.atomic():
                            record.recorded_by = request.user
                            record.save()
                            order.sales_record = record
                            order.status = "converted"
                            order.save()
                            deduct_for_sale(record, user=request.user)
                        if reason and elevated:
                            log_activity(
                                request.user, "update", "OrderRequest", order.pk,
                                order.request_number, f"Credit limit override at conversion: {reason}",
                            )
                        log_activity(request.user, "create", "SalesRecord", record.pk, record.__str__(), f"Converted from {order.request_number}")
                        notify_user(
                            order.buyer.user,
                            "order_request",
                            f"Order {order.request_number} recorded as sold",
                            f"Sale of {record.quantity} {record.product_name} for {record.total_amount} has been recorded.",
                            link=f"/portal/buyer/requests/{order.pk}/",
                            target=f"order_request:{order.pk}",
                        )
                        messages.success(request, f"{order.request_number} converted to a sale.")
                        return redirect("sales:order_request_queue")
    else:
        form = SalesRecordForm(
            initial={
                "product_type": order.product_type,
                "product_name": order.product_name,
                "quantity": order.quantity,
                "unit_price": order.effective_unit_price or Decimal("0.00"),
                "buyer": order.buyer,
                "date_sold": timezone.localdate(),
                "notes": f"From order request {order.request_number}",
            }
        )
    return render(
        request,
        "sales/order_request_convert.html",
        {
            "form": form,
            "order": order,
            "flocks": flocks,
            "buyers": buyers_list,
            "elevated": elevated,
            "credit_limit": order.buyer.credit_limit,
            "outstanding": order.buyer.outstanding_balance,
        },
    )
