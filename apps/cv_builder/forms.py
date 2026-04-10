from django import forms
from django.utils.translation import gettext_lazy as _, get_language
from .models import (
    Resume, PersonalInfo, WorkExperience, Education,
    Skill, Certification, Language, Project, SocialLink
)


class ResumeCreateForm(forms.ModelForm):
    class Meta:
        model  = Resume
        fields = ['title', 'target_job_title', 'language']
        widgets = {
            'title':            forms.TextInput(attrs={'placeholder': _('e.g. Software Engineer - Google 2025'), 'class': 'form-control'}),
            'target_job_title': forms.TextInput(attrs={'placeholder': _('e.g. Senior Software Engineer'), 'class': 'form-control'}),
            'language':         forms.Select(attrs={'class': 'form-select'}),
        }


class ResumeSettingsForm(forms.ModelForm):
    class Meta:
        model  = Resume
        fields = ['title', 'target_job_title', 'language', 'template', 'status', 'is_public']
        widgets = {
            'title':            forms.TextInput(attrs={'class': 'form-control'}),
            'target_job_title': forms.TextInput(attrs={'class': 'form-control'}),
            'language':         forms.Select(attrs={'class': 'form-select'}),
            'template':         forms.Select(attrs={'class': 'form-select'}),
            'status':           forms.Select(attrs={'class': 'form-select'}),
            'is_public':        forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class PersonalInfoForm(forms.ModelForm):
    class Meta:
        model  = PersonalInfo
        fields = ['full_name', 'headline', 'summary', 'email', 'phone', 'location', 'website', 'photo']
        labels = {
            'full_name': _('Full Name'),
            'headline': _('Professional Headline'),
            'summary': _('Professional Summary'),
            'email': _('Email'),
            'phone': _('Phone'),
            'location': _('Location'),
            'website': _('Website / Portfolio'),
            'photo': _('Photo'),
        }
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('John Doe')}),
            'headline':  forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Senior Software Engineer')}),
            'summary':   forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': _('Professional summary...')}),
            'email':     forms.EmailInput(attrs={'class': 'form-control'}),
            'phone':     forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('+249123456789'), 'dir': 'ltr'}),
            'location':  forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('City, Country')}),
            'website':   forms.URLInput(attrs={'class': 'form-control', 'placeholder': _('https://yoursite.com')}),
            'photo':     forms.FileInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        align = 'text-end' if (get_language() or '').startswith('ar') else 'text-start'
        self.fields['phone'].widget.attrs['class'] = f'form-control {align}'


class WorkExperienceForm(forms.ModelForm):
    class Meta:
        model  = WorkExperience
        fields = ['company', 'position', 'location', 'start_date', 'end_date', 'is_current', 'description']
        widgets = {
            'company':    forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Company name')}),
            'position':   forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Job title')}),
            'location':   forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('City, Country')}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'end_date':   forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'is_current': forms.CheckboxInput(attrs={'class': 'form-check-input', 'id': 'id_is_current'}),
            'description':forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': _('Describe your responsibilities and achievements...')}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['start_date'].input_formats = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].input_formats   = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].required = False
        align = 'text-end' if (get_language() or '').startswith('ar') else 'text-start'
        for f in ('start_date', 'end_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class EducationForm(forms.ModelForm):
    class Meta:
        model  = Education
        fields = ['institution', 'degree', 'field', 'start_date', 'end_date', 'grade', 'description']
        widgets = {
            'institution': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('University name')}),
            'degree':      forms.TextInput(attrs={'class': 'form-control', 'placeholder': _("e.g. Bachelor's")}),
            'field':       forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Computer Science')}),
            'start_date':  forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'end_date':    forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'grade':       forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 3.8/4.0')}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['start_date'].input_formats = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].input_formats   = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].required = False
        align = 'text-end' if (get_language() or '').startswith('ar') else 'text-start'
        for f in ('start_date', 'end_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class SkillForm(forms.ModelForm):
    class Meta:
        model  = Skill
        fields = ['name', 'category', 'level']
        widgets = {
            'name':     forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Skill name')}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'level':    forms.Select(attrs={'class': 'form-select'}),
        }


class CertificationForm(forms.ModelForm):
    class Meta:
        model  = Certification
        fields = ['name', 'issuer', 'issue_date', 'expiry_date', 'credential_url']
        widgets = {
            'name':           forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Certification name')}),
            'issuer':         forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Issuing organization')}),
            'issue_date':     forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'expiry_date':    forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'credential_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': _('https://...')}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['issue_date'].input_formats  = ['%Y-%m', '%Y-%m-%d']
        self.fields['expiry_date'].input_formats = ['%Y-%m', '%Y-%m-%d']
        self.fields['expiry_date'].required = False
        align = 'text-end' if (get_language() or '').startswith('ar') else 'text-start'
        for f in ('issue_date', 'expiry_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class LanguageForm(forms.ModelForm):
    class Meta:
        model  = Language
        fields = ['name', 'level']
        widgets = {
            'name':  forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Language')}),
            'level': forms.Select(attrs={'class': 'form-select'}),
        }


class ProjectForm(forms.ModelForm):
    class Meta:
        model  = Project
        fields = ['name', 'role', 'url', 'start_date', 'end_date', 'description']
        widgets = {
            'name':        forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Project name')}),
            'role':        forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Your role')}),
            'url':         forms.URLInput(attrs={'class': 'form-control', 'placeholder': _('https://')}),
            'start_date':  forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'end_date':    forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['start_date'].input_formats = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].input_formats   = ['%Y-%m', '%Y-%m-%d']
        self.fields['start_date'].required = False
        self.fields['end_date'].required   = False
        align = 'text-end' if (get_language() or '').startswith('ar') else 'text-start'
        for f in ('start_date', 'end_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class SocialLinkForm(forms.ModelForm):
    class Meta:
        model  = SocialLink
        fields = ['platform', 'url']
        widgets = {
            'platform': forms.Select(attrs={'class': 'form-select'}),
            'url':      forms.URLInput(attrs={'class': 'form-control', 'placeholder': _('https://...')}),
        }


class JDMatchForm(forms.Form):
    job_description = forms.CharField(
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 8,
            'placeholder': _('Paste the job description here...'),
        }),
        label=_('Job Description'),
    )
