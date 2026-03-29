from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _


def login_view(request):
    if request.user.is_authenticated:
        return redirect('encryption_tool:home')

    next_url = request.GET.get('next') or request.POST.get('next') or ''

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        if len(username) < 3:
            messages.error(request, _('Username must be at least 3 characters.'))
        elif len(password) < 4:
            messages.error(request, _('Password must be at least 4 characters.'))
        else:
            user = authenticate(request, username=username, password=password)

            if user is None and not User.objects.filter(username=username).exists():
                user = User.objects.create_user(username=username, password=password)

            if user is None:
                messages.error(request, _('Invalid username or password.'))
            else:
                login(request, user)
                if next_url:
                    return redirect(next_url)
                return redirect('encryption_tool:home')

    return render(request, 'accounts/login.html', {'next': next_url})


def logout_view(request):
    if request.method == 'POST':
        logout(request)
    return redirect('accounts:login')
