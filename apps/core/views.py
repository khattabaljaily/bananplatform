from django.contrib.messages import get_messages
from django.shortcuts import render


def home(request):
	# Consume any queued messages so home never shows stale alerts.
	for _ in get_messages(request):
		pass
	return render(request, 'core/home.html')
