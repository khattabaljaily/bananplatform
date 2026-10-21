from django.db import migrations

# New price levels (1 point = $0.001): nothing below $0.1; reading/analysis $0.2; heavy work $0.3-$0.5.
PRICES = {'summary': 100, 'headline': 100, 'exp_description': 100, 'proj_description': 100, 'skill_suggestions': 100, 'ats_score': 200, 'ats_improve': 200, 'jd_match': 200, 'rewrite': 100, 'cover_letter': 200, 'skills_gap': 200, 'interview_questions': 200, 'translate': 300, 'translate_resume': 300, 'upload_cv': 200, 'design_ai': 100, 'coach_polish': 100, 'intake_voice': 500, 'intake_vision': 300, 'intake_doc': 200, 'generate_contract': 400, 'cv_analyze': 200, 'summarize': 200, 'compare': 200, 'car_compare': 200, 'ocr_extract': 100, 'pdf_to_word_cleaner': 100}


def apply_prices(apps, schema_editor):
    ServiceCost = apps.get_model('credits', 'ServiceCost')
    for key, points in PRICES.items():
        ServiceCost.objects.filter(service_key=key).update(base_cost=points)


class Migration(migrations.Migration):
    dependencies = [('credits', '0006_no_default_signup_gift')]
    operations = [migrations.RunPython(apply_prices, migrations.RunPython.noop)]
