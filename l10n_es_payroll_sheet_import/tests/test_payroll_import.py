import base64
import io

import openpyxl

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import file_open

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestPayrollSheetImport(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        acc = lambda code, name, typ: cls.env["account.account"].create(  # noqa: E731
            {"code": code, "name": name, "account_type": typ}
        )
        cls.a640 = acc("640900", "Sueldos", "expense")
        cls.a642 = acc("642900", "SS empresa", "expense")
        cls.a476 = acc("476900", "SS acreedora", "liability_current")
        cls.a4751 = acc("475900", "HP retenciones", "liability_current")
        cls.a465 = acc("465900", "Remuneraciones pendientes", "liability_payable")
        cls.a465.reconcile = True
        cls.tag_base = cls.env["account.account.tag"].create({"name": "t111[02]", "applicability": "taxes"})
        cls.tag_tax = cls.env["account.account.tag"].create({"name": "t111[03]", "applicability": "taxes"})
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "Ret trabajo test",
                "amount": -15,
                "type_tax_use": "purchase",
                "invoice_repartition_line_ids": [
                    (0, 0, {"repartition_type": "base", "tag_ids": [(6, 0, cls.tag_base.ids)]}),
                    (0, 0, {"repartition_type": "tax", "account_id": cls.a4751.id, "tag_ids": [(6, 0, cls.tag_tax.ids)]}),
                ],
                "refund_repartition_line_ids": [
                    (0, 0, {"repartition_type": "base"}),
                    (0, 0, {"repartition_type": "tax", "account_id": cls.a4751.id}),
                ],
            }
        )
        journal = cls.company_data["default_journal_misc"]
        cls.config = cls.env["payroll.sheet.config"].create(
            {
                "name": "Gestoría",
                "journal_id": journal.id,
                "employee_name_column": "TRABAJADOR",
                "employee_code_column": "B",
                "line_ids": [
                    (0, 0, {"column": "TOT.DEVENG", "account_id": cls.a640.id, "side": "debit", "tax_id": cls.tax.id, "tax_role": "base"}),
                    (0, 0, {"column": "EMPRES.S.S", "account_id": cls.a642.id, "side": "debit"}),
                    (0, 0, {"column": "EMPRES.S.S", "account_id": cls.a476.id, "side": "credit"}),
                    (0, 0, {"column": "DT.SS.TRAB", "account_id": cls.a476.id, "side": "credit"}),
                    (0, 0, {"column": "DTO.IRPF", "account_id": cls.a4751.id, "side": "credit", "tax_id": cls.tax.id, "tax_role": "tax"}),
                    (0, 0, {"column": "NETO", "account_id": cls.a465.id, "side": "credit", "grouping": "employee"}),
                ],
            }
        )

    def _file(self, rows):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Moneda: Euro"])
        ws.append(["DEL 01/10/2026 AL 31/10/2026"])
        ws.append([])
        ws.append(["", "", "TRABAJADOR", "TOT.DEVENG", "DT.SS.TRAB", "BASE IRPF", "DTO.IRPF", "EMPRES.S.S", "NETO"])
        ws.append([])
        for r in rows:
            ws.append(r)
        ws.append(["TOTAL CENTRO", "", "", 999, 999, 999, 999, 999, 999])
        buf = io.BytesIO()
        wb.save(buf)
        return base64.b64encode(buf.getvalue()).decode()

    def _wizard(self, rows):
        return self.env["payroll.sheet.import.wizard"].create(
            {"config_id": self.config.id, "file": self._file(rows), "filename": "costes.xlsx"}
        )

    def test_import(self):
        rows = [
            ["", "000001", "GARCIA LOPEZ,MARIA", 3000.00, -190.00, 3000.00, -450.00, 900.00, 2360.00],
            ["", "000002", "MARTIN SANZ,PABLO", 2000.00, -120.00, 2000.00, -280.00, 600.00, 1600.00],
        ]
        action = self._wizard(rows).action_import()
        move = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(move.state, "draft")
        self.assertEqual(str(move.date), "2026-10-31")
        self.assertEqual(move.ref, "Nóminas DEL 01/10/2026 AL 31/10/2026")
        bal = lambda account: sum(move.line_ids.filtered(lambda l: l.account_id == account).mapped("balance"))  # noqa: E731
        self.assertAlmostEqual(bal(self.a640), 5000.00)
        self.assertAlmostEqual(bal(self.a642), 1500.00)
        self.assertAlmostEqual(bal(self.a476), -1810.00)
        self.assertAlmostEqual(bal(self.a4751), -730.00)
        self.assertAlmostEqual(bal(self.a465), -3960.00)
        # one line per worker on 465, one total line elsewhere
        self.assertEqual(len(move.line_ids.filtered(lambda l: l.account_id == self.a465)), 2)
        self.assertEqual(len(move.line_ids.filtered(lambda l: l.account_id == self.a640)), 1)
        workers = move.line_ids.filtered(lambda l: l.account_id == self.a465).partner_id
        employees = self.env["hr.employee"].search([("payroll_code", "in", ["000001", "000002"])])
        self.assertEqual(len(employees), 2)
        self.assertEqual(workers, employees.work_contact_id)
        base_line = move.line_ids.filtered(lambda l: l.account_id == self.a640)
        tax_line = move.line_ids.filtered(lambda l: l.account_id == self.a4751)
        self.assertEqual(base_line.tax_ids, self.tax)
        self.assertEqual(base_line.tax_tag_ids, self.tag_base)
        self.assertEqual(tax_line.tax_line_id, self.tax)
        self.assertEqual(tax_line.tax_tag_ids, self.tag_tax)
        # the real withholding of the sheet is kept, also after posting
        move.action_post()
        self.assertAlmostEqual(sum(move.line_ids.filtered(lambda l: l.account_id == self.a4751).mapped("balance")), -730.00)
        self.assertEqual(move.payroll_config_id, self.config)
        # pay the net salaries
        bank = self.company_data["default_journal_bank"]
        self.config.write({
            "payment_journal_id": bank.id,
            "payment_method_line_id": bank.outbound_payment_method_line_ids[:1].id,
        })
        move.action_payroll_pay()
        net_lines = move.line_ids.filtered(lambda l: l.account_id == self.a465)
        payments = self.env["account.payment"].search([("partner_id", "in", net_lines.partner_id.ids)])
        self.assertEqual(len(payments), 2)
        self.assertAlmostEqual(sum(payments.mapped("amount")), 3960.00)
        # second import of the same month reuses the partners and is blocked as duplicate
        with self.assertRaises(ValidationError):
            self._wizard(rows).action_import()
        self.assertEqual(self.env["hr.employee"].search_count([("payroll_code", "in", ["000001", "000002"])]), 2)

    def test_unbalanced(self):
        self.config.line_ids.filtered(lambda l: l.column == "DTO.IRPF").unlink()
        rows = [["", "000001", "GARCIA LOPEZ,MARIA", 3000.00, -190.00, 3000.00, -450.00, 900.00, 2360.00]]
        with self.assertRaisesRegex(ValidationError, "no cuadra"):
            self._wizard(rows).action_import()


@tagged("post_install", "-at_install")
class TestPayrollSheetImportColumns(TestPayrollSheetImport):
    """Workers in columns and concepts in rows, as the «Resum» of the payroll software."""

    # the tests of the parent class are not run again here
    test_import = None
    test_unbalanced = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # the accounting test user has no HR rights: departments and employees need «Employees / Officer»
        groups = "group_ids" if "group_ids" in cls.env.user._fields else "groups_id"
        cls.env.user.write({groups: [(4, cls.env.ref("hr.group_hr_user").id)]})
        plan = cls.env["account.analytic.plan"].create({"name": "Departamento"})
        cls.an_prod = cls.env["account.analytic.account"].create({"name": "Producción", "plan_id": plan.id})
        cls.an_adm = cls.env["account.analytic.account"].create({"name": "Administración", "plan_id": plan.id})
        cls.dep_prod = cls.env["hr.department"].create({"name": "Producción", "analytic_account_id": cls.an_prod.id})
        cls.dep_adm = cls.env["hr.department"].create({"name": "Administración", "analytic_account_id": cls.an_adm.id})
        cls.env["hr.employee"].create({"name": "Ana Pérez López", "payroll_code": "000003", "department_id": cls.dep_prod.id})
        cls.env["hr.employee"].create({"name": "Juan García Ruiz", "payroll_code": "000032", "department_id": cls.dep_adm.id})
        cls.config_cols = cls.env["payroll.sheet.config"].create(
            {
                "name": "Gestoría (por columnas)",
                "journal_id": cls.company_data["default_journal_misc"].id,
                "layout": "columns",
                "first_employee_column": "D",
                "employee_code_row": 4,
                "employee_name_rows": "7,5,6",
                "line_ids": [
                    (0, 0, {"column": "TOTAL BRUTO", "account_id": cls.a640.id, "side": "debit",
                            "grouping": "employee", "analytic_department": True}),
                    (0, 0, {"column": "SEGURIDAD SOCIAL EMPRESA", "account_id": cls.a642.id, "side": "debit",
                            "grouping": "department"}),
                    (0, 0, {"column": "SEGURIDAD SOCIAL TOTAL", "account_id": cls.a476.id, "side": "credit"}),
                    (0, 0, {"column": "999", "account_id": cls.a4751.id, "side": "credit",
                            "tax_id": cls.tax.id, "tax_role": "tax"}),
                    (0, 0, {"column": "TOTAL LIQUIDO", "account_id": cls.a465.id, "side": "credit",
                            "grouping": "employee"}),
                    (0, 0, {"column": "BASE I.R.P.F. DINERARIA", "account_id": cls.a640.id, "side": "debit",
                            "grouping": "employee", "tax_id": cls.tax.id, "tax_role": "base_only"}),
                ],
            }
        )

    def _file_cols(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append([])
        ws.append(["Moneda: Euro"])
        ws.append(["PAGA MENSUAL"])
        ws.append(["DEL 01/10/26 AL 31/10/26", None, None, "000003", "000032", "000099"])
        ws.append(["Empresa: TEST", None, None, "PEREZ", "GARCIA", None])
        ws.append([None, None, None, "LOPEZ", "RUIZ", None])
        ws.append([None, None, None, "ANA", "JUAN", None])
        ws.append([])
        ws.append(["CONCEPTO"])
        ws.append([None, 1, "Salario Base", 1500, 2000, None])
        ws.append(["TOTAL BRUTO", None, None, 1500, 2000, None])
        ws.append([None, 999, "TRIBUTACION I.R.P.F.", 150, 300, None])
        ws.append(["TOTAL LIQUIDO", None, None, 1255, 1573, None])
        ws.append(["SEGURIDAD SOCIAL EMPRESA", None, None, 450, 600, None])
        ws.append(["SEGURIDAD SOCIAL TOTAL", None, None, 545, 727, None])
        ws.append(["BASE I.R.P.F. DINERARIA", None, None, 1400, 2000, None])
        buf = io.BytesIO()
        wb.save(buf)
        return base64.b64encode(buf.getvalue()).decode()

    def test_import_columns(self):
        wizard = self.env["payroll.sheet.import.wizard"].create(
            {"config_id": self.config_cols.id, "file": self._file_cols(), "filename": "resum.xlsx"}
        )
        move = self.env["account.move"].browse(wizard.action_import()["res_id"])
        self.assertEqual(str(move.date), "2026-10-31")
        bal = lambda account: sum(move.line_ids.filtered(lambda l: l.account_id == account).mapped("balance"))  # noqa: E731
        self.assertAlmostEqual(bal(self.a640), 3500)
        self.assertAlmostEqual(bal(self.a642), 1050)
        self.assertAlmostEqual(bal(self.a476), -1272)
        self.assertAlmostEqual(bal(self.a4751), -450)
        self.assertAlmostEqual(bal(self.a465), -2828)
        # the empty third column is ignored; workers found by their payroll code
        self.assertEqual(len(move.line_ids.filtered(lambda l: l.account_id == self.a465)), 2)
        ana = self.env["hr.employee"].search([("payroll_code", "=", "000003")])
        gross_ana = move.line_ids.filtered(
            lambda l: l.account_id == self.a640 and l.partner_id == ana.work_contact_id and l.name.startswith("TOTAL BRUTO")
        )
        self.assertEqual(gross_ana.analytic_distribution, {str(self.an_prod.id): 100.0})
        # informative base row: 111 base tags per worker, entry and 640 balance unchanged
        tagged = move.line_ids.filtered(lambda l: self.tag_base in l.tax_tag_ids)
        self.assertEqual(len(tagged), 2)
        self.assertAlmostEqual(sum(tagged.mapped("balance")), 3400)
        self.assertEqual(len(tagged.partner_id), 2)
        self.assertFalse(tagged.tax_ids)
        self.assertFalse(any(tagged.mapped("analytic_distribution")))
        self.assertAlmostEqual(sum(move.line_ids.mapped("debit")), sum(move.line_ids.mapped("credit")))
        ss = move.line_ids.filtered(lambda l: l.account_id == self.a642)
        self.assertEqual(len(ss), 2)
        self.assertEqual(
            {k for line in ss for k in line.analytic_distribution},
            {str(self.an_prod.id), str(self.an_adm.id)},
        )


@tagged("post_install", "-at_install")
class TestPayrollSheetImportDemo(AccountTestInvoicingCommon):
    """AC-3: the two example configurations load and, with the demo Excel, the entry balances."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = "group_ids" if "group_ids" in cls.env.user._fields else "groups_id"
        cls.env.user.write({groups: [(4, cls.env.ref("hr.group_hr_user").id)]})

    def test_demo_setup_is_idempotent(self):
        first = self.env["payroll.sheet.config"]._setup_demo_data()
        self.assertEqual(len(first), 2)
        again = self.env["payroll.sheet.config"]._setup_demo_data()
        self.assertEqual(len(again), 2)
        self.assertEqual(
            self.env["payroll.sheet.config"].search_count(
                [("name", "like", "Demo nóminas")]
            ),
            2,
        )

    def test_demo_rows_excel_balances(self):
        config = self.env["payroll.sheet.config"]._setup_demo_data().filtered(
            lambda c: c.name == "Demo nóminas (por filas)"
        )
        with file_open(
            "l10n_es_payroll_sheet_import/static/src/ejemplo_nominas_filas.xlsx", "rb"
        ) as fh:
            data = base64.b64encode(fh.read()).decode()
        wizard = self.env["payroll.sheet.import.wizard"].create(
            {"config_id": config.id, "file": data, "filename": "ejemplo_nominas_filas.xlsx"}
        )
        move = self.env["account.move"].browse(wizard.action_import()["res_id"])
        debit = sum(move.line_ids.mapped("debit"))
        credit = sum(move.line_ids.mapped("credit"))
        self.assertAlmostEqual(debit, credit)
        self.assertAlmostEqual(debit, 6500.0)
        # the 111 withholding carries its tax tags
        self.assertTrue(move.line_ids.filtered("tax_tag_ids"))


@tagged("post_install", "-at_install")
class TestPayrollSheetImportBatch(TestPayrollSheetImport):
    """«Pagar nóminas» groups payments into a SEPA batch when account_batch_payment is installed."""

    test_import = None
    test_unbalanced = None

    def test_pay_with_batch(self):
        if "account.batch.payment" not in self.env:
            self.skipTest("account_batch_payment no instalado")
        rows = [["", "000001", "GARCIA LOPEZ,MARIA", 3000.00, -190.00, 3000.00, -450.00, 900.00, 2360.00]]
        move = self.env["account.move"].browse(self._wizard(rows).action_import()["res_id"])
        move.action_post()
        bank = self.company_data["default_journal_bank"]
        method_line = bank.outbound_payment_method_line_ids.filtered(
            lambda l: l.payment_method_id.payment_type == "outbound"
        )[:1] or bank.outbound_payment_method_line_ids[:1]
        self.config.write(
            {"payment_journal_id": bank.id, "payment_method_line_id": method_line.id}
        )
        action = move.action_payroll_pay()
        self.assertEqual(action.get("res_model"), "account.batch.payment")
        batch = self.env["account.batch.payment"].browse(action["res_id"])
        self.assertEqual(len(batch.payment_ids), 1)
        self.assertAlmostEqual(sum(batch.payment_ids.mapped("amount")), 2360.0)
