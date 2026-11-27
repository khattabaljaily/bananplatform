from django import forms
from django.utils import translation
from django.utils.translation import gettext_lazy as _
from enjaz_operators import countries
from django.contrib.auth import get_user_model

User = get_user_model()


class LoginForm(forms.Form):
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': _('Email address'),
            'autofocus': True,
            'autocomplete': 'email',
        })
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': _('Password'),
            'autocomplete': 'current-password',
        })
    )


class RegisterForm(forms.Form):
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': _('Email address'),
            'autofocus': True,
            'autocomplete': 'email',
        })
    )
    password = forms.CharField(
        min_length=8,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': _('Password (min 8 characters)'),
            'autocomplete': 'new-password',
        })
    )
    password_confirm = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': _('Confirm password'),
            'autocomplete': 'new-password',
        })
    )
    # The company that serves the user (its operator), its terms and its payments follow the country (enjaz-operators).
    country = forms.ChoiceField(widget=forms.Select(attrs={'class': 'form-select', 'autocomplete': 'country'}))
    accept_terms = forms.BooleanField(
        required=True,
        error_messages={'required': _('Please accept the Terms of Service and Privacy Policy to create an account.')},
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, operator=None, **kwargs):
        super().__init__(*args, **kwargs)
        choices = countries.choices(translation.get_language())
        allowed = operator.signup_countries if operator is not None else []
        if allowed:                                   # an operator's own edition takes only its countries (Banan: the Gulf)
            choices = [(code, name) for code, name in choices if code in allowed]
            if operator.country in allowed:
                self.fields['country'].initial = operator.country
            # An edition limited to some countries asks for a written declaration of residence there (terms: "Your account")
            self.fields['confirm_residency'] = forms.BooleanField(
                required=True, widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
                error_messages={'required': _('You must confirm that you live in Qatar to use this service.')})
        self.fields['country'].choices = ([('', _('Choose…'))] if not allowed else []) + choices

    def clean_email(self):
        email = self.cleaned_data['email'].lower().strip()
        if User.objects.filter(email=email).exists() or User.objects.filter(username=email).exists():
            raise forms.ValidationError('This email address is already registered.')
        return email

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get('password')
        p2 = cleaned_data.get('password_confirm')
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError('Passwords do not match.')
        return cleaned_data
