from django import forms
from django.utils import timezone

from .models import DeathRecord


class DeathRecordForm(forms.ModelForm):
    class Meta:
        model = DeathRecord
        fields = [
            "flock",
            "date_recorded",
            "quantity",
            "cause_of_death",
            "symptoms",
            "action_taken",
            "remarks",
        ]
        widgets = {
            "flock": forms.Select(attrs={"class": "form-input"}),
            "date_recorded": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "quantity": forms.NumberInput(attrs={"class": "form-input"}),
            "cause_of_death": forms.TextInput(attrs={"class": "form-input"}),
            "symptoms": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
            "action_taken": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
            "remarks": forms.Textarea(attrs={"class": "form-input", "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date_recorded"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_date_recorded(self):
        date_recorded = self.cleaned_data.get("date_recorded")
        if date_recorded and date_recorded > timezone.localdate():
            raise forms.ValidationError("Date recorded cannot be in the future. Choose today or a past date.")
        return date_recorded
