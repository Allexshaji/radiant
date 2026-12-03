"""Download Report: the monthly Finance Statement, built from the daily reports.

One page shows the statement for the chosen month (and branch) in the same layout as the PDF,
and a "Download as PDF" button gives the same statement as a PDF file.

Where each part comes from:
- Expenses: the expense items in that month's daily reports, added up by expense name.
- Customer data: the walk-ins in those reports.
- Revenue split up: the payments (Cash, GPay, Card, Cheque) in those reports.
- Salary payable: Salary Management (monthly salary - leave deduction + allowance).
- Fixed costs (Rent, Staff Accommodation...): added on this page, once a month.
- Cash needed: total expense - total income.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO
from urllib.parse import urlencode

from django.contrib import messages
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Branch, User
from admin_panel.models import MonthlyCost
from admin_panel.payroll import month_range, monthly_summary
from admin_panel.periods import MONTH_NAMES
from staff_panel.models import DailyReport, ExpenseItem, PaymentSummary, WalkInService

from .views import super_admin_required

ZERO = Decimal("0.00")
PREPARED_BY = "Tygo Ventures"
CUSTOMER_FIELDS = [  # (label, WalkInService field)
    ("Walk-ins", "total_walkins"),
    ("Treatments", "treatment_count"),
    ("Massages", "normal_massage_count"),
    ("New package", "package_count"),
    ("Consultations", "consultation_count"),
    ("Sales", "sales_count"),
]


def _choice(params):
    """Year, month and branch from ?year=&month=&branch=. Defaults: this month, every branch."""
    today = timezone.localdate()
    raw_year, raw_month = str(params.get("year", "")), str(params.get("month", ""))
    year = int(raw_year) if raw_year.isdigit() and 2000 <= int(raw_year) <= today.year + 1 else today.year
    month = int(raw_month) if raw_month.isdigit() and 1 <= int(raw_month) <= 12 else today.month
    raw_branch = str(params.get("branch", ""))
    branch = Branch.objects.filter(pk=int(raw_branch)).first() if raw_branch.isdigit() else None
    return year, month, branch


def _year_choices(today):
    first = DailyReport.objects.order_by("report_date").values_list("report_date", flat=True).first()
    start = min(first.year, today.year) if first else today.year
    return list(range(today.year, start - 1, -1))


def build_statement(year, month, branch=None):
    """Everything the Finance Statement shows for one month, for one branch or every branch."""
    first, last = month_range(date(year, month, 1))
    branches = [branch] if branch else list(Branch.objects.order_by("name"))
    reports = DailyReport.objects.filter(report_date__gte=first, report_date__lte=last)

    sections = []
    for b in branches:
        branch_reports = reports.filter(branch=b)
        expenses = list(
            ExpenseItem.objects.filter(report__in=branch_reports)
            .values("description").annotate(amount=Sum("amount")).order_by("description")
        )
        walkins = WalkInService.objects.filter(report__in=branch_reports).aggregate(
            **{field: Sum(field) for _, field in CUSTOMER_FIELDS}
        )
        pay = PaymentSummary.objects.filter(report__in=branch_reports).aggregate(
            cash=Sum("cash"), gpay=Sum("gpay"), card=Sum("card"), cheque=Sum("cheque")
        )
        split = [("Cash", pay["cash"] or ZERO), ("GPay", pay["gpay"] or ZERO), ("Card", pay["card"] or ZERO),
                 ("Cheque", pay["cheque"] or ZERO)]
        sections.append({
            "branch": b,
            "report_count": branch_reports.count(),
            "expenses": [(row["description"], row["amount"] or ZERO) for row in expenses],
            "expense_total": sum((row["amount"] or ZERO for row in expenses), ZERO),
            "customers": [(label, walkins[field] or 0) for label, field in CUSTOMER_FIELDS],
            "revenue": split,
            "revenue_total": sum((amount for _, amount in split), ZERO),
        })

    # Salary payable: admins and approved staff with a monthly salary, in the chosen branch(es).
    people = User.objects.filter(Q(role=User.ADMIN) | Q(role=User.STAFF, is_approved=True), is_active=True)
    if branch:
        people = people.filter(branch=branch)
    salaries = []
    for person in people.select_related("branch").order_by("branch__name", "full_name", "username"):
        pay_row = monthly_summary(person, first)
        if pay_row["has_rate"]:
            salaries.append({
                "name": person.full_name or person.get_full_name() or person.username,
                "role": "Admin" if person.role == User.ADMIN else "Staff",
                "branch": person.branch.name if person.branch else "-",
                "amount": pay_row["total"],
            })
    salary_total = sum((row["amount"] for row in salaries), ZERO)

    # Fixed costs: the chosen branch's own costs plus the common ones (no branch).
    costs = MonthlyCost.objects.filter(month=first).select_related("branch")
    if branch:
        costs = costs.filter(Q(branch=branch) | Q(branch__isnull=True))
    costs = list(costs)
    cost_total = sum((cost.amount for cost in costs), ZERO)

    report_expense = sum((s["expense_total"] for s in sections), ZERO)
    income = sum((s["revenue_total"] for s in sections), ZERO)
    total_expense = report_expense + salary_total + cost_total
    return {
        "year": year,
        "month": month,
        "month_name": MONTH_NAMES[month - 1],
        "first": first,
        "last": last,
        "branch": branch,
        "scope": branch.name if branch else " / ".join(b.name for b in branches) or "All branches",
        "sections": sections,
        "salaries": salaries,
        "salary_total": salary_total,
        "costs": costs,
        "cost_total": cost_total,
        "summary": [
            ("Expenses from daily reports", report_expense),
            ("Salary payable", salary_total),
            *[(f"{c.title} ({c.branch.name if c.branch else 'Common'})", c.amount) for c in costs],
        ],
        "report_expense": report_expense,
        "total_expense": total_expense,
        "income": income,
        "cash_needed": total_expense - income,
        "surplus": income - total_expense,
        "prepared_by": PREPARED_BY,
    }


def _query(year, month, branch):
    return urlencode({"year": year, "month": month, "branch": branch.pk if branch else ""})


@super_admin_required
def download_report(request):
    """The page: Month / Year / Branch filter, Download as PDF, and the statement below it."""
    year, month, branch = _choice(request.GET)
    statement = build_statement(year, month, branch)
    return render(request, "super_admin/download_report.html", {
        "s": statement,
        "year_choices": _year_choices(timezone.localdate()),
        "month_choices": list(enumerate(MONTH_NAMES, start=1)),
        "branches": Branch.objects.order_by("name"),
        "query": _query(year, month, branch),
    })


@super_admin_required
@require_POST
def monthly_cost_add(request):
    year, month, branch = _choice(request.POST)
    back = f"{reverse('super_download_report')}?{_query(year, month, branch)}"
    title = request.POST.get("title", "").strip()[:120]
    try:
        amount = Decimal(request.POST.get("amount", "").strip()).quantize(ZERO)
    except (InvalidOperation, ValueError):
        amount = None
    if not title or amount is None or amount <= 0:
        messages.error(request, "Enter a name and an amount above 0.")
        return redirect(back)
    raw = request.POST.get("cost_branch", "")
    cost_branch = Branch.objects.filter(pk=int(raw)).first() if raw.isdigit() else None
    MonthlyCost.objects.create(branch=cost_branch, month=date(year, month, 1), title=title, amount=amount)
    messages.success(request, f"{title} added to {MONTH_NAMES[month - 1]} {year}.")
    return redirect(back)


@super_admin_required
@require_POST
def monthly_cost_delete(request, cost_id):
    cost = get_object_or_404(MonthlyCost, pk=cost_id)
    year, month, branch = _choice(request.POST)
    cost.delete()
    messages.success(request, f"{cost.title} removed.")
    return redirect(f"{reverse('super_download_report')}?{_query(year, month, branch)}")


def _rs(amount):
    """An amount with thousands commas, and no decimals when it is a whole number."""
    amount = Decimal(amount)
    return f"{amount:,.0f}" if amount == amount.to_integral() else f"{amount:,.2f}"


@super_admin_required
def download_report_pdf(request):
    """The same statement as a PDF file."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    year, month, branch = _choice(request.GET)
    s = build_statement(year, month, branch)

    green = colors.HexColor("#273B30")
    light = colors.HexColor("#EEF3EF")
    title_style = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=green)
    sub_style = ParagraphStyle("sub", fontName="Helvetica", fontSize=10, leading=14, textColor=colors.HexColor("#555555"))
    head_style = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=green,
                                spaceBefore=10, spaceAfter=5)

    def table(rows, widths, total=False):
        """rows[0] is the header. When total is True the last row is the total row."""
        t = Table(rows, colWidths=widths, hAlign="LEFT")
        style = [
            ("FONT", (0, 0), (-1, -1), "Helvetica", 9.5),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9.5),
            ("BACKGROUND", (0, 0), (-1, 0), green),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3CC")),
            ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        if total:
            style += [("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9.5), ("BACKGROUND", (0, -1), (-1, -1), light)]
        t.setStyle(TableStyle(style))
        return t

    width = A4[0] - 36 * mm
    story = [
        Paragraph("Finance Statement - Radiant Ayurveda", title_style),
        Paragraph(f"{s['scope']} &nbsp;|&nbsp; {s['month_name']} {s['year']}", sub_style),
        Spacer(1, 8),
    ]

    for sec in s["sections"]:
        name = sec["branch"].name
        rows = [["No.", "Expense", "Amount (Rs.)"]]
        rows += [[i, desc, _rs(amount)] for i, (desc, amount) in enumerate(sec["expenses"], start=1)]
        if not sec["expenses"]:
            rows.append(["", "No expenses this month", "0"])
        rows.append(["", "Total", _rs(sec["expense_total"])])
        story.append(KeepTogether([
            Paragraph(f"Expenses - {name}", head_style), table(rows, [14 * mm, width - 54 * mm, 40 * mm], True),
        ]))

    rows = [["No.", "Name", "Branch", "Salary (Rs.)"]]
    rows += [[i, f"{r['name']} ({r['role']})", r["branch"], _rs(r["amount"])]
             for i, r in enumerate(s["salaries"], start=1)]
    if not s["salaries"]:
        rows.append(["", "No salaries set", "", "0"])
    rows.append(["", "Total", "", _rs(s["salary_total"])])
    story += [Paragraph("Salary Payable", head_style),
              table(rows, [14 * mm, width - 104 * mm, 50 * mm, 40 * mm], True)]

    for sec in s["sections"]:
        name = sec["branch"].name
        customer_rows = [["Customer data", "Count"]] + [[label, count] for label, count in sec["customers"]]
        revenue_rows = [["Revenue split up", "Amount (Rs.)"]] + [[label, _rs(a)] for label, a in sec["revenue"]]
        revenue_rows.append(["Total", _rs(sec["revenue_total"])])
        half = (width - 8 * mm) / 2
        pair = Table([[table(customer_rows, [half - 30 * mm, 30 * mm]),
                       table(revenue_rows, [half - 34 * mm, 34 * mm], True)]],
                     colWidths=[half + 8 * mm, half], hAlign="LEFT")
        pair.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(KeepTogether([Paragraph(f"Customers and Revenue - {name}", head_style), pair]))

    rows = [["Total expense", "Amount (Rs.)"]] + [[label, _rs(a)] for label, a in s["summary"]]
    rows.append(["Total", _rs(s["total_expense"])])
    story.append(KeepTogether([Paragraph("Total Expense", head_style), table(rows, [width - 40 * mm, 40 * mm], True)]))

    gap_label = "Cash needed" if s["cash_needed"] > 0 else "Surplus"
    rows = [["Closing finance", "Amount (Rs.)"],
            ["Total income", _rs(s["income"])],
            ["Total expense", _rs(s["total_expense"])],
            [gap_label, _rs(abs(s["cash_needed"]))]]
    story.append(KeepTogether([Paragraph("Closing Finance", head_style), table(rows, [width - 40 * mm, 40 * mm], True)]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(18 * mm, 10 * mm, f"Prepared by {s['prepared_by']}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f"Finance Statement {s['month_name']} {s['year']}")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)

    scope = (branch.name if branch else "All branches").replace(" ", "_")
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="Finance_Statement_{scope}_{s["month_name"]}_{s["year"]}.pdf"'
    )
    return response
