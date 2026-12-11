from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET

from intelligence.views.common import rate_limit

from ..i18n import translate
from ..services import certificates
from .common import page

DOWNLOAD_LIMIT = 10
DOWNLOAD_WINDOW = 60
VERIFY_LIMIT = 30
VERIFY_WINDOW = 60


@login_required
@require_GET
def certificate_download(request, code):
    certificate = certificates.find_certificate(code)
    if certificate is None or certificate.enrollment.user_id != request.user.id:
        raise Http404("Certificate not found")
    if not rate_limit(request, "learning-certificate-download", DOWNLOAD_LIMIT, DOWNLOAD_WINDOW):
        return HttpResponse(
            translate("Too many requests. Try again shortly."),
            status=429,
            content_type="text/plain; charset=utf-8",
        )
    try:
        data = certificates.certificate_pdf_bytes(certificate)
    except Exception as exc:
        return page(request, "learning/certificate_error.html", {
            "certificate": certificate,
            "error": str(exc),
        }, status=500)
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="country-sdg-certificate-{certificate.uuid}.pdf"'
    )
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
def certificate_verify(request, code):
    certificate = certificates.find_certificate(code)
    if not rate_limit(request, "learning-certificate-verify", VERIFY_LIMIT, VERIFY_WINDOW):
        return page(request, "learning/verify.html", {
            "certificate": None,
            "valid": False,
            "rate_limited": True,
            "code": code,
        }, status=429)
    valid = bool(certificate and certificate.is_valid)
    return page(request, "learning/verify.html", {
        "certificate": certificate,
        "valid": valid,
        "rate_limited": False,
        "code": code,
    }, status=200 if certificate else 404)