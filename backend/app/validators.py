from django.conf import settings
from django.core.exceptions import ValidationError

PDF_MAGIC = b"%PDF-"


def validate_pdf_upload(f):
    """
    Secure upload validation. Three independent checks, because each one alone is bypassable:
      1. size restriction (settings.MAX_UPLOAD_SIZE_MB)
      2. MIME type declared by the browser must be application/pdf, and the extension .pdf
      3. file *content* must start with the PDF magic number (%PDF-) - this defeats a
         renamed .exe / .html / .php that merely claims to be a PDF.
    """
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if f.size == 0:
        raise ValidationError("The uploaded file is empty.")
    if f.size > max_bytes:
        raise ValidationError(f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE_MB} MB.")
    if not (f.name or "").lower().endswith(".pdf"):
        raise ValidationError("Only .pdf files are accepted.")
    if getattr(f, "content_type", "") != "application/pdf":
        raise ValidationError("Invalid MIME type. Only application/pdf is accepted.")
    head = f.read(len(PDF_MAGIC))
    f.seek(0)
    if head != PDF_MAGIC:
        raise ValidationError("The file content is not a valid PDF document.")
