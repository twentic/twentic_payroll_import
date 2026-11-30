from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    payroll_code = fields.Char(
        string="Código en la gestoría",
        index="btree_not_null",
        copy=False,
        groups="hr.group_hr_user,account.group_account_user",
        help="Código del trabajador en el programa de nóminas de la gestoría. "
        "Se usa para relacionar el Excel de nóminas con el empleado.",
    )
