"""Milestone 2 payroll framework reference data."""
from __future__ import annotations

from uuid import UUID

DEFAULT_TENANT_ID = UUID("00000000-0000-4000-8000-000000000001")
DEFAULT_TENANT = {
    "id": DEFAULT_TENANT_ID,
    "name": "Snovasys Futuristic Technologies",
    "legal_name": "Snovasys Software Solutions Ltd",
    "slug": "snovasys-futuristic",
    "company_registration_number": None,
    "paye_reference": "120/AB45678",
    "accounts_office_reference": "123PA00045678",
    "default_pay_frequency": "monthly",
    "status": "active",
}

PAY_FREQUENCIES = [
    {
        "code": "weekly",
        "label": "Weekly",
        "periods_per_tax_year": 52,
        "hmrc_payment_frequency": "W1",
    },
    {
        "code": "fortnightly",
        "label": "Fortnightly",
        "periods_per_tax_year": 26,
        "hmrc_payment_frequency": "W2",
    },
    {
        "code": "four_weekly",
        "label": "Four weekly",
        "periods_per_tax_year": 13,
        "hmrc_payment_frequency": "W4",
    },
    {
        "code": "monthly",
        "label": "Monthly",
        "periods_per_tax_year": 12,
        "hmrc_payment_frequency": "M1",
    },
]

CONTRACT_TYPES = [
    {"code": "permanent", "label": "Permanent"},
    {"code": "fixed_term", "label": "Fixed term"},
    {"code": "apprentice", "label": "Apprentice"},
    {"code": "casual", "label": "Casual"},
]

NI_CATEGORIES = [
    {
        "code": "A",
        "label": "Standard employee",
        "description": (
            "Standard Class 1 treatment: employee 8% between PT and UEL and 2% "
            "above; employer 15% above the Secondary Threshold."
        ),
        "applicability": "Default category for employees with no special treatment.",
    },
    {
        "code": "B",
        "label": "Married women and widows reduced rate",
        "description": (
            "Reduced employee rate of 1.85% between PT and UEL and 2% above UEL; "
            "employer 15% above the Secondary Threshold."
        ),
        "applicability": "Employees who hold the reduced-rate election.",
    },
    {
        "code": "C",
        "label": "Employees over State Pension age",
        "description": (
            "No employee contributions; employer 15% above the Secondary "
            "Threshold."
        ),
        "applicability": "Employees over State Pension age.",
    },
    {
        "code": "D",
        "label": "Investment Zone — deferment",
        "description": (
            "Employee 2% between PT and UEL and 2% above; employer 0% up to the "
            "Freeport and Investment Zone upper secondary threshold, 15% above "
            "it."
        ),
        "applicability": "Deferment treatment for employees in an Investment Zone.",
    },
    {
        "code": "E",
        "label": "Investment Zone — married women and widows reduced rate",
        "description": (
            "Employee 1.85% between PT and UEL and 2% above; employer 0% up to "
            "the Freeport and Investment Zone upper secondary threshold, 15% "
            "above it."
        ),
        "applicability": "Investment Zone employees who hold the reduced-rate election.",
    },
    {
        "code": "F",
        "label": "Freeport",
        "description": (
            "Employee 8% between PT and UEL and 2% above; employer 0% up to the "
            "Freeport and Investment Zone upper secondary threshold, 15% above "
            "it."
        ),
        "applicability": (
            "Employees in a Freeport. Qualifying criteria are not on the rates "
            "page."
        ),
    },
    {
        "code": "H",
        "label": "Apprentice under 25",
        "description": (
            "Employee 8% between PT and UEL and 2% above; employer 0% up to the "
            "apprentice upper secondary threshold, 15% above it."
        ),
        "applicability": "Apprentices under 25.",
    },
    {
        "code": "I",
        "label": "Freeport — married women and widows reduced rate",
        "description": (
            "Employee 1.85% between PT and UEL and 2% above; employer 0% up to "
            "the Freeport and Investment Zone upper secondary threshold, 15% "
            "above it."
        ),
        "applicability": "Freeport employees who hold the reduced-rate election.",
    },
    {
        "code": "J",
        "label": "Employee can defer National Insurance",
        "description": (
            "Employee 2% between PT and UEL and 2% above; employer 15% above the "
            "Secondary Threshold."
        ),
        "applicability": "Employees who can defer National Insurance.",
    },
    {
        "code": "K",
        "label": "Investment Zone — state pensioner",
        "description": (
            "No employee contributions; employer 0% up to the Freeport and "
            "Investment Zone upper secondary threshold, 15% above it."
        ),
        "applicability": "Investment Zone employees over State Pension age.",
    },
    {
        "code": "L",
        "label": "Freeport — deferment",
        "description": (
            "Employee 2% between PT and UEL and 2% above; employer 0% up to the "
            "Freeport and Investment Zone upper secondary threshold, 15% above "
            "it."
        ),
        "applicability": "Deferment treatment for employees in a Freeport.",
    },
    {
        "code": "M",
        "label": "Employee under 21",
        "description": (
            "Employee 8% between PT and UEL and 2% above; employer 0% up to the "
            "under-21 upper secondary threshold, 15% above it."
        ),
        "applicability": "Employees under 21.",
    },
    {
        "code": "N",
        "label": "Investment Zone",
        "description": (
            "Employee 8% between PT and UEL and 2% above; employer 0% up to the "
            "Freeport and Investment Zone upper secondary threshold, 15% above "
            "it."
        ),
        "applicability": (
            "Employees in an Investment Zone. Qualifying criteria are not on the "
            "rates page."
        ),
    },
    {
        "code": "S",
        "label": "Freeport — state pensioner",
        "description": (
            "No employee contributions; employer 0% up to the Freeport and "
            "Investment Zone upper secondary threshold, 15% above it."
        ),
        "applicability": "Freeport employees over State Pension age.",
    },
    {
        "code": "V",
        "label": "Veteran in first civilian job",
        "description": (
            "Employee 8% between PT and UEL and 2% above; employer 0% up to the "
            "veterans upper secondary threshold, 15% above it."
        ),
        "applicability": "Veterans in their first civilian job.",
    },
    {
        "code": "Z",
        "label": "Employee under 21 can defer National Insurance",
        "description": (
            "Employee 2% between PT and UEL and 2% above; employer 0% up to the "
            "under-21 upper secondary threshold, 15% above it."
        ),
        "applicability": "Employees under 21 who can defer National Insurance.",
    },
]

SYSTEM_ROLES = [
    {
        "code": "tenant_owner",
        "name": "Tenant owner",
        "description": "Full access to employer setup and payroll operations.",
    },
    {
        "code": "payroll_admin",
        "name": "Payroll admin",
        "description": "Manage employees, contracts and payroll runs.",
    },
    {
        "code": "payroll_viewer",
        "name": "Payroll viewer",
        "description": "Read-only payroll and employee access.",
    },
    {
        "code": "employee_self_service",
        "name": "Employee self service",
        "description": "Restricted employee self-service access.",
    },
]

SYSTEM_PERMISSIONS = [
    {
        "code": "tenants:manage",
        "description": "Create and maintain employer tenants.",
    },
    {
        "code": "rbac:manage",
        "description": "Assign users to tenant roles.",
    },
    {
        "code": "employees:read",
        "description": "Read employee records.",
    },
    {
        "code": "employees:write",
        "description": "Create and update employee records.",
    },
    {
        "code": "contracts:manage",
        "description": "Maintain employment contracts and pay frequencies.",
    },
    {
        "code": "payroll:run",
        "description": "Execute payroll calculations and pay runs.",
    },
]

ROLE_PERMISSION_CODES = {
    "tenant_owner": [
        "tenants:manage",
        "rbac:manage",
        "employees:read",
        "employees:write",
        "contracts:manage",
        "payroll:run",
    ],
    "payroll_admin": [
        "employees:read",
        "employees:write",
        "contracts:manage",
        "payroll:run",
    ],
    "payroll_viewer": ["employees:read"],
    "employee_self_service": ["employees:read"],
}

PAY_FREQUENCY_CODES = {item["code"] for item in PAY_FREQUENCIES}
CONTRACT_TYPE_CODES = {item["code"] for item in CONTRACT_TYPES}
NI_CATEGORY_CODES = {item["code"] for item in NI_CATEGORIES}
