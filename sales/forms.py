from django import forms

from buyers.models import Buyer, OrderRequest
from .models import Product, SalesRecord


class SalesRecordForm(forms.ModelForm):
    class Meta:
        model = SalesRecord
        fields = [
            "product_type",
            "flock",
            "buyer",
            "product_name",
            "quantity",
            "unit_price",
            "date_sold",
            "payment_status",
            "amount_paid",
            "notes",
        ]
        widgets = {
            "product_type": forms.Select(attrs={"class": "form-input"}),
            "flock": forms.Select(attrs={"class": "form-input"}),
            "buyer": forms.Select(attrs={"class": "form-input"}),
            "product_name": forms.TextInput(attrs={"class": "form-input"}),
            "quantity": forms.NumberInput(attrs={"class": "form-input"}),
            "unit_price": forms.NumberInput(attrs={"class": "form-input", "step": "0.01"}),
            "date_sold": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "payment_status": forms.Select(attrs={"class": "form-input"}),
            "amount_paid": forms.NumberInput(attrs={"class": "form-input", "step": "0.01"}),
            "notes": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
        }


class ProductForm(forms.ModelForm):
    unit_label = forms.ChoiceField(
        choices=Product.UNIT_LABEL_CHOICES,
        widget=forms.Select(attrs={"class": "form-input"}),
        help_text="Select the measurement unit (e.g. Tray, Dozen, Piece, Kg, Head, Sack).",
    )

    class Meta:
        model = Product
        fields = ["name", "product_type", "egg_size", "unit_label", "unit_price", "image", "is_active"]
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "form-input", "placeholder": "e.g. Fresh Farm Eggs"}
            ),
            "product_type": forms.Select(attrs={"class": "form-input"}),
            "egg_size": forms.Select(attrs={"class": "form-input"}),
            "unit_price": forms.NumberInput(
                attrs={"class": "form-input", "step": "0.01", "min": "0"}
            ),
            "image": forms.ClearableFileInput(
                attrs={
                    "class": "block w-full text-sm text-gray-600 dark:text-gray-300 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-sm file:font-semibold file:bg-emerald-50 file:text-emerald-700 hover:file:bg-emerald-100 cursor-pointer",
                    "accept": "image/*",
                }
            ),
            "is_active": forms.CheckboxInput(
                attrs={
                    "class": "h-4 w-4 rounded border-gray-300 text-green-700 focus:ring-green-600"
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current_unit = getattr(self.instance, "unit_label", None)
        choices = list(Product.UNIT_LABEL_CHOICES)
        if current_unit and all(c[0] != current_unit for c in choices):
            choices.append((current_unit, current_unit))
        self.fields["unit_label"].choices = choices
        self.fields["egg_size"].required = False

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("name") or "").strip()
        product_type = cleaned.get("product_type")
        egg_size = (cleaned.get("egg_size") or "").strip()

        if product_type != "eggs":
            cleaned["egg_size"] = ""
            egg_size = ""

        if name:
            cleaned["name"] = name
            same_name = Product.objects.filter(name__iexact=name)
            if self.instance.pk:
                same_name = same_name.exclude(pk=self.instance.pk)

            if same_name.exists():
                if product_type == "eggs":
                    if not egg_size:
                        self.add_error(
                            "egg_size",
                            "A product with this name already exists. Select a distinct egg size.",
                        )
                    elif same_name.filter(egg_size=egg_size).exists():
                        size_label = dict(Product.EGG_SIZE_CHOICES).get(egg_size, egg_size)
                        self.add_error(
                            "name",
                            f"A product named '{name}' with size '{size_label}' already exists.",
                        )
                else:
                    self.add_error("name", "A product with this name already exists.")
        return cleaned

    def clean_unit_price(self):
        price = self.cleaned_data["unit_price"]
        if price is None or price <= 0:
            raise forms.ValidationError("Unit price must be greater than zero.")
        return price


class OrderRequestQuoteForm(forms.ModelForm):
    class Meta:
        model = OrderRequest
        fields = ["quoted_unit_price", "staff_note"]
        widgets = {
            "quoted_unit_price": forms.NumberInput(
                attrs={"class": "form-input", "step": "0.01", "min": 0}
            ),
            "staff_note": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quoted_unit_price"].required = False
        self.fields["staff_note"].required = False


class OrderRequestOnBehalfForm(forms.ModelForm):
    """Staff-created request for phone/walk-in buyers; enters the funnel at accepted."""

    class Meta:
        model = OrderRequest
        fields = [
            "buyer", "product_type", "product_name", "quantity",
            "requested_unit_price", "requested_date", "staff_note",
        ]
        widgets = {
            "buyer": forms.Select(attrs={"class": "form-input"}),
            "product_type": forms.Select(attrs={"class": "form-input"}),
            "product_name": forms.TextInput(attrs={"class": "form-input"}),
            "quantity": forms.NumberInput(attrs={"class": "form-input", "min": 0, "step": "0.01"}),
            "requested_unit_price": forms.NumberInput(attrs={"class": "form-input", "step": "0.01", "min": 0}),
            "requested_date": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "staff_note": forms.Textarea(attrs={"class": "form-input", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["buyer"].queryset = Buyer.objects.filter(is_active=True)
        self.fields["requested_unit_price"].required = False
        self.fields["staff_note"].required = False
