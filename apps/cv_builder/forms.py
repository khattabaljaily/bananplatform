from django import forms
from .models import (
    Resume, PersonalInfo, WorkExperience, Education,
    Skill, Certification, Language, Project, SocialLink
)


class ResumeCreateForm(forms.ModelForm):
    class Meta:
        model  = Resume
        fields = ['title', 'target_job_title']
        widgets = {
            'title':            forms.TextInput(attrs={'placeholder': 'e.g. Software Engineer – Google 2025', 'class': 'form-control'}),
            'target_job_title': forms.TextInput(attrs={'placeholder': 'e.g. Senior Software Engineer', 'class': 'form-control'}),
        }


class ResumeSettingsForm(forms.ModelForm):
    class Meta:
        model  = Resume
        fields = ['title', 'target_job_title', 'template', 'status', 'is_public']
        widgets = {
            'title':            forms.TextInput(attrs={'class': 'form-control'}),
            'target_job_title': forms.TextInput(attrs={'class': 'form-control'}),
            'template':         forms.Select(attrs={'class': 'form-select'}),
            'status':           forms.Select(attrs={'class': 'form-select'}),
            'is_public':        forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class PersonalInfoForm(forms.ModelForm):
    class Meta:
        model  = PersonalInfo
        fields = ['full_name', 'headline', 'summary', 'email', 'phone', 'location', 'website', 'photo']
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'John Doe'}),
            'headline':  forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Senior Software Engineer'}),
            'summary':   forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Professional summary...'}),
            'email':     forms.EmailInput(attrs={'class': 'form-control'}),
            'phone':     forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+1 555 000 0000'}),
            'location':  forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'City, Country'}),
            'website':   forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://yoursite.com'}),
            'photo':     forms.FileInput(attrs={'class': 'form-control'}),
        }


class WorkExperienceForm(forms.ModelForm):
    class Meta:
        model  = WorkExperience
        fields = ['company', 'position', 'location', 'start_date', 'end_date', 'is_current', 'description']
        widgets = {
            'company':    forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Company name'}),
            'position':   forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Job title'}),
            'location':   forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'City, Country'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'end_date':   forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'is_current': forms.CheckboxInput(attrs={'class': 'form-check-input', 'id': 'id_is_current'}),
            'description':forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Describe your responsibilities and achievements...'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['start_date'].input_formats = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].input_formats   = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].required = False


class EducationForm(forms.ModelForm):
    class Meta:
        model  = Education
        fields = ['institution', 'degree', 'field', 'start_date', 'end_date', 'grade', 'description']
        widgets = {
            'institution': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'University name'}),
            'degree':      forms.TextInput(attrs={'class': 'form-control', 'placeholder': "e.g. Bachelor's"}),
            'field':       forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Computer Science'}),
            'start_date':  forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'end_date':    forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'grade':       forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 3.8/4.0'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['start_date'].input_formats = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].input_formats   = ['%Y-%m', '%Y-%m-%d']
        self.fields['end_date'].required = False


class SkillForm(forms.ModelForm):
    class Meta:
        model  = Skill
        fields = ['name', 'category', 'level']
        widgets = {
            'name':     forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Skill name'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'level':    forms.Select(attrs={'class': 'form-select'}),
        }


class CertificationForm(forms.ModelForm):
    class Meta:
        model  = Certification
        fields = ['name', 'issuer', 'issue_date', 'expiry_date', 'credential_url']
        widgets = {
            'name':           forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Certification name'}),
            'issuer':         forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Issuing organization'}),
            'issue_date':     forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'expiry_date':    forms.DateInput(attrs={'class': 'form-control', 'type': 'month'}, format='%Y-%m'),
            'credential_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://...'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['issue_date'].input_formats  = ['%Y-%m', '%Y-%m-%d']
        self.fields['expiry_date'].input_formats = ['%Y-%m', '%Y-%m-%d']
        self.fields['expiry_date'].required = False


class LanguageForm(forms.ModelForm):
    class Meta:
        model  = Language
        fields = ['name', 'level']
        widgets = {
            'name':  forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Language'}),
            'level': forms.Select(attrs={'class': 'form-select'}),
        }


class ProjectForm(forms.ModelForm):
    class Meta:
        model  = Project
        fields = ['name', 'role', 'url', 'start_date', 'end_date', 'description']
        widgets = {
            'name':        forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Project name'}),
            'role':        forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Your role'}),
            'url':         forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://...'}),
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


class SocialLinkForm(forms.ModelForm):
    class Meta:
        model  = SocialLink
        fields = ['platform', 'url']
        widgets = {
            'platform': forms.Select(attrs={'class': 'form-select'}),
            'url':      forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://...'}),
        }


class JDMatchForm(forms.Form):
    job_description = forms.CharField(
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 8,
            'placeholder': 'Paste the job description here...',
        }),
        label='Job Description',
    )
