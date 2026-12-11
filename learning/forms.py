from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User

from .i18n import translate


class SignupForm(UserCreationForm):
    first_name = forms.CharField(max_length=150, required=True)
    email = forms.EmailField(required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = translate("Username")
        self.fields["first_name"].label = translate("Display name")
        self.fields["email"].label = translate("Email address")
        self.fields["password1"].label = translate("Password")
        self.fields["password2"].label = translate("Confirm password")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["first_name"].strip()
        user.email = self.cleaned_data.get("email", "").strip()
        if commit:
            user.save()
        return user


class LearningLoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = translate("Username")
        self.fields["password"].label = translate("Password")