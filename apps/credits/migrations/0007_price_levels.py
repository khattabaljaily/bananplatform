from django.db import migrations

# New price levels (1 point = $0.001): nothing below $0.1; reading/analysis $0.2; heavy work $0.5-$2.
PRICES = {'summary': 100, 'headline': 100, 'exp_description': 100, 'proj_description': 100, 'skill_suggestions': 100, 'ats_score': 200, 'ats_improve': 200, 'jd_match': 200, 'rewrite': 100, 'cover_letter': 500, 'skills_gap': 200, 'interview_questions': 500, 'translate': 500, 'translate_resume': 1000, 'upload_cv': 200, 'design_ai': 100, 'coach_polish': 100, 'intake_voice': 1000, 'intake_vision': 500, 'intake_doc': 200, 'generate_contract': 2000, 'cv_analyze': 1000, 'summarize': 1000, 'compare': 1000, 'car_compare': 1000, 'ocr_extract': 100, 'pdf_to_word_cleaner': 100}


def apply_prices(apps, schema_editor):
    ServiceCost = apps.get_model('credits', 'ServiceCost')
    for key, points in PRICES.items():
        ServiceCost.objects.filter(service_key=key).update(base_cost=points)


class Migration(migrations.Migration):
    dependencies = [('credits', '0006_no_default_signup_gift')]
    operations = [migrations.RunPython(apply_prices, migrations.RunPython.noop)]
