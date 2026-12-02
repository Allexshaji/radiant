"""The time period a dashboard's money summary covers, chosen with the Period filter.

The default is this month, so the totals start again from zero on the 1st of every month
without anyone doing anything. Used by the admin dashboard and the Super Admin dashboard.
"""
from datetime import date, timedelta

from django.utils import timezone

from .payroll import month_range, parse_month

THIS_MONTH = "this_month"
LAST_MONTH = "last_month"
MONTH = "month"          # a month picked in the month box
THIS_YEAR = "this_year"
ALL_TIME = "all"

PERIOD_CHOICES = [
    (THIS_MONTH, "This Month"),
    (LAST_MONTH, "Last Month"),
    (MONTH, "Choose a month"),
    (THIS_YEAR, "This Year"),
    (ALL_TIME, "All Time"),
]


def chosen_period(params):
    """Read ?period= and ?month= from a request's GET.

    Returns a dict: key, label (for the page), start and end dates (None for All Time),
    and month (the value for the month box, 'YYYY-MM').
    """
    today = timezone.localdate()
    key = params.get("period", THIS_MONTH)
    picked = parse_month(params.get("month", ""))
    if key == MONTH and picked is None:
        key = THIS_MONTH
    if key not in dict(PERIOD_CHOICES):
        key = THIS_MONTH

    if key == THIS_MONTH:
        start, end = month_range(today)
        label = f"This month · {start:%B %Y}"
    elif key == LAST_MONTH:
        start, end = month_range(today.replace(day=1) - timedelta(days=1))
        label = f"Last month · {start:%B %Y}"
    elif key == MONTH:
        start, end = month_range(picked)
        label = f"{start:%B %Y}"
    elif key == THIS_YEAR:
        start, end = date(today.year, 1, 1), date(today.year, 12, 31)
        label = f"This year · {today.year}"
    else:
        start = end = None
        label = "All time"

    return {
        "key": key,
        "label": label,
        "start": start,
        "end": end,
        "month": (start if key in (THIS_MONTH, LAST_MONTH, MONTH) else today).strftime("%Y-%m"),
        "choices": PERIOD_CHOICES,
    }


def in_period(reports, period):
    """Only the daily reports whose report date falls in the period."""
    if period["start"] is None:
        return reports
    return reports.filter(report_date__gte=period["start"], report_date__lte=period["end"])
