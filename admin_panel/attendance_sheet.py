"""An admin's Attendance Sheet: the same monthly grid as the Super Admin's Attendance Employees,
but only for the staff of the admin's own branch. Other admins are never shown.
The admin can view and change those staff members' days. (Built on super_admin/attendance_sheet.py.)
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.views.decorators.http import require_POST

from accounts.models import User
from super_admin.attendance_sheet import ADMIN_PAGES, grid_page, save_override, sheet_page


def admin_with_branch(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.user.role != User.ADMIN or not request.user.branch_id:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def _my_staff(user):
    """Only the staff of this admin's branch."""
    return User.objects.filter(role=User.STAFF, branch_id=user.branch_id).select_related("branch")


@admin_with_branch
def grid(request):
    return grid_page(request, _my_staff(request.user), ADMIN_PAGES)


@admin_with_branch
def person(request, user_id):
    return sheet_page(request, _my_staff(request.user), user_id, ADMIN_PAGES)


@admin_with_branch
@require_POST
def override(request):
    return save_override(request, _my_staff(request.user), ADMIN_PAGES)
