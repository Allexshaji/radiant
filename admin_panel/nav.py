"""The admin sidebar, described as data so every admin and super admin page builds it the same way.

Each item: (section, label, icon, url name, url names that light it up).
A section of None is always shown. Otherwise the item is shown only when
the user's permissions allow that section (see accounts.access).
"""
from django.urls import reverse

# Every page of an admin's own daily reports. The sidebar item stays lit on all of them.
MY_REPORT_PAGES = [
    "admin_report_dashboard", "admin_reports_add", "admin_create_report", "admin_report_hub",
    "admin_delete_report", "admin_send_report", "admin_add_walkins", "admin_add_revenues",
    "admin_add_expenses", "admin_edit_walkins", "admin_edit_revenue", "admin_edit_expenses",
    "admin_reports_history", "admin_walkins_history", "admin_revenue_history",
    "admin_expenses_history", "admin_view_expense_report", "admin_delete_expense_report",
]

# An admin's "My Reports" (the list) and "Create Report" (the page with the create form) light up separately.
CREATE_REPORT_PAGES = ["admin_reports_add", "admin_create_report"]
MY_REPORT_LIST_PAGES = [name for name in MY_REPORT_PAGES if name not in CREATE_REPORT_PAGES]

# Every page of an admin's own work. The sidebar item stays lit on all of them.
MY_WORK_ATTENDANCE_PAGES = ["admin_my_attendance"]
MY_WORK_LEAVE_PAGES = ["admin_my_leave", "admin_my_apply_leave", "admin_my_leave_detail"]
MY_WORK_PROFILE_PAGES = ["admin_my_profile", "admin_my_profile_edit"]

NAV_GROUPS = [  # (heading, items)
    (None, [
        (None, "Dashboard", "fa-solid fa-chart-pie", "admin_dashboard", ["admin_dashboard"]),
    ]),
    ("My Work", [
        ("my_attendance", "My Attendance", "fa-solid fa-user-check", "admin_my_attendance",
         MY_WORK_ATTENDANCE_PAGES),
        ("my_leave", "My Leave", "fa-solid fa-umbrella-beach", "admin_my_leave", MY_WORK_LEAVE_PAGES),
        ("my_salary", "My Salary", "fa-solid fa-wallet", "admin_my_salary", ["admin_my_salary"]),
        ("my_profile", "My Profile", "fa-solid fa-id-badge", "admin_my_profile", MY_WORK_PROFILE_PAGES),
        ("my_reports", "My Reports", "fa-solid fa-folder-open", "admin_report_dashboard", MY_REPORT_LIST_PAGES),
        ("my_reports", "Create Report", "fa-solid fa-file-circle-plus", "admin_reports_add", CREATE_REPORT_PAGES),
    ]),
    ("Super Admin", [
        ("super_admin", "Super Dashboard", "fa-solid fa-crown", "super_dashboard", ["super_dashboard"]),
        ("super_admin", "Add Branch", "fa-solid fa-plus", "branch_create", ["branch_create"]),
        ("super_admin", "Received Reports", "fa-solid fa-inbox", "super_received_reports",
         ["super_received_reports", "super_received_payments"]),
        ("super_admin", "Create Reports", "fa-solid fa-file-circle-plus", "super_reports",
         ["super_reports"]),
        ("super_admin", "My Reports", "fa-solid fa-pen-to-square", "admin_reports_add", MY_REPORT_PAGES),
        ("super_admin", "Download Report", "fa-solid fa-file-pdf", "super_download_report",
         ["super_download_report", "super_monthly_cost_add", "super_monthly_cost_delete"]),
        ("super_admin", "Attendance Employees", "fa-solid fa-calendar-check", "super_attendance_employees",
         ["super_attendance_employees", "super_attendance_sheet", "super_attendance_override"]),
    ]),
    ("Admin Work", [
        ("super_admin", "Admin Leave", "fa-solid fa-envelope-open", "super_admin_admin_leave",
         ["super_admin_admin_leave"]),
        ("super_admin", "Admin Reports", "fa-solid fa-file-pen", "super_admin_reports",
         ["super_admin_reports"]),
        ("super_admin", "Add Admin", "fa-solid fa-user-plus", "super_admin_create", ["super_admin_create"]),
        ("super_admin", "Admin Accounts", "fa-solid fa-user-gear", "super_admin_list",
         ["super_admin_list", "super_admin_edit"]),
    ]),
    ("Staff", [
        ("staff", "Pending Approvals", "fa-solid fa-user-clock", "pending_staff_approval",
         ["pending_staff_approval", "approve_staff"]),
        ("staff", "All Staff", "fa-solid fa-users", "all_staff", ["all_staff", "edit_staff", "delete_staff"]),
        ("super_admin", "Staff Control", "fa-solid fa-sliders", "super_staff_control",
         ["super_staff_control", "super_staff_access", "super_staff_access_edit"]),
        # Admins only: the Super Admin uses "Attendance Employees" instead.
        ("staff_attendance", "Attendance Sheet", "fa-solid fa-table-cells", "admin_attendance_sheet_grid",
         ["admin_attendance_sheet_grid", "admin_attendance_sheet_person", "admin_attendance_override"]),
        ("staff_attendance", "Staff Attendance", "fa-solid fa-calendar-check", "all_staff_attendance",
         ["all_staff_attendance", "staff_attendance_history"]),
        # Admins: "Staff Reports View". The Super Admin: one "Staff Reports" page instead.
        ("admin_reports", "Staff Reports View", "fa-solid fa-chart-column", "all_staff_reports_view",
         ["all_staff_reports_view", "single_staff_reports"]),
        ("super_admin", "Staff Reports", "fa-solid fa-file-circle-check", "super_staff_reports",
         ["super_staff_reports"]),
        ("requirements", "Requirements", "fa-solid fa-clipboard-list", "admin_requirements",
         ["admin_requirements", "admin_approve_requirement"]),
    ]),
    ("Leave", [
        ("leave", "Leave Dashboard", "fa-solid fa-calendar-days", "admin_leave_dashboard",
         ["admin_leave_dashboard", "admin_review_leave"]),
        ("leave", "Leave Requests", "fa-solid fa-envelope-open-text", "all_leave_requests", ["all_leave_requests"]),
        ("leave", "Leave Policies", "fa-solid fa-tags", "leavetype_list",
         ["leavetype_list", "leavetype_create", "leavetype_edit", "leavetype_delete"]),
    ]),
    ("Massage Packages", [
        ("packages", "Package Dashboard", "fa-solid fa-spa", "package_dashboard", ["package_dashboard"]),
        ("packages", "Customers", "fa-solid fa-user-group", "customer_list",
         ["customer_list", "customer_add", "customer_detail", "customer_edit", "customer_package_add"]),
        ("packages", "All Packages", "fa-solid fa-address-book", "package_list",
         ["package_list", "package_add", "package_detail", "package_edit", "package_delete",
          "package_renew", "package_visit_add", "package_visit_undo", "package_visit_delete"]),
        ("packages", "Expiry Alerts", "fa-solid fa-bell", "package_alerts",
         ["package_alerts", "package_mark_called"]),
        ("packages", "Renewal Follow-up", "fa-solid fa-phone-volume", "package_follow_ups",
         ["package_follow_ups", "package_follow_up"]),
        ("packages", "Renewal History", "fa-solid fa-clock-rotate-left", "package_renewals", ["package_renewals"]),
        ("packages", "Package Rates", "fa-solid fa-tags", "package_rates", ["package_rates"]),
    ]),
    ("Finance", [
        # The Super Admin: staff and admin salaries together. An admin: their branch's staff salaries.
        ("super_admin", "Salary Management", "fa-solid fa-money-bill-wave", "super_salary",
         ["super_salary", "super_admin_admin_salary", "super_admin_admin_salary_detail", "super_salary_delete"]),
        ("admin_salary", "Salary Management", "fa-solid fa-money-bill-wave", "admin_salary_manage",
         ["admin_salary_manage", "admin_salary_add_staff", "admin_salary_edit_staff",
          "admin_salary_delete_staff", "admin_salary_allowance", "admin_salary_detail",
          "admin_salary_save_rates"]),
        ("expenses", "Expenses", "fa-solid fa-receipt", "expensetype_list",
         ["expensetype_list", "expensetype_create", "expensetype_edit", "expensetype_delete"]),
    ]),
    ("Organisation", [
        ("branches", "Branches", "fa-solid fa-code-branch", "branch_list", ["branch_list", "delete_branch"]),
    ]),
]


def build_admin_nav(can):
    """Return the groups and items this user may see, with their URLs filled in."""
    groups = []
    for heading, items in NAV_GROUPS:
        visible = []
        for section, label, icon, url_name, highlight in items:
            if section is None or getattr(can, section):
                visible.append({
                    "label": label,
                    "icon": icon,
                    "url": reverse(url_name),
                    "highlight": highlight,
                })
        if visible:
            groups.append({"heading": heading, "items": visible})
    return groups
