import csv
import io
from collections import defaultdict
from fpdf import FPDF, XPos, YPos
from app.models.donation import Donation
from app.models.operations import Beneficiary
from app.models.user import Donor, Organization, utcnow


def _ascii(val) -> str:
    if val is None:
        return "-"
    return str(val).encode("latin-1", "replace").decode("latin-1")


def get_report_dataset(report_type: str) -> tuple[str, list[str], list[list[str]]]:
    """Return (title, headers, rows) directly from live database tables."""
    if report_type == "donors":
        title = "Donor Registration Report"
        headers = ["ID", "Name", "Type", "Email", "Phone", "Location", "ID Status", "Registered", "Demo"]
        rows = []
        for d in Donor.query.order_by(Donor.created_at.desc()).all():
            rows.append([
                str(d.id),
                d.display_name,
                d.donor_type,
                d.user.email if d.user else "-",
                d.user.phone if d.user else "-",
                f"{d.locality}, {d.city}",
                d.id_verification_status,
                d.created_at.strftime("%d-%m-%Y"),
                "DEMO" if d.is_demo else "LIVE",
            ])
        return title, headers, rows

    if report_type == "organizations":
        title = "Orphanage, NGO & Organization Registration Report"
        headers = ["ID", "Organization", "Type", "Contact", "Location", "Beneficiaries", "Status", "Registered", "Demo"]
        rows = []
        for o in Organization.query.filter_by(is_deleted=False).order_by(Organization.created_at.desc()).all():
            rows.append([
                str(o.id),
                o.organization_name,
                o.organization_type,
                o.contact_person,
                f"{o.locality}, {o.city}",
                str(o.beneficiaries_count),
                o.verification_status,
                o.registration_date.strftime("%d-%m-%Y"),
                "DEMO" if o.is_demo else "LIVE",
            ])
        return title, headers, rows

    if report_type == "monthly_donations":
        title = "Monthly Donation Summary Report"
        headers = ["Month", "Total Donations", "Completed", "Pending/Active", "Estimated Portions"]
        buckets = defaultdict(lambda: {"total": 0, "completed": 0, "other": 0, "portions": 0})
        for d in Donation.query.filter_by(is_deleted=False).order_by(Donation.created_at.desc()).all():
            key = d.created_at.strftime("%Y-%m (%b)")
            buckets[key]["total"] += 1
            if d.status == "Completed":
                buckets[key]["completed"] += 1
            else:
                buckets[key]["other"] += 1
            buckets[key]["portions"] += int(d.estimated_portions or 0)
        rows = [
            [k, str(v["total"]), str(v["completed"]), str(v["other"]), str(v["portions"])]
            for k, v in sorted(buckets.items(), reverse=True)
        ]
        return title, headers, rows

    if report_type == "food_distribution":
        title = "Food Distribution Report"
        headers = ["Ref", "Title", "Qty", "Portions", "Locality", "Assigned Org", "Status", "Date", "Demo"]
        rows = []
        foods = Donation.query.filter(
            Donation.is_deleted.is_(False),
            Donation.category.in_(["Food", "Celebration"]),
        ).order_by(Donation.created_at.desc()).all()
        for d in foods:
            org_name = (
                d.assigned_organization.organization_name
                if d.assigned_organization
                else (d.accepted_receiver.organization_name if d.accepted_receiver else "-")
            )
            rows.append([
                d.reference_code,
                d.title[:35],
                f"{d.quantity_value:g} {d.quantity_unit}",
                str(d.estimated_portions),
                f"{d.locality}, {d.city}",
                org_name[:28],
                d.status,
                d.created_at.strftime("%d-%m-%Y"),
                "DEMO" if d.is_demo else "LIVE",
            ])
        return title, headers, rows

    if report_type == "beneficiaries":
        title = "Beneficiaries Helped Report"
        headers = ["ID", "Beneficiary / Group", "Category", "Age Group", "Count", "Support", "Organization", "Date", "Demo"]
        rows = []
        for b in Beneficiary.query.order_by(Beneficiary.assistance_date.desc()).all():
            rows.append([
                str(b.id),
                b.full_name[:30],
                b.category,
                b.age_group,
                str(b.beneficiary_count),
                b.support_received[:24],
                b.organization.organization_name[:26] if b.organization else "-",
                b.assistance_date.strftime("%d-%m-%Y"),
                "DEMO" if b.is_demo else "LIVE",
            ])
        return title, headers, rows

    # Default: pending_donations
    title = "Pending Donations Report"
    headers = ["Ref", "Category", "Title", "Donor", "Locality", "Status", "Created", "Demo"]
    rows = []
    pendings = Donation.query.filter(
        Donation.is_deleted.is_(False),
        Donation.status.in_(["Submitted", "Pending", "Under Review", "Requested"]),
    ).order_by(Donation.created_at.desc()).all()
    for d in pendings:
        rows.append([
            d.reference_code,
            d.category,
            d.title[:35],
            d.donor.display_name[:25] if d.donor else "-",
            f"{d.locality}, {d.city}",
            d.status,
            d.created_at.strftime("%d-%m-%Y"),
            "DEMO" if d.is_demo else "LIVE",
        ])
    return title, headers, rows


def build_csv_report(report_type: str) -> bytes:
    _title, headers, rows = get_report_dataset(report_type)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def build_pdf_report(report_type: str) -> bytes:
    title, headers, rows = get_report_dataset(report_type)
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    # Header bar
    pdf.set_fill_color(16, 28, 44)
    pdf.rect(0, 0, 297, 24, "F")
    pdf.set_text_color(114, 230, 197)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_xy(10, 6)
    pdf.cell(200, 7, f"HOPECONNECT MYSURU - {_ascii(title).upper()}")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(10, 14)
    pdf.cell(277, 5, f"Generated on {utcnow().strftime('%d-%m-%Y %H:%M UTC')} | Records: {len(rows)}")

    pdf.set_xy(10, 30)
    usable_width = 277.0
    col_w = usable_width / max(len(headers), 1)

    # Table header
    pdf.set_fill_color(8, 126, 139)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 8)
    for h in headers:
        pdf.cell(col_w, 8, _ascii(h)[:22], border=1, fill=True)
    pdf.ln()

    # Table rows
    pdf.set_text_color(23, 43, 58)
    pdf.set_font("Helvetica", "", 7.5)
    if not rows:
        pdf.cell(usable_width, 8, "No database records found for this report.", border=1, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for idx, row in enumerate(rows[:150]):
            fill = idx % 2 == 1
            pdf.set_fill_color(244, 248, 251)
            for cell_val in row:
                pdf.cell(col_w, 7, _ascii(cell_val)[:24], border=1, fill=fill)
            pdf.ln()

    return bytes(pdf.output())
