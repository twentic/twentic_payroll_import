{
    "name": "Importación de nóminas desde Excel",
    "summary": "Genera el asiento contable de nóminas a partir del Excel de la gestoría, "
    "con un configurador de columnas, cuentas, agrupación e impuestos",
    "version": "19.0.3.0.0",
    "category": "Accounting/Accounting",
    "author": "twenTIC",
    "website": "https://www.twentic.com",
    "license": "LGPL-3",
    "depends": ["account", "hr"],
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
    "installable": True,
}
