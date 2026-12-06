import hmac

from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import transaction

from .models import Company, Milestone, Placement, User
from .services import placement_milestones
from .validators import validate_pdf_upload


def _style(form):
    for field in form.fields.values():
        w = field.widget
        if isinstance(w, forms.RadioSelect):
            continue
        w.attrs.setdefault("class", "form-select" if isinstance(w, forms.Select) else "form-control")


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update({"autofocus": True, "autocomplete": "username", "placeholder": "Username"})
        self.fields["password"].widget.attrs.update({"autocomplete": "current-password", "placeholder": "Password"})
        _style(self)


class SignupForm(forms.Form):
    role = forms.ChoiceField(choices=[(role.value, role.label) for role in (User.Role.STUDENT, User.Role.ADVISOR)], initial=User.Role.STUDENT, widget=forms.RadioSelect)
    first_name = forms.CharField(max_length=60)
    last_name = forms.CharField(max_length=60)
    username = forms.CharField(
        min_length=4, max_length=30,
        validators=[RegexValidator(r"^[\w.-]+$", "Use letters, numbers, dots, dashes or underscores only.")],
    )
    email = forms.EmailField(max_length=254)
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    # advisor-only
    invite_code = forms.CharField(required=False, max_length=64, label="Advisor invite code")
    # student-only
    company_name = forms.CharField(required=False, max_length=150, label="Host company")
    advisor = forms.ModelChoiceField(queryset=User.objects.none(), required=False, empty_label="Select your advisor")
    required_hours = forms.IntegerField(required=False, min_value=1, max_value=2000, initial=480, label="Required OJT hours")
    start_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "advisor" in self.fields:
            advisors = User.objects.filter(role=User.Role.ADVISOR, is_active=True).order_by("last_name", "first_name")
            self.fields["advisor"].queryset = advisors
            self.fields["advisor"].label_from_instance = lambda advisor: advisor.display_name
        _style(self)

    def clean_username(self):
        value = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=value).exists():
            raise ValidationError("That username is already taken.")
        return value

    def clean_email(self):
        value = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=value).exists():
            raise ValidationError("An account with this email already exists.")
        return value

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2:
            if p1 != p2:
                self.add_error("password2", "Passwords do not match.")
            else:
                try:
                    validate_password(p1, user=User(username=data.get("username", ""), email=data.get("email", ""),
                                                    first_name=data.get("first_name", ""), last_name=data.get("last_name", "")))
                except ValidationError as exc:
                    self.add_error("password1", exc)

        role = data.get("role")
        if role == User.Role.ADVISOR:
            expected = settings.ADVISOR_INVITE_CODE
            given = data.get("invite_code", "")
            if not expected:
                self.add_error("invite_code", "Advisor self-registration is disabled. Ask an administrator.")
            elif not hmac.compare_digest(expected.encode(), given.encode()):
                self.add_error("invite_code", "Invalid advisor invite code.")
        elif role == User.Role.STUDENT:
            for name in ("company_name", "advisor", "required_hours", "start_date", "end_date"):
                if not data.get(name):
                    self.add_error(name, "This field is required for student trainees.")
            s, e = data.get("start_date"), data.get("end_date")
            if s and e and e <= s:
                self.add_error("end_date", "End date must be after the start date.")
        return data

    @transaction.atomic
    def save(self):
        d = self.cleaned_data
        user = User.objects.create_user(
            username=d["username"], email=d["email"], password=d["password1"],   # hashed with PBKDF2 + salt
            first_name=d["first_name"].strip(), last_name=d["last_name"].strip(), role=d["role"],
        )
        if d["role"] == User.Role.STUDENT:
            name = d["company_name"].strip()
            company = Company.objects.filter(name__iexact=name).first() or Company.objects.create(name=name)
            Placement.objects.create(
                student=user, advisor=d["advisor"], company=company,
                required_hours=d["required_hours"], start_date=d["start_date"], end_date=d["end_date"],
            )
        return user


# ----------------------------------------------------------------- API payload validation
class ClockOutForm(forms.Form):
    tasks = forms.CharField(min_length=10, max_length=2000, strip=True,
                            error_messages={"min_length": "Please describe your tasks (at least 10 characters).",
                                            "required": "Please describe your tasks for the day."})


class ReviewForm(forms.Form):
    action = forms.ChoiceField(choices=[("approve", "approve"), ("reject", "reject")])
    remarks = forms.CharField(required=False, max_length=500, strip=True)

    def clean(self):
        data = super().clean()
        if data.get("action") == "reject" and not data.get("remarks"):
            self.add_error("remarks", "Please give a reason when rejecting a log.")
        return data


class GradeForm(forms.Form):
    score = forms.IntegerField(min_value=0)
    feedback = forms.CharField(required=False, max_length=1000, strip=True)

    def __init__(self, *args, max_score=100, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_score = max_score

    def clean_score(self):
        score = self.cleaned_data["score"]
        if score > self.max_score:
            raise ValidationError(f"Score cannot exceed {self.max_score}.")
        return score


class MilestoneForm(forms.ModelForm):
    class Meta:
        model = Milestone
        fields = ["title", "description", "week_number", "due_date", "max_score"]

    def __init__(self, *args, advisor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.advisor = advisor

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if Milestone.objects.filter(advisor=self.advisor, title__iexact=title).exists():
            raise ValidationError("You already have a milestone with this title.")
        return title


class SubmissionForm(forms.Form):
    milestone_id = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    file = forms.FileField(validators=[validate_pdf_upload])

    def __init__(self, *args, placement=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.placement = placement
        self.milestone = None

    def clean_milestone_id(self):
        mid = self.cleaned_data["milestone_id"]
        self.milestone = placement_milestones(self.placement).filter(pk=mid).first()
        if not self.milestone:
            raise ValidationError("This milestone is not assigned to your placement.")
        return mid
