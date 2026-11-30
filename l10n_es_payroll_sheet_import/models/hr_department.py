from odoo import fields, models


class HrDepartment(models.Model):
    _inherit = "hr.department"

    analytic_account_id = fields.Many2one(
        "account.analytic.account",
        string="Cuenta analítica",
        company_dependent=True,
        help="Cuenta analítica que se pone en los apuntes de nóminas de los trabajadores de este departamento "
        "(columnas configuradas con «Analítica del departamento» o agrupadas por departamento).",
    )
