from django import forms
from django.utils.translation import gettext_lazy as _, get_language
from .models import Contract


def _align():
    return 'text-end' if (get_language() or '').startswith('ar') else 'text-start'


class ContractCreateForm(forms.ModelForm):
    class Meta:
        model  = Contract
        fields = ['title', 'contract_type', 'language']
        widgets = {
            'title':         forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Apartment Rental – Riyadh 2025, Toyota Camry Sale, Employment – Ahmad Ali')}),
            'contract_type': forms.Select(attrs={'class': 'form-select'}),
            'language':      forms.Select(attrs={'class': 'form-select'}),
        }


class ContractPartiesForm(forms.ModelForm):
    class Meta:
        model  = Contract
        fields = [
            'party_a_name', 'party_a_id', 'party_a_address',
            'party_b_name', 'party_b_id', 'party_b_address',
            'contract_date',
        ]
        widgets = {
            'party_a_name':    forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Full name or company name')}),
            'party_a_id':      forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('National ID / CR number')}),
            'party_a_address': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('City, Country')}),
            'party_b_name':    forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Full name or company name')}),
            'party_b_id':      forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('National ID / CR number')}),
            'party_b_address': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('City, Country')}),
            'contract_date':   forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['contract_date'].input_formats = ['%Y-%m-%d']
        align = _align()
        for f in ('party_a_id', 'party_b_id', 'contract_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


# ── Type-specific detail forms ─────────────────────────────────

class RentalDetailsForm(forms.Form):
    property_address  = forms.CharField(label=_('Property Address'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    property_type     = forms.CharField(label=_('Property Type'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Apartment, Office, Warehouse')}))
    monthly_rent      = forms.CharField(label=_('Monthly Rent'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 3000 SAR')}))
    duration_months   = forms.IntegerField(label=_('Duration (months)'), widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1}))
    payment_day       = forms.IntegerField(label=_('Payment Day of Month'), required=False, widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 31}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        align = _align()
        for f in ('monthly_rent', 'duration_months', 'payment_day'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class FreelanceDetailsForm(forms.Form):
    project_title     = forms.CharField(label=_('Project Title'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    scope_of_work     = forms.CharField(label=_('Scope of Work'), widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4}))
    total_amount      = forms.CharField(label=_('Total Amount'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 5000 SAR')}))
    payment_terms     = forms.CharField(label=_('Payment Terms'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 50% upfront, 50% on delivery')}))
    delivery_date     = forms.DateField(label=_('Expected Delivery Date'), widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'))
    deliverables      = forms.CharField(label=_('Deliverables'), widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['delivery_date'].input_formats = ['%Y-%m-%d']
        align = _align()
        for f in ('total_amount', 'delivery_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class PartnershipDetailsForm(forms.Form):
    business_name     = forms.CharField(label=_('Business / Company Name'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    business_activity = forms.CharField(label=_('Nature of Business'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    party_a_share     = forms.CharField(label=_('Party A Share (%)'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '50%'}))
    party_b_share     = forms.CharField(label=_('Party B Share (%)'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '50%'}))
    capital_amount    = forms.CharField(label=_('Total Capital'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 100,000 SAR')}))
    duration_years    = forms.IntegerField(label=_('Duration (years)'), required=False, widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        align = _align()
        for f in ('party_a_share', 'party_b_share', 'capital_amount', 'duration_years'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class SaleDetailsForm(forms.Form):
    item_description  = forms.CharField(label=_('Item / Property Description'), widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))
    sale_price        = forms.CharField(label=_('Sale Price'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 50,000 SAR')}))
    payment_method    = forms.CharField(label=_('Payment Method'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Cash, Bank Transfer, Installments')}))
    handover_date     = forms.DateField(label=_('Handover Date'), required=False, widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['handover_date'].input_formats = ['%Y-%m-%d']
        align = _align()
        for f in ('sale_price', 'handover_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class ServiceDetailsForm(forms.Form):
    service_title     = forms.CharField(label=_('Service Title'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    service_scope     = forms.CharField(label=_('Scope of Service'), widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4}))
    service_fee       = forms.CharField(label=_('Service Fee'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 2000 SAR/month')}))
    start_date        = forms.DateField(label=_('Start Date'), required=False, widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'))
    end_date          = forms.DateField(label=_('End Date'), required=False, widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in ('start_date', 'end_date'):
            self.fields[f].input_formats = ['%Y-%m-%d']
        align = _align()
        for f in ('service_fee', 'start_date', 'end_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


class NDADetailsForm(forms.Form):
    subject           = forms.CharField(label=_('Subject of Confidentiality'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Product development, Business acquisition')}))
    duration_years    = forms.IntegerField(label=_('Confidentiality Duration (years)'), widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1}))
    governing_law     = forms.CharField(label=_('Governing Law / Jurisdiction'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Laws of Saudi Arabia')}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        align = _align()
        self.fields['duration_years'].widget.attrs['class'] = f'form-control {align}'


# ── Real Estate Rental ───────────────────────────────────────

class RealEstateRentalDetailsForm(forms.Form):
    property_address  = forms.CharField(label=_('Property Address'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    property_type     = forms.CharField(label=_('Property Type'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Apartment, Villa, Office, Warehouse')}))
    area_sqm          = forms.CharField(label=_('Area (sqm)'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 150 sqm')}))
    monthly_rent      = forms.CharField(label=_('Monthly Rent'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 3000 SAR')}))
    duration_months   = forms.IntegerField(label=_('Duration (months)'), widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1}))
    payment_day       = forms.IntegerField(label=_('Payment Day of Month'), required=False, widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 31}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        align = _align()
        for f in ('monthly_rent', 'duration_months', 'payment_day'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


# ── Real Estate Sale ─────────────────────────────────────────

class RealEstateSaleDetailsForm(forms.Form):
    property_address  = forms.CharField(label=_('Property Address'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    property_type     = forms.CharField(label=_('Property Type'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Apartment, Villa, Land')}))
    area_sqm          = forms.CharField(label=_('Area (sqm)'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 300 sqm')}))
    deed_number       = forms.CharField(label=_('Deed / Title Number'), required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    sale_price        = forms.CharField(label=_('Sale Price'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 500,000 SAR')}))
    payment_method    = forms.CharField(label=_('Payment Method'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Cash, Bank Transfer, Installments')}))
    handover_date     = forms.DateField(label=_('Handover Date'), required=False, widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['handover_date'].input_formats = ['%Y-%m-%d']
        align = _align()
        for f in ('sale_price', 'handover_date'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


# ── Car Sale ─────────────────────────────────────────────────

class CarSaleDetailsForm(forms.Form):
    make_model        = forms.CharField(label=_('Make & Model'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Toyota Camry')}))
    year              = forms.IntegerField(label=_('Year'), widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1980, 'max': 2100}))
    color             = forms.CharField(label=_('Color'), required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    chassis_number    = forms.CharField(label=_('Chassis Number (VIN)'), required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    plate_number      = forms.CharField(label=_('Plate Number'), required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    mileage           = forms.CharField(label=_('Mileage (km)'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 85,000 km')}))
    sale_price        = forms.CharField(label=_('Sale Price'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 50,000 SAR')}))
    payment_method    = forms.CharField(label=_('Payment Method'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Cash, Bank Transfer')}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        align = _align()
        for f in ('year', 'sale_price'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


# ── Car Rental ───────────────────────────────────────────────

class CarRentalDetailsForm(forms.Form):
    make_model        = forms.CharField(label=_('Make & Model'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Hyundai Sonata')}))
    year              = forms.IntegerField(label=_('Year'), required=False, widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1980, 'max': 2100}))
    plate_number      = forms.CharField(label=_('Plate Number'), required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    daily_rate        = forms.CharField(label=_('Daily Rate'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 150 SAR/day')}))
    rental_duration   = forms.CharField(label=_('Rental Duration'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 7 days, 1 month')}))
    security_deposit  = forms.CharField(label=_('Security Deposit'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 500 SAR')}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        align = _align()
        for f in ('year', 'daily_rate', 'security_deposit'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


# ── Employment ───────────────────────────────────────────────

class EmploymentDetailsForm(forms.Form):
    job_title         = forms.CharField(label=_('Job Title'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    workplace         = forms.CharField(label=_('Workplace / Location'), widget=forms.TextInput(attrs={'class': 'form-control'}))
    monthly_salary    = forms.CharField(label=_('Monthly Salary'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 8,000 SAR')}))
    start_date        = forms.DateField(label=_('Start Date'), required=False, widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'))
    duration_months   = forms.IntegerField(label=_('Contract Duration (months)'), required=False, widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'placeholder': _('Leave blank for open-ended')}))
    working_hours     = forms.CharField(label=_('Working Hours'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 8 hours/day, 5 days/week')}))
    extra_terms       = forms.CharField(label=_('Additional Terms'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['start_date'].input_formats = ['%Y-%m-%d']
        align = _align()
        for f in ('monthly_salary', 'start_date', 'duration_months'):
            self.fields[f].widget.attrs['class'] = f'form-control {align}'


# ── Custom (unrestricted) ────────────────────────────────────

class CustomDetailsForm(forms.Form):
    contract_subject       = forms.CharField(label=_('Contract Subject'), widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Brief description of what this contract is about')}))
    main_obligations_a     = forms.CharField(label=_('Obligations of Party A'), widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))
    main_obligations_b     = forms.CharField(label=_('Obligations of Party B'), widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))
    financial_terms        = forms.CharField(label=_('Financial Terms'), required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. 5,000 SAR upon completion')}))
    extra_terms            = forms.CharField(label=_('Additional Terms & Conditions'), required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))


DETAILS_FORM_MAP = {
    Contract.TYPE_REAL_ESTATE_RENT: RentalDetailsForm,       # reuse existing rental form
    Contract.TYPE_REAL_ESTATE_SALE: RealEstateSaleDetailsForm,
    Contract.TYPE_CAR_SALE:         CarSaleDetailsForm,
    Contract.TYPE_CAR_RENTAL:       CarRentalDetailsForm,
    Contract.TYPE_FREELANCE:        FreelanceDetailsForm,
    Contract.TYPE_PARTNERSHIP:      PartnershipDetailsForm,
    Contract.TYPE_SALE:             SaleDetailsForm,
    Contract.TYPE_SERVICE:          ServiceDetailsForm,
    Contract.TYPE_NDA:              NDADetailsForm,
    Contract.TYPE_EMPLOYMENT:       EmploymentDetailsForm,
    Contract.TYPE_RENTAL:           RentalDetailsForm,
    Contract.TYPE_CUSTOM:           CustomDetailsForm,
}
