{
    "name": "Spain Payroll Import",
    "summary": "Import the payroll bureau's monthly Excel into an accounting entry, "
    "with a configurable mapping of columns, accounts, grouping and taxes",
    "version": "19.0.1.0.0",
    "category": "Accounting/Localizations",
    "author": "twenTIC",
    "website": "https://www.twentic.com",
    "license": "LGPL-3",
    "support": "apps@twentic.com",
    "depends": ["account", "hr", "l10n_es"],
    "external_dependencies": {"python": ["xlrd", "openpyxl"]},
    "data": [
        "security/ir.model.access.csv",
        "views/payroll_sheet_config_views.xml",
        "wizard/payroll_sheet_import_wizard_views.xml",
        "views/account_move_views.xml",
        "views/hr_employee_views.xml",
        "views/hr_department_views.xml",
        "views/menus.xml",
    ],
    "images": ["static/description/banner.png"],
    "installable": True,
}
