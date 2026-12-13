from django import forms

from .models import Buyer, OrderRequest


class BuyerForm(forms.ModelForm):
    class Meta:
        model = Buyer
        fields = [
            "name",
            "contact_person",
            "phone",
            "email",
            "address",
            "buyer_type",
            "notes",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-input"}),
            "contact_person": forms.TextInput(attrs={"class": "form-input"}),
            "phone": forms.TextInput(attrs={"class": "form-input"}),
            "email": forms.EmailInput(attrs={"class": "form-input"}),
            "address": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
            "buyer_type": forms.Select(attrs={"class": "form-input"}),
            "notes": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }


class OrderRequestForm(forms.ModelForm):
    product = forms.ModelChoiceField(queryset=None, widget=forms.Select(attrs={"class": "form-input"}))

    class Meta:
        model = OrderRequest
        fields = ["product", "quantity"]
        widgets = {"quantity": forms.NumberInput(attrs={"class": "form-input", "min": "0.01", "step": "0.01"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.db.models import Q
        from sales.models import Product

        in_stock_qs = (
            Product.objects.filter(is_active=True)
            .filter(Q(inventory_item__isnull=True) | Q(inventory_item__quantity__gt=0))
            .select_related("inventory_item", "flock")
        )
        self.fields["product"].queryset = in_stock_qs

        def _label(p):
            inv = getattr(p, "inventory_item", None)
            if inv is not None:
                qty_str = f"{int(inv.quantity)}" if inv.quantity == int(inv.quantity) else f"{inv.quantity:.2f}"
                return f"{p.display_name()} — ₱{p.unit_price:,.2f} / {p.unit_label} ({qty_str} in stock)"
            return f"{p.display_name()} — ₱{p.unit_price:,.2f} / {p.unit_label}"

        self.fields["product"].label_from_instance = _label
        if in_stock_qs.exists():
            self.fields["product"].help_text = "Only in-stock farm products can be ordered."
        else:
            self.fields["product"].help_text = "No products are currently in stock. Out-of-stock items cannot be ordered."

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity <= 0:
            raise forms.ValidationError("Enter a positive quantity.")
        return quantity

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        quantity = cleaned.get("quantity")
        if product is not None:
            from inventory.services import product_stock_block_reason

            reason = product_stock_block_reason(product, quantity=quantity)
            if reason:
                self.add_error("quantity" if quantity else "product", reason)
        return cleaned

    def save(self, commit=True):
        product = self.cleaned_data["product"]
        self.instance.product_type = product.product_type
        self.instance.product_name = product.display_name()
        self.instance.requested_unit_price = product.unit_price
        return super().save(commit=commit)


class BuyerProfileForm(forms.ModelForm):
    class Meta:
        model = Buyer
        fields = [
            "name",
            "contact_person",
            "phone",
            "email",
            "address",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-input"}),
            "contact_person": forms.TextInput(attrs={"class": "form-input"}),
            "phone": forms.TextInput(attrs={"class": "form-input"}),
            "email": forms.EmailInput(attrs={"class": "form-input"}),
            "address": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
        }
