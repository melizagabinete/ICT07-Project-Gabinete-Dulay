from datetime import timedelta

from django import forms
from django.utils import timezone

from .forms import ClockOutForm, SignupForm, _style
from .models import Placement, SupervisorReview


def date_time_input():
    return forms.DateTimeInput(attrs={"type": "datetime-local", "step": "1"}, format="%Y-%m-%dT%H:%M:%S")


class CorrectionForm(ClockOutForm):
    version = forms.CharField(widget=forms.HiddenInput)
    proposed_in = forms.DateTimeField(label="Correct clock-in", widget=date_time_input())
    proposed_out = forms.DateTimeField(label="Correct clock-out", widget=date_time_input())
    reason = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, log, **kwargs):
        self.log = log
        super().__init__(*args, **kwargs)
        self.fields["tasks"].widget = forms.Textarea(attrs={"rows": 3, "maxlength": 2000, "minlength": 10})
        self.order_fields(["proposed_in", "proposed_out", "tasks", "reason", "version"])
        _style(self)

    def clean(self):
        data = super().clean()
        start, end = data.get("proposed_in"), data.get("proposed_out")
        if start == self.log.clock_in.replace(microsecond=0):
            data["proposed_in"] = start = self.log.clock_in
        if self.log.clock_out and end == self.log.clock_out.replace(microsecond=0):
            data["proposed_out"] = end = self.log.clock_out
        if start and timezone.localdate(start) != self.log.log_date:
            self.add_error("proposed_in", "Use the original attendance date for clock-in.")
        if start and end and not timedelta(0) < end - start <= timedelta(hours=24):
            self.add_error("proposed_out", "Clock-out must be after clock-in and within 24 hours.")
        if end and end > timezone.now():
            self.add_error("proposed_out", "Clock-out cannot be in the future.")
        if start and end and self.log.clock_out:
            if (start, end) == (self.log.clock_in, self.log.clock_out):
                self.add_error("proposed_out", "Change at least one attendance time.")
        return data


class PlacementApprovalForm(forms.ModelForm):
    class Meta:
        model = Placement
        fields = ["required_hours", "start_date", "end_date"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if start and end and end <= start:
            self.add_error("end_date", "End date must be after the start date.")
        return data


class InvitationForm(forms.Form):
    email = forms.EmailField(label="Supervisor work email", widget=forms.EmailInput(attrs={"class": "form-control"}))


class SupervisorSignupForm(SignupForm):
    role = email = invite_code = company_name = advisor = required_hours = start_date = end_date = None


class SupervisorReviewForm(forms.ModelForm):
    version = forms.CharField(widget=forms.HiddenInput)

    class Meta:
        model = SupervisorReview
        fields = ["recommendation", "note"]
        widgets = {"note": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)
