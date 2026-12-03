from django import forms
from django.utils import timezone

from .models import FlockBatch, FlockCategory


class FlockCategoryForm(forms.ModelForm):
    class Meta:
        model = FlockCategory
        fields = ["name", "description"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-input", "placeholder": "e.g. Layer, Broiler, Native"}),
            "description": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
        }


class FlockBatchForm(forms.ModelForm):
    breed = forms.ChoiceField(
        choices=[("", "— Select Breed —")] + FlockBatch.BREED_CHOICES,
        widget=forms.Select(attrs={"class": "form-input"}),
    )

    class Meta:
        model = FlockBatch
        fields = [
            "batch_number",
            "category",
            "breed",
            "feed_item",
            "quantity",
            "age_days",
            "source",
            "date_acquired",
            "growing_stage",
            "status",
            "notes",
        ]
        widgets = {
            "batch_number": forms.TextInput(attrs={"class": "form-input"}),
            "category": forms.Select(attrs={"class": "form-input"}),
            "feed_item": forms.Select(attrs={"class": "form-input"}),
            "quantity": forms.NumberInput(attrs={"class": "form-input"}),
            "age_days": forms.NumberInput(attrs={"class": "form-input"}),
            "source": forms.TextInput(attrs={"class": "form-input"}),
            "date_acquired": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "growing_stage": forms.Select(attrs={"class": "form-input"}),
            "status": forms.Select(attrs={"class": "form-input"}),
            "notes": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = getattr(self.instance, "breed", None)
        choices = [("", "— Select Breed —")] + list(FlockBatch.BREED_CHOICES)
        if current and all(c[0] != current for c in choices):
            choices.append((current, current))
        self.fields["breed"].choices = choices
        self.fields["date_acquired"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_date_acquired(self):
        acquired = self.cleaned_data.get("date_acquired")
        if acquired and acquired > timezone.localdate():
            raise forms.ValidationError("Date acquired cannot be in the future. Choose today or a past date.")
        return acquired
