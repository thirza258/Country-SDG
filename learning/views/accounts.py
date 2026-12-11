from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from ..forms import LearningLoginForm, SignupForm
from ..i18n import translate
from .common import page


def _safe_next(request, fallback):
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return fallback


@require_http_methods(["GET", "POST"])
def signin(request):
    if request.user.is_authenticated:
        return redirect("learning:catalog")
    form = LearningLoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        auth_login(request, form.get_user())
        messages.success(request, translate("You have been signed in."))
        return redirect(_safe_next(request, reverse("learning:catalog")))
    return page(request, "learning/login.html", {
        "form": form,
        "next": request.GET.get("next", ""),
    })


@require_http_methods(["GET", "POST"])
def signup(request):
    if request.user.is_authenticated:
        return redirect("learning:catalog")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        auth_login(request, user)
        messages.success(request, translate("Account created."))
        return redirect(_safe_next(request, reverse("learning:catalog")))
    return page(request, "learning/signup.html", {
        "form": form,
        "next": request.GET.get("next", ""),
    })


@require_POST
def signout(request):
    auth_logout(request)
    messages.success(request, translate("You have been signed out."))
    return redirect("learning:catalog")