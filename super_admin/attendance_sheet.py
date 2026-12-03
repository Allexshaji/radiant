"""Attendance Employees: a monthly attendance grid of every staff member and admin.

One row per person, one column per day of the chosen month. Each cell is worked out like this:
- Present (green tick): the person checked in that day. The first check-in time shows under the tick.
- Leave: an approved leave covers that day, marked Paid (PL) or Unpaid (UL), as in Salary Management.
- Absent (red cross): a past working day with no check-in and no leave.
- Sunday: the weekly off day, not counted as absent.
- Days still to come, and days before the person joined, stay empty.
The Super Admin (everyone) and each admin (only the staff of their own branch, no admins) can
click any cell and set it to Present, Absent, Paid leave or Unpaid leave.
That correction (AttendanceOverride) wins over the automatic value and shows "edited".
"Automatic" removes the correction again. Opening a name shows that person's day-by-day sheet.
"""
from datetime import date, timedelta

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Branch, User
from admin_panel.models import AttendanceOverride
from admin_panel.payroll import is_paid_leave, month_range
from admin_panel.periods import MONTH_NAMES
from staff_panel.models import Attendance, LeaveApplication

from .views import super_admin_required

ROLE_FILTERS = [("", "Everyone"), ("staff", "Staff"), ("admin", "Admins")]

CHECKED_IN, LEAVE_PAID, LEAVE_UNPAID, MISSED, SUNDAY, UPCOMING, NOT_JOINED = (
    "checked_in", "leave_paid", "leave_unpaid", "missed", "sunday", "upcoming", "not_joined",
)
# An override's status -> the kind of day it shows.
OVERRIDE_KINDS = {
    AttendanceOverride.PRESENT: CHECKED_IN,
    AttendanceOverride.ABSENT: MISSED,
    AttendanceOverride.LEAVE_PAID: LEAVE_PAID,
    AttendanceOverride.LEAVE_UNPAID: LEAVE_UNPAID,
}


def _employees():
    return User.objects.filter(role__in=[User.STAFF, User.ADMIN]).select_related("branch")


def _month(params, today):
    raw_year, raw_month = str(params.get("year", "")), str(params.get("month", ""))
    year = int(raw_year) if raw_year.isdigit() and 2000 <= int(raw_year) <= today.year + 1 else today.year
    month = int(raw_month) if raw_month.isdigit() and 1 <= int(raw_month) <= 12 else today.month
    return year, month


def _day_records(people, first, last):
    """{(person id, date): (first check-in, last check-out, half day?)} from check-ins in the dates."""
    records = {}
    shifts = Attendance.objects.filter(staff__in=people, date__gte=first, date__lte=last).prefetch_related("activities")
    for shift in shifts:
        ins = [a.timestamp for a in shift.activities.all() if a.activity_type == "check_in"]
        outs = [a.timestamp for a in shift.activities.all() if a.activity_type == "check_out"]
        if shift.check_in:
            ins.append(shift.check_in)
        if shift.check_out:
            outs.append(shift.check_out)
        if not ins:
            continue
        key = (shift.staff_id, shift.date)
        check_in, check_out, half = records.get(key, (None, None, False))
        records[key] = (
            min(t for t in [check_in, *ins] if t),
            max([t for t in [check_out, *outs] if t], default=None),
            half or shift.status == Attendance.HALF_DAY,
        )
    return records


def _day_leaves(people, first, last):
    """{(person id, date): approved leave} for every day an approved leave covers in the dates."""
    days = {}
    leaves = LeaveApplication.objects.filter(
        staff__in=people, status="approved", start_date__lte=last, end_date__gte=first,
    ).select_related("leave_type")
    for leave in leaves:
        day = max(leave.start_date, first)
        while day <= min(leave.end_date, last):
            key = (leave.staff_id, day)
            # Paid leave wins over unpaid on the same day, as in Salary Management.
            if key not in days or is_paid_leave(leave.leave_type):
                days[key] = leave
            day += timedelta(days=1)
    return days


def month_cells(people, first, last, today):
    """{person id: [one cell per day]} for these people and dates. Used by the grid and the sheet."""
    people = list(people)
    records = _day_records(people, first, last)
    leaves = _day_leaves(people, first, last)
    overrides = {
        (o.staff_id, o.date): o
        for o in AttendanceOverride.objects.filter(staff__in=people, date__gte=first, date__lte=last)
    }
    result = {}
    for person in people:
        joined = timezone.localtime(person.date_joined).date() if person.date_joined else None
        cells = []
        day = first
        while day <= last:
            key = (person.pk, day)
            record, leave, override = records.get(key), leaves.get(key), overrides.get(key)
            cell = {"date": day, "check_in": None, "check_out": None, "half_day": False,
                    "leave": leave, "override": override, "note": ""}
            # The automatic value first...
            if record:
                cell.update(auto=CHECKED_IN, check_in=timezone.localtime(record[0]),
                            check_out=timezone.localtime(record[1]) if record[1] else None, half_day=record[2])
                if leave:
                    cell["note"] = f"Also on leave: {leave.leave_type.name}"
            elif leave:
                cell["auto"] = LEAVE_PAID if is_paid_leave(leave.leave_type) else LEAVE_UNPAID
            elif day > today:
                cell["auto"] = UPCOMING
            elif joined and day < joined:
                cell["auto"] = NOT_JOINED
            elif day.weekday() == 6:
                cell["auto"] = SUNDAY
            else:
                cell["auto"] = MISSED
            # ...then the Super Admin's correction, if any.
            cell["kind"] = OVERRIDE_KINDS[override.status] if override else cell["auto"]
            cells.append(cell)
            day += timedelta(days=1)
        result[person.pk] = cells
    return result


def _summary(cells):
    return {
        "checked_in": sum(1 for c in cells if c["kind"] == CHECKED_IN),
        "leave_paid": sum(1 for c in cells if c["kind"] == LEAVE_PAID),
        "leave_unpaid": sum(1 for c in cells if c["kind"] == LEAVE_UNPAID),
        "missed": sum(1 for c in cells if c["kind"] == MISSED),
    }


def _choices(today, earliest_year):
    return {
        "year_choices": list(range(today.year, min(earliest_year, today.year) - 1, -1)),
        "month_choices": list(enumerate(MONTH_NAMES, start=1)),
        "override_choices": AttendanceOverride.STATUS_CHOICES,
    }


# URL names and base page for each side: the Super Admin (everyone) and an admin (own branch staff).
SUPER_PAGES = {
    "base_template": "super_admin/base.html",
    "grid_url": "super_attendance_employees",
    "sheet_url": "super_attendance_sheet",
    "override_url": "super_attendance_override",
    "show_scope_filters": True,
}
ADMIN_PAGES = {
    "base_template": "admin_panel/admin_base.html",
    "grid_url": "admin_attendance_sheet_grid",
    "sheet_url": "admin_attendance_sheet_person",
    "override_url": "admin_attendance_override",
    "show_scope_filters": False,
}


def grid_page(request, people, pages):
    """The monthly grid for these people. With show_scope_filters, Role and Branch filters too."""
    today = timezone.localdate()
    year, month = _month(request.GET, today)
    first, last = month_range(date(year, month, 1))
    role = request.GET.get("role", "") if pages["show_scope_filters"] else ""
    if role not in dict(ROLE_FILTERS):
        role = ""
    raw_branch = request.GET.get("branch", "") if pages["show_scope_filters"] else ""
    branch = Branch.objects.filter(pk=int(raw_branch)).first() if raw_branch.isdigit() else None
    query = request.GET.get("q", "").strip()

    if role:
        people = people.filter(role=User.STAFF if role == "staff" else User.ADMIN)
    if branch:
        people = people.filter(branch=branch)
    if query:
        people = people.filter(
            Q(full_name__icontains=query) | Q(first_name__icontains=query) | Q(last_name__icontains=query)
            | Q(username__icontains=query) | Q(email__icontains=query)
        )
    people = list(people.order_by("full_name", "username"))
    cells = month_cells(people, first, last, today)
    rows = [{"person": p, "cells": cells[p.pk], "summary": _summary(cells[p.pk])} for p in people]

    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    earliest = min((p.date_joined.year for p in people if p.date_joined), default=today.year)
    return render(request, "super_admin/attendance_employees.html", {
        **pages,
        "rows": rows,
        "days": days,
        "today": today,
        "working_days": sum(1 for d in days if d.weekday() != 6),
        "year": year,
        "month": month,
        "month_name": MONTH_NAMES[month - 1],
        "role": role,
        "role_filters": ROLE_FILTERS,
        "branches": Branch.objects.order_by("name"),
        "selected_branch": branch,
        "query": query,
        **_choices(today, earliest),
    })


def sheet_page(request, people, user_id, pages):
    """One person's month, day by day, with check-in and check-out times."""
    person = get_object_or_404(people, pk=user_id)
    today = timezone.localdate()
    year, month = _month(request.GET, today)
    first, last = month_range(date(year, month, 1))
    cells = month_cells([person], first, last, today)[person.pk]
    joined_year = person.date_joined.year if person.date_joined else today.year
    return render(request, "super_admin/attendance_sheet.html", {
        **pages,
        "person": person,
        "days": cells,
        "year": year,
        "month": month,
        "month_name": MONTH_NAMES[month - 1],
        "summary": _summary(cells),
        **_choices(today, joined_year),
    })


def save_override(request, people, pages):
    """Save, change or remove a correction for one person's day. Only people in `people` can be changed."""
    back = request.POST.get("next", "")
    if not (back.startswith("/") and not back.startswith("//")):
        back = reverse(pages["grid_url"])
    raw_staff = str(request.POST.get("staff", ""))
    person = people.filter(pk=int(raw_staff)).first() if raw_staff.isdigit() else None
    try:
        day = date.fromisoformat(request.POST.get("date", ""))
    except ValueError:
        day = None
    if person is None or day is None:
        messages.error(request, "Could not find that person or day.")
        return redirect(back)

    status = request.POST.get("status", "")
    name = person.full_name or person.get_full_name() or person.username
    if status == "auto":
        AttendanceOverride.objects.filter(staff=person, date=day).delete()
        messages.success(request, f"{name}, {day:%d %b %Y}: back to automatic.")
    elif status in dict(AttendanceOverride.STATUS_CHOICES):
        AttendanceOverride.objects.update_or_create(
            staff=person, date=day,
            defaults={"status": status, "note": request.POST.get("note", "").strip()[:255], "changed_by": request.user},
        )
        messages.success(request, f"{name}, {day:%d %b %Y}: set to {dict(AttendanceOverride.STATUS_CHOICES)[status]}.")
    else:
        messages.error(request, "Choose what to mark the day as.")
    return redirect(back)


# --- The Super Admin: every staff member and admin --------------------------------------------

@super_admin_required
def employee_list(request):
    return grid_page(request, _employees(), SUPER_PAGES)


@super_admin_required
def employee_sheet(request, user_id):
    return sheet_page(request, _employees(), user_id, SUPER_PAGES)


@super_admin_required
@require_POST
def set_override(request):
    return save_override(request, _employees(), SUPER_PAGES)


# --- A person's own attendance history (staff Attendance page, admin My Attendance page) ------

def own_month_context(person, params):
    """The person's own month, day by day, for ?month= and ?year= (default this month). Read only.

    Same rules as the sheets above (check-ins, approved leave, the Super Admin's or admin's changes),
    plus where they checked in that day.
    """
    today = timezone.localdate()
    year, month = _month(params, today)
    first, last = month_range(date(year, month, 1))
    cells = month_cells([person], first, last, today)[person.pk]
    places = {}
    shifts = Attendance.objects.filter(staff=person, date__gte=first, date__lte=last).prefetch_related("activities")
    for shift in shifts:
        checkin = shift.latest_checkin
        if checkin is not None:
            places[shift.date] = checkin.location_text
    for cell in cells:
        cell["place"] = places.get(cell["date"], "")
    joined_year = person.date_joined.year if person.date_joined else today.year
    choices = _choices(today, joined_year)
    return {
        "month_rows": list(reversed([c for c in cells if c["kind"] != UPCOMING])),  # newest day first
        "month_summary": _summary(cells),
        "sheet_year": year,
        "sheet_month": month,
        "sheet_month_name": MONTH_NAMES[month - 1],
        "sheet_year_choices": choices["year_choices"],
        "sheet_month_choices": choices["month_choices"],
    }
