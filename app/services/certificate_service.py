import secrets
from pathlib import Path
import qrcode
from fpdf import FPDF, XPos, YPos
from flask import current_app, url_for
from app.extensions import db
from app.models.donation import Donation
from app.models.operations import Certificate
from app.models.user import utcnow


class CertificateGenerationError(ValueError):
    """Raised when a certificate is requested for a non-completed donation."""


def _ascii_safe(text: str | None) -> str:
    if not text:
        return "-"
    return text.encode("latin-1", "replace").decode("latin-1")


def get_or_generate_certificate(donation: Donation) -> Certificate:
    """Generate a PDF certificate for a verified Completed donation (idempotent)."""
    if donation.status != "Completed":
        raise CertificateGenerationError(
            "Certificates can only be generated for verified Completed donations."
        )

    if donation.certificate and Path(donation.certificate.pdf_path).is_file():
        return donation.certificate

    cert_dir = Path(current_app.config["CERTIFICATE_FOLDER"])
    cert_dir.mkdir(parents=True, exist_ok=True)

    cert_number = f"HC-CERT-{donation.id:05d}-{utcnow().strftime('%Y%m%d')}"
    verification_code = f"MYS-{secrets.token_hex(4).upper()}-{secrets.token_hex(3).upper()}"

    try:
        verify_url = url_for("public.verify_certificate", code=verification_code, _external=True)
    except RuntimeError:
        verify_url = f"https://hopeconnect.org.in/verify/certificate/{verification_code}"

    # Create QR image for verification link
    qr_tmp = cert_dir / f"qr_{verification_code}.png"
    qr = qrcode.make(verify_url)
    qr.save(qr_tmp)

    pdf_path = cert_dir / f"{cert_number}.pdf"

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()

    # Background & Border
    pdf.set_fill_color(247, 250, 252)
    pdf.rect(0, 0, 297, 210, "F")

    pdf.set_draw_color(8, 126, 139)
    pdf.set_line_width(1.8)
    pdf.rect(10, 10, 277, 190)

    pdf.set_draw_color(0, 191, 166)
    pdf.set_line_width(0.6)
    pdf.rect(14, 14, 269, 182)

    # Top header banner
    pdf.set_fill_color(16, 28, 44)
    pdf.rect(14, 14, 269, 34, "F")

    pdf.set_text_color(114, 230, 197)
    pdf.set_font("Helvetica", "B", 22)
    pdf.set_xy(22, 20)
    pdf.cell(180, 10, "HOPECONNECT - MYSURU", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(22, 32)
    pdf.cell(200, 6, "Connecting Kindness. Reducing Waste. Changing Lives. | Mysuru, Karnataka, India")

    # Title
    pdf.set_text_color(8, 126, 139)
    pdf.set_font("Helvetica", "B", 26)
    pdf.set_xy(20, 58)
    pdf.cell(257, 12, "CERTIFICATE OF SOCIAL IMPACT", align="C")

    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 12)
    pdf.set_xy(20, 74)
    pdf.cell(257, 8, "This verified certificate is proudly presented to", align="C")

    donor_name = donation.donor.display_name if donation.donor else "Verified Donor"
    pdf.set_text_color(16, 28, 44)
    pdf.set_font("Helvetica", "B", 22)
    pdf.set_xy(20, 86)
    pdf.cell(257, 12, _ascii_safe(donor_name), align="C")

    receiver_name = (
        donation.accepted_receiver.organization_name
        if donation.accepted_receiver
        else "Verified Mysuru Partner Organization"
    )
    completion_date = donation.updated_at.strftime("%d-%m-%Y") if donation.updated_at else utcnow().strftime("%d-%m-%Y")

    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 12)
    pdf.set_xy(32, 104)
    summary = (
        f"In recognition of your verified {donation.category} donation ({donation.title} - "
        f"{donation.quantity_value:g} {donation.quantity_unit}) in {donation.locality}, {donation.city}, "
        f"successfully redistributed to {_ascii_safe(receiver_name)} on {completion_date}."
    )
    pdf.multi_cell(233, 7, _ascii_safe(summary), align="C")

    # Details Box
    pdf.set_fill_color(255, 255, 255)
    pdf.set_draw_color(210, 224, 232)
    pdf.rect(24, 132, 195, 46, "FD")

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.set_xy(30, 137)
    pdf.cell(45, 7, "Donation Reference:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(60, 7, _ascii_safe(donation.reference_code))

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(35, 7, "Category:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(45, 7, _ascii_safe(donation.category), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_x(30)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(45, 7, "Receiver Organization:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(140, 7, _ascii_safe(receiver_name), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_x(30)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(45, 7, "Completion Date:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(60, 7, completion_date)

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(35, 7, "Certificate No:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(45, 7, cert_number, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_x(30)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(45, 7, "Verification Code:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(140, 7, verification_code)

    # QR code on right
    pdf.image(str(qr_tmp), x=230, y=130, w=42, h=42)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(80, 95, 110)
    pdf.set_xy(224, 173)
    pdf.cell(54, 5, "Scan to Verify Authenticity", align="C")

    # Footer signature line
    pdf.set_xy(24, 184)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(90, 105, 120)
    pdf.cell(249, 6, f"Digitally issued by HopeConnect Mysuru Ecosystem | Verify at: {verify_url}", align="C")

    pdf.output(str(pdf_path))
    if qr_tmp.exists():
        qr_tmp.unlink(missing_ok=True)

    if donation.certificate:
        cert = donation.certificate
        cert.pdf_path = str(pdf_path)
    else:
        cert = Certificate(
            donation_id=donation.id,
            donor_id=donation.donor_id,
            receiver_id=donation.accepted_receiver_id,
            certificate_number=cert_number,
            verification_code=verification_code,
            pdf_path=str(pdf_path),
        )
        db.session.add(cert)
    db.session.commit()
    return cert


def get_or_generate_volunteer_certificate(pickup) -> Path:
    """Generate a downloadable PDF Volunteer Service Certificate after delivery completion."""
    if not pickup or pickup.status != "delivered" or not pickup.volunteer:
        raise CertificateGenerationError(
            "Volunteer certificates are issued only after delivery is confirmed."
        )

    cert_dir = Path(current_app.config["CERTIFICATE_FOLDER"])
    cert_dir.mkdir(parents=True, exist_ok=True)
    cert_number = f"HC-VOL-CERT-{pickup.id:05d}"
    pdf_path = cert_dir / f"{cert_number}.pdf"
    if pdf_path.is_file():
        return pdf_path

    donation = pickup.donation
    vol_name = pickup.volunteer.user.full_name if pickup.volunteer.user else "Mysuru Volunteer"
    receiver_name = pickup.receiver.organization_name if pickup.receiver else "Verified Mysuru Organization"
    delivered_date = (pickup.delivered_at or utcnow()).strftime("%d-%m-%Y")
    verification_code = f"VOL-{pickup.id:04d}-{donation.reference_code[-6:]}"

    qr_tmp = cert_dir / f"qr_{cert_number}.png"
    qr = qrcode.make(f"HopeConnect Volunteer Certificate | {cert_number} | {verification_code}")
    qr.save(qr_tmp)

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()

    pdf.set_fill_color(247, 250, 252)
    pdf.rect(0, 0, 297, 210, "F")
    pdf.set_draw_color(8, 126, 139)
    pdf.set_line_width(1.8)
    pdf.rect(10, 10, 277, 190)
    pdf.set_draw_color(0, 191, 166)
    pdf.set_line_width(0.6)
    pdf.rect(14, 14, 269, 182)

    pdf.set_fill_color(16, 28, 44)
    pdf.rect(14, 14, 269, 34, "F")
    pdf.set_text_color(114, 230, 197)
    pdf.set_font("Helvetica", "B", 22)
    pdf.set_xy(22, 20)
    pdf.cell(200, 10, "HOPECONNECT MYSURU - VOLUNTEER SERVICE", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(22, 32)
    pdf.cell(220, 6, "Connecting Kindness. Reducing Waste. Changing Lives. | Mysuru, Karnataka, India")

    pdf.set_text_color(8, 126, 139)
    pdf.set_font("Helvetica", "B", 25)
    pdf.set_xy(20, 58)
    pdf.cell(257, 12, "CERTIFICATE OF VOLUNTEER APPRECIATION", align="C")

    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 12)
    pdf.set_xy(20, 74)
    pdf.cell(257, 8, "Proudly awarded to Mysuru Community Volunteer", align="C")

    pdf.set_text_color(16, 28, 44)
    pdf.set_font("Helvetica", "B", 22)
    pdf.set_xy(20, 86)
    pdf.cell(257, 12, _ascii_safe(vol_name), align="C")

    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 12)
    pdf.set_xy(32, 104)
    summary = (
        f"For dedicated last-mile delivery service in redistributing {_ascii_safe(donation.title)} "
        f"({donation.quantity_value:g} {donation.quantity_unit}) from {_ascii_safe(donation.locality)} "
        f"to {_ascii_safe(receiver_name)} on {delivered_date}."
    )
    pdf.multi_cell(233, 7, _ascii_safe(summary), align="C")

    pdf.set_fill_color(255, 255, 255)
    pdf.set_draw_color(210, 224, 232)
    pdf.rect(24, 134, 195, 42, "FD")

    pdf.set_xy(30, 140)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(45, 7, "Donation Reference:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(140, 7, _ascii_safe(donation.reference_code), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_x(30)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(45, 7, "Delivered To:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(140, 7, _ascii_safe(receiver_name), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_x(30)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(45, 7, "Certificate No:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(60, 7, cert_number)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(8, 126, 139)
    pdf.cell(35, 7, "Delivered On:")
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(45, 7, delivered_date)

    pdf.image(str(qr_tmp), x=230, y=132, w=40, h=40)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(80, 95, 110)
    pdf.set_xy(224, 173)
    pdf.cell(54, 5, _ascii_safe(verification_code), align="C")

    pdf.output(str(pdf_path))
    if qr_tmp.exists():
        qr_tmp.unlink(missing_ok=True)
    return pdf_path
