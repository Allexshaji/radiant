from datetime import date
from decimal import Decimal
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import ProtectedError, Q, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.access import ADMIN_ROLES, ADMIN_SECTIONS, STAFF_FEATURES, is_super_admin, staff_feature_states
from accounts.models import Branch, StaffFeatureSetting, User
from admin_panel.models import ReportSubmission
from packages.models import Customer, CustomerPackage
from staff_panel.models import DailyReport
from staff_panel.report_dates import chosen_report_date
from admin_panel.periods import chosen_period, in_period

from .forms import AdminAccountForm


def _money_totals(reports):
    """Adds up the money on these daily reports, the same way the admin dashboard does."""
    totals = {
        "revenue": Decimal("0.00"),
        "payments": Decimal("0.00"),
        "expenses": Decimal("0.00"),
        "walkins": 0,
        "reports": 0,
        "mismatches": 0,  # reports whose Revenue total and Payments total are not the same
    }
    for report in reports:
        revenue = report.total_revenue or Decimal("0.00")
        payments = report.total_payments or Decimal("0.00")
        totals["revenue"] += revenue
        totals["payments"] += payments
        if revenue != payments:
            totals["mismatches"] += 1
        totals["expenses"] += report.total_expenses or Decimal("0.00")
        totals["walkins"] += report.total_walkins or 0
        totals["reports"] += 1
    totals["net"] = totals["revenue"] - totals["expenses"]
    return totals


def super_admin_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_super_admin(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return login_required(wrapper)


def _is_last_active_super_admin(account):
    """True when this account is the only active Super Admin left. It must not be switched off, deleted or demoted."""
    if account.role != User.SUPER_ADMIN or not account.is_active:
        return False
    return not User.objects.filter(role=User.SUPER_ADMIN, is_active=True).exclude(pk=account.pk).exists()


def _access_summary(account):
    if account.role == User.SUPER_ADMIN:
        return "Full access"
    turned_off = len(account.blocked_sections or [])
    if turned_off == 0:
        return "All admin areas"
    return f"{len(ADMIN_SECTIONS) - turned_off} of {len(ADMIN_SECTIONS)} areas"


def _section_rows(selected):
    return [
        {"key": key, "label": label, "help": text, "checked": key in selected}
        for key, label, text in ADMIN_SECTIONS
    ]


@super_admin_required
def super_reports(request):
    """The Super Admin's own reports. Each one is for a branch, and that branch's totals include it."""
    context = {
        "branches": Branch.objects.order_by("name"),
        "reports": (
            DailyReport.objects.filter(staff=request.user)
            .select_related("branch")
            .order_by("-report_date", "-id")
        ),
        "today": timezone.localdate(),
    }
    return render(request, "super_admin/reports.html", context)


@super_admin_required
@require_POST
def super_report_create(request):
    """Make a report for one branch on one date. The date can be today or any day before it."""
    branch_id = request.POST.get("branch", "")
    branch = Branch.objects.filter(pk=int(branch_id)).first() if branch_id.isdigit() else None
    report_date, problem = chosen_report_date(request.POST)

    if branch is None:
        messages.error(request, "Choose a branch.")
        return redirect("super_reports")
    if problem:
        messages.error(request, problem)
        return redirect("super_reports")

    report = (
        DailyReport.objects.filter(staff=request.user, branch=branch, report_date=report_date)
        .order_by("-id")
        .first()
    )
    if report:
        messages.info(request, f"A report for {branch.name} on {report_date:%d %b %Y} already exists.")
    else:
        report = DailyReport.objects.create(
            staff=request.user,
            branch=branch,
            report_date=report_date,
            status=DailyReport.SUBMITTED,
        )
        messages.success(request, f"Report #{report.id} created for {branch.name} on {report_date:%d %b %Y}.")

    return redirect("admin_report_hub", report_id=report.id)


@super_admin_required
def super_dashboard(request):
    admins = User.objects.filter(role=User.ADMIN)
    states = staff_feature_states()

    # Branch filter: an empty value means every branch. An unknown value falls back to every branch.
    branches = list(Branch.objects.order_by("name"))
    selected = request.GET.get("branch", "")
    if selected not in {str(branch.pk) for branch in branches}:
        selected = ""
    selected_branch = next((branch for branch in branches if str(branch.pk) == selected), None)

    # A report counts toward the branch it was made for (DailyReport.branch), including the Super Admin's own.
    # The money summary covers the chosen period: this month unless the Period filter says otherwise.
    period = chosen_period(request.GET)
    all_reports = in_period(DailyReport.objects.all(), period)
    if selected_branch:
        money = _money_totals(all_reports.filter(branch=selected_branch))
        breakdown = []
    else:
        money = _money_totals(all_reports)
        # One row per branch, so the rows add up to the total.
        breakdown = [
            {"name": branch.name, **_money_totals(all_reports.filter(branch=branch))}
            for branch in branches
        ]

    context = {
        "branches": branches,
        "selected": selected,
        "scope_label": selected_branch.name if selected_branch else "All branches",
        "money": money,
        "breakdown": breakdown,
        "period": period,
        "admin_count": admins.count(),
        "active_admin_count": admins.filter(is_active=True).count(),
        "super_admin_count": User.objects.filter(role=User.SUPER_ADMIN, is_active=True).count(),
        "restricted_admin_count": sum(1 for account in admins if account.blocked_sections),
        "staff_count": User.objects.filter(role=User.STAFF, is_approved=True).count(),
        "pending_count": User.objects.filter(role=User.STAFF, is_approved=False).count(),
        "branch_count": Branch.objects.count(),
        "features": [
            {"label": label, "text": text, "enabled": states[key]}
            for key, label, text in STAFF_FEATURES
        ],
        "features_on": sum(1 for value in states.values() if value),
        "features_total": len(STAFF_FEATURES),
    }
    return render(request, "super_admin/dashboard.html", context)


@super_admin_required
def super_admin_list(request):
    accounts = User.objects.filter(role__in=ADMIN_ROLES).order_by("-role", "id")
    rows = [
        {
            "account": account,
            "is_self": account.pk == request.user.pk,
            "access": _access_summary(account),
        }
        for account in accounts
    ]
    return render(request, "super_admin/admins_list.html", {"rows": rows})


@super_admin_required
def super_admin_create(request):
    form = AdminAccountForm(request.POST or None, editing=False)

    if request.method == "POST" and form.is_valid():
        account = form.save(selected_sections=request.POST.getlist("sections"))
        messages.success(request, f"Account '{account.username}' was created.")
        return redirect("super_admin_list")

    if request.method == "POST":
        selected = set(request.POST.getlist("sections"))
    else:
        selected = {key for key, _label, _text in ADMIN_SECTIONS}

    return render(request, "super_admin/admin_form.html", {
        "form": form,
        "account": None,
        "is_self": False,
        "sections": _section_rows(selected),
    })


@super_admin_required
def super_admin_edit(request, user_id):
    account = get_object_or_404(User, pk=user_id, role__in=ADMIN_ROLES)
    is_self = account.pk == request.user.pk
    # Read before the form changes the account in memory during validation.
    original_role = account.role
    was_last_super = _is_last_active_super_admin(account)

    form = AdminAccountForm(request.POST or None, instance=account, editing=True, is_self=is_self)

    if request.method == "POST" and form.is_valid():
        demoting = original_role == User.SUPER_ADMIN and form.cleaned_data["role"] != User.SUPER_ADMIN
        if demoting and was_last_super:
            form.add_error("role", "At least one active Super Admin must remain.")
        else:
            password_changed = bool(form.cleaned_data.get("password"))
            account = form.save(selected_sections=request.POST.getlist("sections"))
            if is_self and password_changed:
                # Keeps the Super Admin signed in after changing their own password.
                update_session_auth_hash(request, account)
            messages.success(request, f"Account '{account.username}' was updated.")
            return redirect("super_admin_list")

    if request.method == "POST":
        selected = set(request.POST.getlist("sections"))
    else:
        selected = {key for key, _label, _text in ADMIN_SECTIONS if key not in (account.blocked_sections or [])}

    return render(request, "super_admin/admin_form.html", {
        "form": form,
        "account": account,
        "is_self": is_self,
        "sections": _section_rows(selected),
    })


@super_admin_required
@require_POST
def super_admin_toggle_active(request, user_id):
    account = get_object_or_404(User, pk=user_id, role__in=ADMIN_ROLES)

    if account.pk == request.user.pk:
        messages.error(request, "You cannot switch off your own account.")
    elif account.is_active and _is_last_active_super_admin(account):
        messages.error(request, "At least one active Super Admin must remain.")
    else:
        account.is_active = not account.is_active
        account.save(update_fields=["is_active"])
        state = "active" if account.is_active else "switched off"
        messages.success(request, f"Account '{account.username}' is now {state}.")
    return redirect("super_admin_list")


@super_admin_required
@require_POST
def super_admin_delete(request, user_id):
    account = get_object_or_404(User, pk=user_id, role__in=ADMIN_ROLES)

    if account.pk == request.user.pk:
        messages.error(request, "You cannot delete your own account.")
    elif _is_last_active_super_admin(account):
        messages.error(request, "At least one active Super Admin must remain.")
    else:
        username = account.username
        try:
            account.delete()
        except ProtectedError:
            messages.error(request, "This account has saved records, so it cannot be deleted. Switch it off instead.")
        else:
            messages.success(request, f"Account '{username}' was deleted.")
    return redirect("super_admin_list")


@super_admin_required
def staff_control(request):
    if request.method == "POST":
        chosen = set(request.POST.getlist("features"))
        for key, _label, _text in STAFF_FEATURES:
            StaffFeatureSetting.objects.update_or_create(key=key, defaults={"is_enabled": key in chosen})
        messages.success(request, "Staff module settings were saved.")
        return redirect("super_staff_control")

    states = staff_feature_states()
    features = [
        {"key": key, "label": label, "text": text, "enabled": states[key]}
        for key, label, text in STAFF_FEATURES
    ]
    return render(request, "super_admin/staff_control.html", {
        "features": features,
        "staff_count": User.objects.filter(role=User.STAFF, is_approved=True).count(),
    })


RECEIVED_SOURCES = [
    ("", "All"),
    ("admin", "Admin reports"),
    ("staff", "Staff reports"),
    ("super", "Created by Super Admin"),
]
RECEIVED_ORDERS = [("newest", "Newest first"), ("oldest", "Oldest first")]
RECEIVED_PAGE_SIZE = 30
# The ways customers pay: (PaymentSummary field, label, icon). The field + "_count" is the number of people.
PAYMENT_METHODS = [
    ("cash", "Cash", "fa-solid fa-money-bill-wave"),
    ("cheque", "Cheque", "fa-solid fa-money-check"),
    ("card", "Card", "fa-regular fa-credit-card"),
    ("gpay", "GPay / UPI", "fa-brands fa-google-pay"),
]


def _received_filters(request):
    """The Received Reports filters (From, Branch, From date, To date, Order) read from the GET,
    and the daily reports they select. Shared by Received Reports and its Payments page."""
    source = request.GET.get("source", "")
    if source not in dict(RECEIVED_SOURCES):
        source = ""
    order = request.GET.get("order", "newest")
    if order not in dict(RECEIVED_ORDERS):
        order = "newest"
    branches = Branch.objects.order_by("name")
    raw_branch = request.GET.get("branch", "")
    branch = branches.filter(pk=int(raw_branch)).first() if raw_branch.isdigit() else None
    # Report date range: From date and To date (both optional, both included).
    # From alone = that day onwards; To alone = up to that day. If From is after To they are swapped.
    def _date(name):
        try:
            return date.fromisoformat(request.GET.get(name, "").strip())
        except ValueError:
            return None

    date_from, date_to = _date("from"), _date("to")
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from

    # Every report is listed: all admin reports (sent or not), all staff reports, and the Super Admin's own.
    by_role = {"admin": User.ADMIN, "staff": User.STAFF, "super": User.SUPER_ADMIN}
    rows = DailyReport.objects.all()
    if source:
        rows = rows.filter(staff__role=by_role[source])
    if branch:
        rows = rows.filter(branch=branch)
    if date_from:
        rows = rows.filter(report_date__gte=date_from)
    if date_to:
        rows = rows.filter(report_date__lte=date_to)
    return {
        "source": source, "order": order, "branches": branches, "branch": branch, "raw_branch": raw_branch,
        "date_from": date_from, "date_to": date_to, "rows": rows,
    }


@super_admin_required
def received_payments(request):
    """Payments page, opened from the Payments card on Received Reports, with the same filters.

    For Cash, Cheque, Card and GPay: how many customers paid that way and how much came in,
    in total and for each branch.
    """
    f = _received_filters(request)
    rows = f["rows"]
    sums = {}
    for key, _label, _icon in PAYMENT_METHODS:
        sums[key] = Sum(f"payments__{key}")
        sums[f"{key}_count"] = Sum(f"payments__{key}_count")

    def _methods(values):
        methods = [
            {"key": key, "label": label, "icon": icon,
             "people": values[f"{key}_count"] or 0, "amount": values[key] or Decimal("0.00")}
            for key, label, icon in PAYMENT_METHODS
        ]
        return methods, sum(m["people"] for m in methods), sum((m["amount"] for m in methods), Decimal("0.00"))

    methods, people, amount = _methods(rows.aggregate(**sums))
    by_branch = []
    for b in f["branches"]:
        branch_rows = rows.filter(branch=b)
        if branch_rows.exists():
            b_methods, b_people, b_amount = _methods(branch_rows.aggregate(**sums))
            by_branch.append({"branch": b, "methods": b_methods, "people": b_people, "amount": b_amount,
                              "reports": branch_rows.count()})

    query = {k: v for k, v in (("source", f["source"]), ("branch", f["raw_branch"] if f["branch"] else ""),
                               ("from", f["date_from"].isoformat() if f["date_from"] else ""),
                               ("to", f["date_to"].isoformat() if f["date_to"] else "")) if v}
    return render(request, "super_admin/received_payments.html", {
        "methods": methods,
        "people": people,
        "amount": amount,
        "by_branch": by_branch,
        "report_count": rows.count(),
        "sources": RECEIVED_SOURCES,
        "branches": f["branches"],
        "source": f["source"],
        "selected_branch": f["branch"],
        "date_from": f["date_from"],
        "date_to": f["date_to"],
        "query": urlencode(query),
    })


@super_admin_required
def received_reports(request):
    """Every daily report that reached the Super Admin, in one list.

    Every admin report (sent to the Super Admin or not), every staff report and the
    Super Admin's own reports. Filter by who it came from, branch and a
    report date range (From - To). The list is shown branch by branch, with each branch's totals.
    "Received" is when it was sent (admins) or made (staff, Super Admin).
    """
    f = _received_filters(request)
    source, order, branches, branch, raw_branch = f["source"], f["order"], f["branches"], f["branch"], f["raw_branch"]
    date_from, date_to, rows = f["date_from"], f["date_to"], f["rows"]
    rows = rows.select_related("branch", "staff", "super_admin_submission", "super_admin_submission__sent_by").annotate(
        received_at=Coalesce("super_admin_submission__sent_at", "created_at"),
    )
    # Branch-wise: the rows come branch by branch (A to Z), newest or oldest first inside each branch.
    rows = rows.order_by("branch__name", "-received_at", "-id") if order == "newest" \
        else rows.order_by("branch__name", "received_at", "id")

    money = _money_totals(rows)

    # Massage packages, for the same dates and branch (the "From" filter does not apply to them):
    # New customers = customers added in the dates. Active packages = packages bought in the dates
    # that are still running today (not expired, not renewed), as on the Package Dashboard.
    customers = Customer.objects.all()
    packages = CustomerPackage.objects.filter(expiry_date__gte=timezone.localdate(), renewal__isnull=True)
    if branch:
        customers = customers.filter(branch=branch)
        packages = packages.filter(customer__branch=branch)
    if date_from:
        customers = customers.filter(created_at__date__gte=date_from)
        packages = packages.filter(purchase_date__gte=date_from)
    if date_to:
        customers = customers.filter(created_at__date__lte=date_to)
        packages = packages.filter(purchase_date__lte=date_to)
    money["new_customers"] = customers.count()
    money["active_packages"] = packages.count()
    # From the walk-ins of the same reports (all filters apply): treatments, new packages, regular massages.
    walkin_counts = rows.aggregate(
        treatments=Sum("walkins__treatment_count"),
        new_packages=Sum("walkins__package_count"),
        regular_massages=Sum("walkins__normal_massage_count"),
    )
    money.update({key: value or 0 for key, value in walkin_counts.items()})
    # The two cards link to the Customers and All Packages pages with the same branch and dates,
    # so clicking shows exactly the people behind the count.
    package_query = urlencode({k: v for k, v in (
        ("branch", branch.pk if branch else ""),
        ("from", date_from.isoformat() if date_from else ""),
        ("to", date_to.isoformat() if date_to else ""),
    ) if v})

    # Totals for each branch, shown on top of that branch's list.
    branch_totals = {
        b.pk: {"name": b.name, **_money_totals(rows.filter(branch=b))}
        for b in branches if rows.filter(branch=b).exists()
    }
    page = Paginator(rows, RECEIVED_PAGE_SIZE).get_page(request.GET.get("page"))
    # This page's reports, one group per branch: [{"branch", "totals", "reports"}].
    groups = []
    for report in page.object_list:
        if not groups or groups[-1]["branch"].pk != report.branch_id:
            groups.append({"branch": report.branch, "totals": branch_totals[report.branch_id], "reports": []})
        # Revenue and Payments should match; the difference is shown in red when they do not.
        report.money_difference = abs(report.total_revenue - report.total_payments)
        groups[-1]["reports"].append(report)
    query = {k: v for k, v in (("source", source), ("branch", raw_branch if branch else ""),
                               ("from", date_from.isoformat() if date_from else ""),
                               ("to", date_to.isoformat() if date_to else ""),
                               ("order", order if order != "newest" else "")) if v}
    return render(request, "super_admin/received_reports.html", {
        "page": page,
        "money": money,
        "sources": RECEIVED_SOURCES,
        "orders": RECEIVED_ORDERS,
        "branches": branches,
        "source": source,
        "order": order,
        "selected_branch": branch,
        "date_from": date_from,
        "date_to": date_to,
        "groups": groups,
        "package_query": package_query,
        "query": urlencode(query),
    })


@super_admin_required
@require_POST
def review_report(request, submission_id):
    """Approve or reject a daily report that an admin sent.

    Approve sets the report to APPROVED: the admin can no longer change or delete it.
    Reject sets it to REJECTED and needs a reason, which the admin sees on the report.
    """
    submission = get_object_or_404(
        ReportSubmission.objects.select_related("report"),
        id=submission_id,
    )
    report = submission.report
    # Back to the Received Reports page with the same filters.
    back = request.POST.get("next", "")
    if not (back.startswith("/") and not back.startswith("//")):
        back = reverse("super_received_reports")
    action = request.POST.get("action")
    note = request.POST.get("note", "").strip()

    if action == "approve":
        report.status = DailyReport.APPROVED
        submission.review_note = ""
        messages.success(request, f"Report #{report.id} approved.")
    elif action == "reject":
        if not note:
            messages.error(request, f"Write a reason before rejecting report #{report.id}.")
            return redirect(back)
        report.status = DailyReport.REJECTED
        submission.review_note = note
        messages.success(request, f"Report #{report.id} rejected. The admin can fix it and send it again.")
    else:
        messages.error(request, "Unknown action.")
        return redirect(back)

    submission.reviewed_at = timezone.now()
    with transaction.atomic():
        report.save(update_fields=["status", "updated_at"])
        submission.save(update_fields=["review_note", "reviewed_at"])

    return redirect(back)


def _staff_areas_text(account):
    """How many staff areas this staff member may open, e.g. '4 of 5 areas'."""
    turned_off = sum(1 for key, _label, _text in STAFF_FEATURES if key in (account.blocked_sections or []))
    return f"{len(STAFF_FEATURES) - turned_off} of {len(STAFF_FEATURES)} areas"


@super_admin_required
def staff_access(request):
    """List of approved staff, with how many areas each one may open."""
    accounts = (
        User.objects.filter(role=User.STAFF, is_approved=True)
        .select_related("branch")
        .order_by("branch__name", "full_name", "username")
    )
    rows = [
        {
            "account": account,
            "areas_text": _staff_areas_text(account),
            "restricted": any(key in (account.blocked_sections or []) for key, _l, _t in STAFF_FEATURES),
        }
        for account in accounts
    ]
    return render(request, "super_admin/staff_access.html", {"rows": rows})


@super_admin_required
def staff_access_edit(request, user_id):
    """Choose which staff areas one staff member may open. Areas not ticked are stored as blocked."""
    account = get_object_or_404(User, id=user_id, role=User.STAFF, is_approved=True)

    if request.method == "POST":
        selected = set(request.POST.getlist("areas"))
        account.blocked_sections = [key for key, _label, _text in STAFF_FEATURES if key not in selected]
        account.save(update_fields=["blocked_sections"])
        messages.success(request, f"Access for {account.full_name or account.username} was saved.")
        return redirect("super_staff_access")

    blocked = set(account.blocked_sections or [])
    states = staff_feature_states()
    areas = [
        {
            "key": key,
            "label": label,
            "text": text,
            "allowed": key not in blocked,
            "globally_on": states[key],
        }
        for key, label, text in STAFF_FEATURES
    ]
    return render(request, "super_admin/staff_access_edit.html", {"account": account, "areas": areas})
