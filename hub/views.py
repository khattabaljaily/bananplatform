from django.shortcuts import render


def home(request):
    tools = [
        {
            'name_ar': 'مولد QR',
            'name_en': 'QR Generator',
            'description_ar': 'إنشاء أكواد QR للنصوص والروابط وتحميلها كصورة.',
            'description_en': 'Generate QR codes for text and URLs, then download as PNG.',
            'url_name': 'qrtool:home',
            'icon': 'fa-qrcode',
            'status_ar': 'جديدة',
            'status_en': 'New',
        },
        {
            'name_ar': 'أداة التشفير',
            'name_en': 'Encryption Tool',
            'description_ar': 'تشفير وفك تشفير النصوص والملفات مع سجل الاستخدام.',
            'description_en': 'Encrypt and decrypt text/files with usage history.',
            'url_name': 'translator:home',
            'icon': 'fa-shield-halved',
            'status_ar': 'جاهزة',
            'status_en': 'Live',
        },
    ]

    upcoming_tools = [
        {
            'name_ar': 'ملاحظات سريعة',
            'name_en': 'Quick Notes',
            'description_ar': 'تدوين ملاحظات خفيفة مع بحث سريع.',
            'description_en': 'Lightweight notes with fast search.',
        },
    ]

    stats = {
        'live_tools': len(tools),
        'upcoming_tools': len(upcoming_tools),
    }

    return render(
        request,
        'hub/home.html',
        {
            'tools': tools,
            'upcoming_tools': upcoming_tools,
            'stats': stats,
        },
    )
