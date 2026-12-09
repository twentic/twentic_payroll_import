from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PayrollSheetConfig(models.Model):
    _name = "payroll.sheet.config"
    _description = "Configuración de importación de nóminas"
    _order = "sequence, id"
    _check_company_auto = True

    name = fields.Char(string="Nombre", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, default=lambda self: self.env.company
    )
    journal_id = fields.Many2one(
        "account.journal",
        string="Diario",
        required=True,
        check_company=True,
        domain="[('type', '=', 'general')]",
    )
    layout = fields.Selection(
        [
            ("rows", "Un trabajador por fila (los conceptos en columnas)"),
            ("columns", "Un trabajador por columna (los conceptos en filas)"),
        ],
        string="Disposición del Excel",
        required=True,
        default="rows",
        help="Por fila: una fila por trabajador y una columna por concepto. "
        "Por columna: una columna por trabajador y una fila por concepto (p. ej. el «Resum» de A3/Sage Nóminas).",
    )
    sheet_name = fields.Char(
        string="Hoja",
        help="Nombre de la hoja del Excel que se lee. Vacío: la primera.",
    )
    label_columns = fields.Char(
        string="Columnas con el nombre del concepto",
        default="A,B,C",
        help="Solo por columna: letras de las columnas donde está el código o el nombre de cada concepto "
        "(p. ej. «A,B,C»). Cada fila se reconoce por cualquiera de esos textos.",
    )
    first_employee_column = fields.Char(
        string="Primera columna de trabajadores",
        default="D",
        help="Solo por columna: letra de la primera columna con datos de un trabajador.",
    )
    employee_code_row = fields.Integer(
        string="Fila del código del trabajador",
        default=4,
        help="Solo por columna: número de fila (como en Excel) con el código del trabajador en la gestoría.",
    )
    employee_name_rows = fields.Char(
        string="Filas del nombre",
        default="7,5,6",
        help="Solo por columna: números de fila que forman el nombre, en el orden en que se juntan "
        "(p. ej. «7,5,6»: nombre, primer apellido y segundo apellido).",
    )
    employee_name_column = fields.Char(
        string="Columna del trabajador",
        default="TRABAJADOR",
        help="Cabecera (o letra de columna, p. ej. C) con el nombre del trabajador. "
        "La primera fila del Excel que contiene esta cabecera se toma como fila de cabeceras.",
    )
    employee_code_column = fields.Char(
        string="Columna del código / NIF",
        help="Cabecera o letra de columna (p. ej. B) con el código del trabajador o su NIF, "
        "según cómo se busque el contacto. Vacío: se busca por nombre.",
    )
    partner_match = fields.Selection(
        [
            ("employee", "Empleado (código de la gestoría en su ficha)"),
            ("code", "Código del trabajador = Referencia del contacto"),
            ("vat", "NIF del trabajador = NIF del contacto"),
            ("name", "Nombre del trabajador = Nombre del contacto"),
        ],
        string="Buscar el contacto por",
        required=True,
        default="employee",
        help="Empleado: busca el empleado por el código de la gestoría (o por su nombre) y usa su contacto de trabajo.",
    )
    create_missing_partners = fields.Boolean(
        string="Crear los trabajadores que no existan",
        default=True,
        help="Crea el empleado (o el contacto) de cada trabajador que no se encuentre, con su código de la gestoría.",
    )
    payment_journal_id = fields.Many2one(
        "account.journal",
        string="Banco de pago",
        check_company=True,
        domain="[('type', '=', 'bank')]",
        help="Banco desde el que se pagan las nóminas.",
    )
    payment_method_line_id = fields.Many2one(
        "account.payment.method.line",
        string="Método de pago",
        domain="[('journal_id', '=', payment_journal_id), ('payment_type', '=', 'outbound')]",
        help="Normalmente «Transferencias de crédito SEPA», para generar el fichero para el banco.",
    )
    partner_category_id = fields.Many2one(
        "res.partner.category",
        string="Etiqueta de los trabajadores creados",
    )
    stop_text = fields.Char(
        string="Fin de los datos",
        default="TOTAL",
        help="La lectura se para en la primera fila cuya primera celda con texto empieza por este texto.",
    )
    ref_template = fields.Char(
        string="Referencia del asiento",
        default="Nóminas {period}",
        help="{period} se sustituye por el periodo que figura en el Excel (p. ej. «DEL 01/10/2026 AL 31/10/2026»).",
    )
    @api.constrains("layout", "employee_name_column", "employee_name_rows", "first_employee_column")
    def _check_layout(self):
        for config in self:
            if config.layout == "rows" and not config.employee_name_column:
                raise ValidationError(self.env._("Indica la columna del trabajador."))
            if config.layout == "columns" and not (config.employee_name_rows and config.first_employee_column):
                raise ValidationError(
                    self.env._("Indica la primera columna de trabajadores y las filas del nombre.")
                )

    line_ids = fields.One2many(
        "payroll.sheet.config.line", "config_id", string="Columnas", copy=True
    )

    def action_open_import(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Importar nóminas"),
            "res_model": "payroll.sheet.import.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_config_id": self.id},
        }

    @api.model
    def _setup_demo_data(self):
        """Create two ready-to-copy example configurations (one per layout) in the
        current company, with the accounts and the IRPF (model 111) tax they use.
        Idempotent: does nothing if the demo configurations already exist.
        Also used by the tests."""
        company = self.env.company
        Account = self.env["account.account"]
        existing = self.with_context(active_test=False).search(
            [("name", "in", ["Demo nóminas (por filas)", "Demo nóminas (por columnas)"])]
        )
        if existing:
            return existing

        def acc(code, name, atype):
            found = Account.search([("code", "=", code)], limit=1)
            return found or Account.create({"code": code, "name": name, "account_type": atype})

        a640 = acc("640000", "Sueldos y salarios", "expense")
        a642 = acc("642000", "Seguridad Social a cargo de la empresa", "expense")
        a476 = acc("476000", "Organismos de la Seguridad Social, acreedores", "liability_current")
        a4751 = acc("475100", "H.P. acreedora por retenciones practicadas", "liability_current")
        a465 = acc("465000", "Remuneraciones pendientes de pago", "liability_payable")
        a465.reconcile = True

        journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", company.id)], limit=1
        )

        tax = self.env["account.tax"].search(
            [("name", "=", "Retención IRPF trabajo (demo 111)"), ("company_id", "=", company.id)],
            limit=1,
        )
        if not tax:
            tag_base = self.env["account.account.tag"].create(
                {"name": "Modelo 111 - casilla 02 (base) [demo]", "applicability": "taxes", "country_id": company.country_id.id}
            )
            tag_cuota = self.env["account.account.tag"].create(
                {"name": "Modelo 111 - casilla 03 (cuota) [demo]", "applicability": "taxes", "country_id": company.country_id.id}
            )
            tax = self.env["account.tax"].create(
                {
                    "name": "Retención IRPF trabajo (demo 111)",
                    "amount": -15,
                    "amount_type": "percent",
                    "type_tax_use": "purchase",
                    "company_id": company.id,
                    "invoice_repartition_line_ids": [
                        (0, 0, {"repartition_type": "base", "tag_ids": [(6, 0, tag_base.ids)]}),
                        (0, 0, {"repartition_type": "tax", "account_id": a4751.id, "tag_ids": [(6, 0, tag_cuota.ids)]}),
                    ],
                    "refund_repartition_line_ids": [
                        (0, 0, {"repartition_type": "base"}),
                        (0, 0, {"repartition_type": "tax", "account_id": a4751.id}),
                    ],
                }
            )

        rows = self.create(
            {
                "name": "Demo nóminas (por filas)",
                "journal_id": journal.id,
                "employee_name_column": "TRABAJADOR",
                "employee_code_column": "B",
                "line_ids": [
                    (0, 0, {"column": "TOT.DEVENG", "account_id": a640.id, "side": "debit", "tax_id": tax.id, "tax_role": "base"}),
                    (0, 0, {"column": "EMPRES.S.S", "account_id": a642.id, "side": "debit"}),
                    (0, 0, {"column": "EMPRES.S.S", "account_id": a476.id, "side": "credit"}),
                    (0, 0, {"column": "DT.SS.TRAB", "account_id": a476.id, "side": "credit"}),
                    (0, 0, {"column": "DTO.IRPF", "account_id": a4751.id, "side": "credit", "tax_id": tax.id, "tax_role": "tax"}),
                    (0, 0, {"column": "NETO", "account_id": a465.id, "side": "credit", "grouping": "employee"}),
                ],
            }
        )
        cols = self.create(
            {
                "name": "Demo nóminas (por columnas)",
                "journal_id": journal.id,
                "layout": "columns",
                "first_employee_column": "D",
                "employee_code_row": 4,
                "employee_name_rows": "7,5,6",
                "line_ids": [
                    (0, 0, {"column": "TOTAL BRUTO", "account_id": a640.id, "side": "debit", "grouping": "employee", "analytic_department": True}),
                    (0, 0, {"column": "SEGURIDAD SOCIAL EMPRESA", "account_id": a642.id, "side": "debit", "grouping": "department"}),
                    (0, 0, {"column": "SEGURIDAD SOCIAL TOTAL", "account_id": a476.id, "side": "credit"}),
                    (0, 0, {"column": "999", "account_id": a4751.id, "side": "credit", "tax_id": tax.id, "tax_role": "tax"}),
                    (0, 0, {"column": "TOTAL LIQUIDO", "account_id": a465.id, "side": "credit", "grouping": "employee"}),
                    (0, 0, {"column": "BASE I.R.P.F. DINERARIA", "account_id": a640.id, "side": "debit", "grouping": "employee", "tax_id": tax.id, "tax_role": "base_only"}),
                ],
            }
        )
        return rows + cols


class PayrollSheetConfigLine(models.Model):
    _name = "payroll.sheet.config.line"
    _description = "Columna de la importación de nóminas"
    _order = "sequence, id"
    _check_company_auto = True

    sequence = fields.Integer(default=10)
    config_id = fields.Many2one(
        "payroll.sheet.config", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="config_id.company_id", store=True)
    column = fields.Char(
        string="Columna del Excel",
        required=True,
        help="Por fila: cabecera tal como aparece en el Excel (sin distinguir mayúsculas) o letra de columna "
        "(p. ej. M); si la cabecera está repetida, usa la letra. "
        "Por columna: código o nombre del concepto (p. ej. «999» o «TOTAL LIQUIDO») o el número de fila con «#» "
        "delante (p. ej. «#39»); si el nombre está repetido, usa el código o la fila.",
    )
    name = fields.Char(string="Etiqueta", help="Texto del apunte. Vacío: la cabecera de la columna.")
    account_id = fields.Many2one(
        "account.account", string="Cuenta", required=True, check_company=True
    )
    side = fields.Selection(
        [("debit", "Debe"), ("credit", "Haber")], string="Lado", required=True, default="debit"
    )
    sign_mode = fields.Selection(
        [
            ("abs", "Valor absoluto"),
            ("signed", "Los negativos van al lado contrario"),
        ],
        string="Signo",
        required=True,
        default="abs",
        help="Valor absoluto: el importe va siempre al lado indicado aunque en el Excel sea negativo "
        "(p. ej. las retenciones, que la gestoría pone en negativo).",
    )
    grouping = fields.Selection(
        [("total", "Total"), ("department", "Por departamento"), ("employee", "Por trabajador")],
        string="Agrupación",
        required=True,
        default="total",
        help="Total: un único apunte con la suma de la columna. "
        "Por departamento: un apunte por departamento de los trabajadores, con su cuenta analítica. "
        "Por trabajador: un apunte por trabajador con su contacto.",
    )
    analytic_department = fields.Boolean(
        string="Analítica del departamento",
        help="Pone en el apunte la cuenta analítica del departamento del trabajador. "
        "Con la agrupación por departamento se pone siempre.",
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Contacto fijo",
        help="Contacto del apunte cuando se agrupa en total (p. ej. Tesorería General de la Seguridad Social).",
    )
    tax_id = fields.Many2one(
        "account.tax",
        string="Impuesto",
        check_company=True,
        help="Impuesto cuyas etiquetas se añaden al apunte para que salga en la declaración "
        "(p. ej. «Ret IRPF Trab» para el modelo 111).",
    )
    tax_role = fields.Selection(
        [("base", "Base"), ("tax", "Cuota"), ("base_only", "Solo base fiscal")],
        string="Como",
        default="base",
        help="Base: el apunte lleva las etiquetas de la base del impuesto (modelo 111, casilla 02). "
        "Cuota: las de la cuota (casilla 03). "
        "Solo base fiscal: la fila solo informa la base (p. ej. «BASE I.R.P.F. DINERARIA»); se generan dos "
        "apuntes del mismo importe en la cuenta indicada, uno al Debe con las etiquetas de la base y otro al "
        "Haber sin etiquetas, así que el asiento y la cuenta no cambian. Usa la agrupación por trabajador "
        "para que la declaración cuente los perceptores.",
    )
    tax_tag_ids = fields.Many2many(
        "account.account.tag", string="Etiquetas fiscales", compute="_compute_tax_tag_ids"
    )

    @api.depends("tax_id", "tax_role")
    def _compute_tax_tag_ids(self):
        for line in self:
            if line.tax_id and line.tax_role:
                role = "base" if line.tax_role == "base_only" else line.tax_role
                rep = line.tax_id.invoice_repartition_line_ids.filtered(
                    lambda r, role=role: r.repartition_type == role
                )
                line.tax_tag_ids = rep.tag_ids
            else:
                line.tax_tag_ids = False
