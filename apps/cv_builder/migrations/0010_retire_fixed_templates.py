from django.db import migrations

RETIRED = ['modern', 'executive', 'classic', 'clean', 'sidebar', 'timeline']


def retire(apps, schema_editor):
    ResumeTemplate = apps.get_model('cv_builder', 'ResumeTemplate')
    ResumeTemplate.objects.filter(slug__in=RETIRED).delete()      # Resume.template is SET_NULL; Smart Design is the default


class Migration(migrations.Migration):
    dependencies = [('cv_builder', '0009_voice_doc_type')]
    operations = [migrations.RunPython(retire, migrations.RunPython.noop)]
