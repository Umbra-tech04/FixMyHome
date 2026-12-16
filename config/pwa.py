"""Installable app (PWA): the service worker and the page it shows when there is no internet."""
from django.shortcuts import render


def service_worker(request):
    # Served from the site root, not /static/, so its scope covers every page.
    response = render(request, "pwa/sw.js", content_type="text/javascript")
    response["Cache-Control"] = "no-cache"
    return response


def offline(request):
    return render(request, "pwa/offline.html")
