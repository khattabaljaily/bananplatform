import base64
import io

import qrcode
from django.shortcuts import render
from django.utils.translation import gettext as _


def home(request):
    qr_data_url = ''
    input_text = ''
    size = '8'
    error = ''

    if request.method == 'POST':
        input_text = request.POST.get('text', '').strip()
        size = request.POST.get('size', '8').strip()

        if size not in {'4', '6', '8', '10', '12'}:
            size = '8'

        if not input_text:
            error = _('Please enter text or URL.')
        else:
            qr = qrcode.QRCode(
                version=None,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=int(size),
                border=2,
            )
            qr.add_data(input_text)
            qr.make(fit=True)

            image = qr.make_image(fill_color='black', back_color='white')
            image_bytes = io.BytesIO()
            image.save(image_bytes, format='PNG')
            encoded = base64.b64encode(image_bytes.getvalue()).decode('utf-8')
            qr_data_url = f'data:image/png;base64,{encoded}'

    return render(
        request,
        'qrtool/home.html',
        {
            'qr_data_url': qr_data_url,
            'input_text': input_text,
            'size': size,
            'error': error,
        },
    )
