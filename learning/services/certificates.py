"""Certificate issuance, PDF rendering and verification helpers.

The PDF writer is intentionally tiny and dependency-free: a certificate is a
single A4-landscape page with standard Helvetica fonts, so generating it needs
nothing beyond the standard library.  Generation failure is recorded on the
certificate row and retried on download; it never rolls back course completion.
"""

from __future__ import annotations

import textwrap
import unicodedata
import uuid as uuid_module
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from ..models import Certificate


def learner_display_name(user):
    if user is None:
        return ""
    full_name = (user.get_full_name() or "").strip()
    if full_name:
        return full_name
    first_name = (getattr(user, "first_name", "") or "").strip()
    if first_name:
        return first_name
    return user.get_username()


def _pdf_safe(text):
    """Return a WinAnsi-compatible string for the built-in PDF fonts."""
    text = str(text or "")
    # Transliterate characters the base fonts cannot represent, then replace
    # anything left over rather than emitting a broken glyph.
    normalized = unicodedata.normalize("NFKD", text)
    return normalized.encode("cp1252", "replace").decode("cp1252")


def _escape_text(text):
    return (
        _pdf_safe(text)
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )


def _text_ops(x, y, text, *, size=12, font="F1", color=(0.12, 0.16, 0.22)):
    enc = _pdf_safe(text)
    # Rough width estimate for centring; the built-in fonts average ~0.52 em.
    width = len(enc) * size * 0.52
    start = max(30, x - width / 2)
    red, green, blue = color
    return (
        f"BT /{font} {size} Tf {red:.3f} {green:.3f} {blue:.3f} rg "
        f"1 0 0 1 {start:.2f} {y:.2f} Tm ({_escape_text(text)}) Tj ET\n"
    ).encode("cp1252", "replace")


def _rect(x, y, width, height, *, color=(0.0, 0.0, 0.0), line_width=1.0, fill=False):
    red, green, blue = color
    operator = "f" if fill else "S"
    return (
        f"{red:.3f} {green:.3f} {blue:.3f} {'rg' if fill else 'RG'} "
        f"{line_width} w {x} {y} {width} {height} re {operator}\n"
    ).encode("ascii")


def _wrap(text, width):
    return textwrap.wrap(_pdf_safe(text), width=width, break_long_words=False) or [""]


def build_certificate_pdf(certificate):
    """Return the certificate as PDF bytes."""
    width, height = 842, 595  # A4 landscape, points.
    accent = (0.039, 0.592, 0.851)
    dark = (0.086, 0.125, 0.180)
    muted = (0.357, 0.408, 0.471)

    content = bytearray()
    content += _rect(28, 28, width - 56, height - 56, color=accent, line_width=5)
    content += _rect(42, 42, width - 84, height - 84, color=(0.78, 0.82, 0.87), line_width=1)
    content += _text_ops(width / 2, height - 108, "COUNTRY-SDG", size=15, font="F2", color=accent)
    content += _text_ops(
        width / 2, height - 142, "CERTIFICATE OF COMPLETION", size=12, font="F2", color=muted
    )
    content += _text_ops(width / 2, height - 205, "This certifies that", size=14, color=muted)

    name_lines = _wrap(certificate.display_name, 36)[:2]
    name_y = height - 260
    for line in name_lines:
        content += _text_ops(width / 2, name_y, line, size=30, font="F2", color=dark)
        name_y -= 36

    content += _text_ops(
        width / 2, name_y - 8, "has successfully completed the course", size=14, color=muted
    )
    course_lines = _wrap(certificate.course_title, 52)[:3]
    course_y = name_y - 55
    for line in course_lines:
        content += _text_ops(width / 2, course_y, line, size=20, font="F2", color=accent)
        course_y -= 27

    issued = certificate.issued_at or timezone.now()
    content += _rect(120, 112, 250, 42, color=(0.88, 0.91, 0.94), line_width=1)
    content += _text_ops(245, 136, f"Issued {issued:%d %B %Y}", size=11, color=muted)
    content += _text_ops(245, 122, f"Verification code {certificate.uuid}", size=9, color=muted)

    verify_path = f"/learn/verify/{certificate.uuid}/"
    content += _text_ops(width - 230, 136, "Verify this certificate at", size=10, color=muted)
    content += _text_ops(width - 230, 121, verify_path, size=10, font="F2", color=accent)
    content += _text_ops(
        width / 2, 66,
        "Country-SDG · Sustainable development intelligence · Independent educational project",
        size=9, color=muted,
    )

    stream = bytes(content)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            f"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> /Contents 4 0 R >>"
        ).encode("ascii"),
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"

    xref_offset = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    pdf += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        pdf += f"{offset:010d} 00000 n \n".encode("ascii")
    pdf += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")
    return bytes(pdf)


def certificate_path(certificate):
    relative = Path("certificates") / f"{certificate.uuid}.pdf"
    return Path(settings.MEDIA_ROOT) / relative


def issue_certificate(enrollment):
    """Create (or refresh) the certificate row for a completed enrolment."""
    certificate, created = Certificate.objects.get_or_create(
        enrollment=enrollment,
        defaults={
            "learner_name": learner_display_name(enrollment.user),
            "course_title": enrollment.course.title,
        },
    )
    if created or not certificate.pdf_path:
        generate_certificate(certificate)
    return certificate


def generate_certificate(certificate):
    """Render the PDF and persist it.  Errors are stored and re-raised."""
    try:
        path = certificate_path(certificate)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(build_certificate_pdf(certificate))
        certificate.pdf_path = str(Path("certificates") / f"{certificate.uuid}.pdf")
        certificate.pdf_generated_at = timezone.now()
        certificate.generation_error = ""
        certificate.save(update_fields=["pdf_path", "pdf_generated_at", "generation_error"])
        return certificate
    except Exception as exc:
        certificate.generation_error = str(exc)
        certificate.save(update_fields=["generation_error"])
        raise


def certificate_pdf_bytes(certificate):
    """Return cached PDF bytes, regenerating when the stored file is missing."""
    path = certificate_path(certificate)
    if certificate.pdf_path and path.exists():
        return path.read_bytes()
    generate_certificate(certificate)
    return path.read_bytes()


def find_certificate(code):
    """Look up a certificate by UUID, accepting a str or UUID object."""
    if isinstance(code, uuid_module.UUID):
        return Certificate.objects.select_related("enrollment__course", "enrollment__user").filter(
            uuid=code
        ).first()
    try:
        parsed = uuid_module.UUID(str(code))
    except (TypeError, ValueError, AttributeError):
        return None
    return Certificate.objects.select_related("enrollment__course", "enrollment__user").filter(
        uuid=parsed
    ).first()