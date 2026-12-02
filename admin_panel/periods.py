"""The time period a dashboard's money summary covers, chosen with the Year and Month filters.

The default is the current year and the current month, so the totals start again from zero
on the 1st of every month without anyone doing anything. "All months" shows a whole year,
and "All time" every report. Used by the admin dashboard and the Super Admin dashboard.
"""
from datetime import date

from django.utils import timezone

from .payroll import month_range

ALL = "all"
MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _years(today):
    """Years to offer: from the first daily report's year (or this year) up to this year, newest first."""
    from staff_panel.models import DailyReport

    first = DailyReport.objects.order_by("report_date").values_list("report_date", flat=True).first()
    start = min(first.year, today.year) if first else today.year
    return list(range(today.year, start - 1, -1))


def chosen_period(params):
    """Read ?year= and ?month= from a request's GET.

    year: a year, or "all" for all time. month: 1-12, or "all" for the whole year.
    Missing or unreadable values fall back to the current year and month.
    Returns a dict with year, month, label, start and end dates (None for all time),
    and the choices for the two dropdowns.
    """
    today = timezone.localdate()
    years = _years(today)

    raw_year = str(params.get("year", today.year))
    if raw_year == ALL:
        year = ALL
    else:
        year = int(raw_year) if raw_year.isdigit() and 2000 <= int(raw_year) <= today.year + 1 else today.year
        if year not in years:
            years = sorted(set(years) | {year}, reverse=True)

    raw_month = str(params.get("month", today.month))
    if raw_month == ALL:
        month = ALL
    else:
        month = int(raw_month) if raw_month.isdigit() and 1 <= int(raw_month) <= 12 else today.month

    if year == ALL:
        start = end = None
        label = "All time"
        month = ALL
    elif month == ALL:
        start, end = date(year, 1, 1), date(year, 12, 31)
        label = f"Year {year}"
    else:
        start, end = month_range(date(year, month, 1))
        label = f"{MONTH_NAMES[month - 1]} {year}"

    is_current = start == date(today.year, today.month, 1) and month != ALL
    return {
        "year": year,
        "month": month,
        "label": f"This month · {label}" if is_current else label,
        "start": start,
        "end": end,
        "year_choices": years,
        "month_choices": list(enumerate(MONTH_NAMES, start=1)),
    }


def in_period(reports, period):
    """Only the daily reports whose report date falls in the period."""
    if period["start"] is None:
        return reports
    return reports.filter(report_date__gte=period["start"], report_date__lte=period["end"])
