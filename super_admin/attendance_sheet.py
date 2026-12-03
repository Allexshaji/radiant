"""Attendance Employees: every staff member and admin, and a monthly attendance sheet for each.

The list shows everyone (staff and admins, active or not) with today's status.
Opening one person shows a sheet for the chosen month and year, one row per day:
- Checked in: green tick, with the first check-in time (and the last check-out time).
- Leave: an approved leave on that day, marked Paid or Unpaid (as in Salary Management).
- Not checked in: a past working day with no check-in and no leave, in red.
- Sunday: the weekly off day (not counted as a missed day).
- Days still to come, and days before the person joined, are left blank.
"""
from datetime import date, timedelta

from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from accounts.models import Branch, User
from admin_panel.payroll import is_paid_leave, month_range
from admin_panel.periods import MONTH_NAMES
from staff_panel.models import Attendance, LeaveApplication

from .views import super_admin_required

ROLE_FILTERS = [("", "Everyone"), ("staff", "Staff"), ("admin", "Admins")]

# What each kind of day looks like: (label, row colour, badge colour).
CHECKED_IN, LEAVE_PAID, LEAVE_UNPAID, MISSED, SUNDAY, UPCOMING, NOT_JOINED = (
    "checked_in", "leave_paid", "leave_unpaid", "missed", "sunday", "upcoming", "not_joined",
)


def _employees():
    return User.objects.filter(role__in=[User.STAFF, User.ADMIN]).select_related("branch")


def _local_time(moment):
    return timezone.localtime(moment) if moment else None


def _day_records(person, first, last):
    """{date: (first check-in, last check-out, half day?)} for the person's attendance in the dates."""
    records = {}
    shifts = Attendance.objects.filter(staff=person, date__gte=first, date__lte=last).prefetch_related("activities")
    for shift in shifts:
        ins = [a.timestamp for a in shift.activities.all() if a.activity_type == "check_in"]
        outs = [a.timestamp for a in shift.activities.all() if a.activity_type == "check_out"]
        if shift.check_in:
            ins.append(shift.check_in)
        if shift.check_out:
            outs.append(shift.check_out)
        if not ins:
            continue
        check_in, check_out, half = records.get(shift.date, (None, None, False))
        first_in = min([t for t in [check_in, *ins] if t])
        last_out = max([t for t in [check_out, *outs] if t], default=None)
        records[shift.date] = (first_in, last_out, half or shift.status == Attendance.HALF_DAY)
    return records


def _day_leaves(person, first, last):
    """{date: approved leave} for every day an approved leave covers in the dates."""
    days = {}
    leaves = LeaveApplication.objects.filter(
        staff=person, status="approved", start_date__lte=last, end_date__gte=first,
    ).select_related("leave_type")
    for leave in leaves:
        day = max(leave.start_date, first)
        while day <= min(leave.end_date, last):
            # Paid leave wins over unpaid on the same day, as in Salary Management.
            if day not in days or is_paid_leave(leave.leave_type):
                days[day] = leave
            day += timedelta(days=1)
    return days


def today_status(person, today):
    """(label, kind) for the list page."""
    if _day_records(person, today, today):
        return "Checked in", CHECKED_IN
    leave = _day_leaves(person, today, today).get(today)
    if leave:
        return "On leave", LEAVE_PAID if is_paid_leave(leave.leave_type) else LEAVE_UNPAID
    if today.weekday() == 6:
        return "Sunday", SUNDAY
    return "Not checked in", MISSED


@super_admin_required
def employee_list(request):
    role = request.GET.get("role", "")
    if role not in dict(ROLE_FILTERS):
        role = ""
    raw_branch = request.GET.get("branch", "")
    branch = Branch.objects.filter(pk=int(raw_branch)).first() if raw_branch.isdigit() else None
    query = request.GET.get("q", "").strip()

    people = _employees()
    if role:
        people = people.filter(role=User.STAFF if role == "staff" else User.ADMIN)
    if branch:
        people = people.filter(branch=branch)
    if query:
        people = people.filter(
            Q(full_name__icontains=query) | Q(first_name__icontains=query) | Q(last_name__icontains=query)
            | Q(username__icontains=query) | Q(email__icontains=query)
        )
    today = timezone.localdate()
    rows = []
    for person in people.order_by("role", "branch__name", "full_name", "username"):
        label, kind = today_status(person, today)
        rows.append({"person": person, "status": label, "kind": kind})
    return render(request, "super_admin/attendance_employees.html", {
        "rows": rows,
        "role": role,
        "role_filters": ROLE_FILTERS,
        "branches": Branch.objects.order_by("name"),
        "selected_branch": branch,
        "query": query,
        "counts": {
            "people": len(rows),
            "checked_in": sum(1 for r in rows if r["kind"] == CHECKED_IN),
            "leave": sum(1 for r in rows if r["kind"] in (LEAVE_PAID, LEAVE_UNPAID)),
            "missed": sum(1 for r in rows if r["kind"] == MISSED),
        },
    })


@super_admin_required
def employee_sheet(request, user_id):
    person = get_object_or_404(_employees(), pk=user_id)
    today = timezone.localdate()
    raw_year, raw_month = str(request.GET.get("year", "")), str(request.GET.get("month", ""))
    year = int(raw_year) if raw_year.isdigit() and 2000 <= int(raw_year) <= today.year + 1 else today.year
    month = int(raw_month) if raw_month.isdigit() and 1 <= int(raw_month) <= 12 else today.month
    first, last = month_range(date(year, month, 1))

    records = _day_records(person, first, last)
    leaves = _day_leaves(person, first, last)
    joined = timezone.localtime(person.date_joined).date() if person.date_joined else None

    days = []
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        record = records.get(day)
        leave = leaves.get(day)
        row = {"date": day, "check_in": None, "check_out": None, "half_day": False, "leave": leave, "note": ""}
        if record:
            row.update(kind=CHECKED_IN, check_in=_local_time(record[0]), check_out=_local_time(record[1]),
                       half_day=record[2])
            if leave:
                row["note"] = f"Also on leave: {leave.leave_type.name}"
        elif leave:
            row["kind"] = LEAVE_PAID if is_paid_leave(leave.leave_type) else LEAVE_UNPAID
        elif day > today:
            row["kind"] = UPCOMING
        elif joined and day < joined:
            row["kind"] = NOT_JOINED
        elif day.weekday() == 6:
            row["kind"] = SUNDAY
        else:
            row["kind"] = MISSED
        days.append(row)

    first_year = min(joined.year if joined else today.year, today.year)
    return render(request, "super_admin/attendance_sheet.html", {
        "person": person,
        "days": days,
        "year": year,
        "month": month,
        "month_name": MONTH_NAMES[month - 1],
        "year_choices": list(range(today.year, first_year - 1, -1)),
        "month_choices": list(enumerate(MONTH_NAMES, start=1)),
        "summary": {
            "checked_in": sum(1 for d in days if d["kind"] == CHECKED_IN),
            "leave_paid": sum(1 for d in days if d["kind"] == LEAVE_PAID),
            "leave_unpaid": sum(1 for d in days if d["kind"] == LEAVE_UNPAID),
            "missed": sum(1 for d in days if d["kind"] == MISSED),
        },
    })
