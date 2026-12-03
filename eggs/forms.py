from django import forms
from django.utils import timezone

from .models import EggProduction


class EggProductionForm(forms.ModelForm):
    class Meta:
        model = EggProduction
        fields = [
            "flock",
            "production_date",
            "small_eggs",
            "medium_eggs",
            "large_eggs",
            "extra_large_eggs",
            "jumbo_eggs",
            "good_eggs",
            "cracked_eggs",
            "rejected_eggs",
            "remarks",
        ]
        widgets = {
            "flock": forms.Select(attrs={"class": "form-input"}),
            "production_date": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "small_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "medium_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "large_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "extra_large_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "jumbo_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "good_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "cracked_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "rejected_eggs": forms.NumberInput(attrs={"class": "form-input", "min": "0"}),
            "remarks": forms.Textarea(attrs={"class": "form-input", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["production_date"].widget.attrs["max"] = timezone.localdate().isoformat()
        for _, _, field_name in EggProduction.SIZE_FIELDS:
            self.fields[field_name].required = False
        self.fields["good_eggs"].required = False
        self.fields["cracked_eggs"].required = False
        self.fields["rejected_eggs"].required = False

    def clean_production_date(self):
        production_date = self.cleaned_data.get("production_date")
        if production_date and production_date > timezone.localdate():
            raise forms.ValidationError("Harvest date cannot be in the future. Choose today or a past date.")
        return production_date

    def clean(self):
        cleaned = super().clean()
        sized_sum = 0
        for _, _, field_name in EggProduction.SIZE_FIELDS:
            val = cleaned.get(field_name) or 0
            cleaned[field_name] = val
            sized_sum += val
        if sized_sum > 0:
            cleaned["good_eggs"] = sized_sum
        else:
            cleaned["good_eggs"] = cleaned.get("good_eggs") or 0
        cleaned["cracked_eggs"] = cleaned.get("cracked_eggs") or 0
        cleaned["rejected_eggs"] = cleaned.get("rejected_eggs") or 0
        if cleaned["good_eggs"] + cleaned["cracked_eggs"] + cleaned["rejected_eggs"] == 0:
            raise forms.ValidationError("Enter at least one harvested egg count by size or quality.")
        return cleaned
