import base64
import csv
import io
import re
from collections import defaultdict
from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero

PERIOD_RE = re.compile(
    r"(?:DEL\s+)?(\d{1,2}/\d{1,2}/(?:\d{4}|\d{2}))\s*AL\s*(\d{1,2}/\d{1,2}/(?:\d{4}|\d{2}))", re.IGNORECASE
)


def _norm(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip().upper()


def _letter_index(spec):
    """'A' -> 0, 'AB' -> 27; None if spec is not a column letter."""
    if not re.fullmatch(r"[A-Za-z]{1,3}", spec or ""):
        return None
    idx = 0
    for ch in spec.upper():
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def _to_float(value):
    if value in (None, ""):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("\xa0", "").replace(" ", "")
    if not text:
        return 0.0
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return 0.0


def _name_key(name):
    """Order-independent key of a person's name: 'PEREZ LOPEZ, JUAN' == 'Juan Pérez López'."""
    import unicodedata

    text = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    return " ".join(sorted(re.findall(r"[A-Z0-9]+", text.upper())))


def _letters(spec):
    """'A, B ,C' -> [0, 1, 2]; ignores anything that is not a column letter."""
    return [i for i in (_letter_index(p.strip()) for p in (spec or "").split(",")) if i is not None]


def _numbers(spec):
    """'7,5,6' -> [7, 5, 6]"""
    return [int(p) for p in re.findall(r"\d+", spec or "")]


def _code_text(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value or "").strip()


class PayrollSheetImportWizard(models.TransientModel):
    _name = "payroll.sheet.import.wizard"
    _description = "Importar nóminas desde Excel"

    config_id = fields.Many2one(
        "payroll.sheet.config",
        string="Configuración",
        required=True,
        default=lambda self: self.env["payroll.sheet.config"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        ),
    )
    file = fields.Binary(string="Excel de nóminas", required=True)
    filename = fields.Char()
    date = fields.Date(string="Fecha del asiento", help="Vacío: el último día del periodo del Excel.")
    ref = fields.Char(string="Referencia")
    summary = fields.Html(string="Vista previa", readonly=True)

    # ------------------------------------------------------------------ reading
    def _file_content(self):
        value = self.file
        if not value:
            return b""
        # Odoo 19: binary fields hold the base64 encoded content
        return base64.b64decode(value)

    def _file_name(self):
        return self.filename or ""

    def _read_rows(self):
        self.ensure_one()
        data = self._file_content()
        name = self._file_name().lower()
        try:
            if name.endswith(".xls"):
                import xlrd

                book = xlrd.open_workbook(file_contents=data)
                sheet = (
                    book.sheet_by_name(self.config_id.sheet_name)
                    if self.config_id.sheet_name and self.config_id.sheet_name in book.sheet_names()
                    else book.sheet_by_index(0)
                )
                return [sheet.row_values(r) for r in range(sheet.nrows)]
            if name.endswith((".xlsx", ".xlsm")):
                import openpyxl

                book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
                name = self.config_id.sheet_name
                sheet = book[name] if name and name in book.sheetnames else book.worksheets[0]
                return [list(r) for r in sheet.iter_rows(values_only=True)]
            if name.endswith(".csv"):
                text = data.decode("utf-8-sig", errors="replace")
                dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t")
                return list(csv.reader(io.StringIO(text), dialect))
        except Exception as e:  # noqa: BLE001 - shown to the user
            raise UserError(self.env._("No se ha podido leer el fichero: %s", e)) from e
        raise UserError(self.env._("Formato no admitido. Sube un Excel (.xls o .xlsx) o un CSV."))

    def _find_column(self, header, spec, required=True):
        spec = (spec or "").strip()
        if not spec:
            return None
        wanted = _norm(spec)
        for idx, cell in enumerate(header):
            if _norm(cell) == wanted:
                return idx
        letter = _letter_index(spec)
        if letter is not None:
            return letter
        if required:
            raise ValidationError(
                self.env._(
                    "No se encuentra la columna «%(col)s» en el Excel. Cabeceras encontradas: %(found)s",
                    col=spec,
                    found=", ".join(str(c) for c in header if _norm(c)),
                )
            )
        return None

    def _parse(self):
        """Return dict with period, header, employees [{code, name, values{line_id: float}}]."""
        self.ensure_one()
        config = self.config_id
        rows = self._read_rows()
        if config.layout == "columns":
            return self._parse_columns(rows)
        wanted = _norm(config.employee_name_column)
        letter = _letter_index(config.employee_name_column)
        header_idx = next(
            (i for i, r in enumerate(rows) if any(_norm(c) == wanted for c in r)), None
        )
        if header_idx is None and letter is None:
            raise ValidationError(
                self.env._(
                    "No se encuentra la fila de cabeceras: ninguna fila contiene «%s».",
                    config.employee_name_column,
                )
            )
        header_idx = header_idx or 0
        header = rows[header_idx]
        period = ""
        for r in rows[:header_idx]:
            for c in r:
                m = PERIOD_RE.search(str(c or ""))
                if m:
                    period = m.group(0)
                    break
            if period:
                break

        name_col = self._find_column(header, config.employee_name_column)
        code_col = self._find_column(header, config.employee_code_column, required=False)
        line_cols = {line.id: self._find_column(header, line.column) for line in config.line_ids}
        stop = _norm(config.stop_text)

        employees = []
        for row in rows[header_idx + 1 :]:
            first_text = next((_norm(c) for c in row if _norm(c)), "")
            if stop and first_text.startswith(stop):
                break
            name = str(row[name_col]).strip() if name_col < len(row) and row[name_col] else ""
            if not name:
                continue
            values = {
                lid: _to_float(row[col]) if col is not None and col < len(row) else 0.0
                for lid, col in line_cols.items()
            }
            code = _code_text(row[code_col]) if code_col is not None and code_col < len(row) else ""
            employees.append({"code": code, "name": name, "values": values})
        if not employees:
            raise ValidationError(self.env._("No se ha encontrado ningún trabajador en el Excel."))
        return {"period": period, "employees": employees}

    def _parse_columns(self, rows):
        """Workers in columns and concepts in rows (e.g. the «Resum» of the payroll software):
        each worker is a column from «first_employee_column»; its code and name are in fixed rows;
        each configured line is the row whose label (code or name of the concept) matches."""
        config = self.config_id
        period = ""
        for r in rows:
            for c in r:
                m = PERIOD_RE.search(str(c or ""))
                if m:
                    period = m.group(0)
                    break
            if period:
                break
        label_cols = _letters(config.label_columns) or [0, 1, 2]
        row_index = {}
        for idx, r in enumerate(rows):
            for col in label_cols:
                if col < len(r):
                    key = _norm(_code_text(r[col]))
                    if key and key not in row_index:
                        row_index[key] = idx
        line_rows = {}
        for line in config.line_ids:
            spec = (line.column or "").strip()
            m = re.fullmatch(r"#\s*(\d+)", spec)
            idx = int(m.group(1)) - 1 if m else row_index.get(_norm(spec))
            if idx is None or idx >= len(rows):
                raise ValidationError(
                    self.env._(
                        "No se encuentra la fila «%(row)s» en el Excel. Conceptos encontrados: %(found)s",
                        row=spec,
                        found=", ".join(list(row_index)[:60]),
                    )
                )
            line_rows[line.id] = idx
        first = _letter_index((config.first_employee_column or "").strip())
        if first is None:
            raise ValidationError(self.env._("La primera columna de trabajadores tiene que ser una letra (p. ej. D)."))
        code_row = (config.employee_code_row or 0) - 1
        name_rows = [n - 1 for n in _numbers(config.employee_name_rows)]
        stop = _norm(config.stop_text)
        width = max((len(r) for r in rows), default=0)

        def cell(r, c):
            return rows[r][c] if 0 <= r < len(rows) and c < len(rows[r]) else None

        employees = []
        for col in range(first, width):
            code = _code_text(cell(code_row, col)) if code_row >= 0 else ""
            parts = [str(cell(r, col)).strip() for r in name_rows if _norm(cell(r, col))]
            name = " ".join(parts)
            if stop and (_norm(name).startswith(stop) or _norm(code).startswith(stop)):
                break
            if not name and not code:
                continue
            values = {lid: _to_float(cell(r, col)) for lid, r in line_rows.items()}
            if not any(values.values()):
                continue
            employees.append({"code": code, "name": name or code, "values": values})
        if not employees:
            raise ValidationError(self.env._("No se ha encontrado ningún trabajador en el Excel."))
        return {"period": period, "employees": employees}

    # ------------------------------------------------------------------ partners
    def _find_employee(self, emp):
        config = self.config_id
        Employee = self.env["hr.employee"].with_context(active_test=False).sudo()
        domain = [("company_id", "in", [False, config.company_id.id])]
        if emp["code"]:
            codes = list({emp["code"], emp["code"].lstrip("0")} - {""})
            employee = Employee.search(domain + [("payroll_code", "in", codes)], limit=1)
            if employee:
                return employee
        key = _name_key(emp["name"])
        for employee in Employee.search(domain + [("payroll_code", "in", [False, ""])]):
            if _name_key(employee.name) == key:
                if emp["code"]:
                    employee.payroll_code = emp["code"]
                return employee
        return Employee

    def _find_partner(self, emp):
        config = self.config_id
        if config.partner_match == "employee":
            return self._find_employee(emp).work_contact_id
        Partner = self.env["res.partner"].with_context(active_test=False)
        company_domain = [("company_id", "in", [False, config.company_id.id])]
        if config.partner_match == "code" and emp["code"]:
            codes = {emp["code"], emp["code"].lstrip("0")} - {""}
            return Partner.search(company_domain + [("ref", "in", list(codes))], limit=1)
        if config.partner_match == "vat" and emp["code"]:
            vat = emp["code"].replace(" ", "").replace("-", "").upper()
            return Partner.search(
                company_domain + ["|", ("vat", "=", vat), ("vat", "=", "ES" + vat)], limit=1
            )
        return Partner.search(company_domain + [("name", "=ilike", emp["name"])], limit=1)

    def _get_partners(self, employees, create=False):
        config = self.config_id
        partners, missing = {}, []
        for emp in employees:
            partner = self._find_partner(emp)
            if not partner and create and config.create_missing_partners and config.partner_match == "employee":
                employee = self.env["hr.employee"].sudo().create(
                    {"name": emp["name"], "payroll_code": emp["code"] or False, "company_id": config.company_id.id}
                )
                partner = employee.work_contact_id
            elif not partner and create and config.create_missing_partners:
                vals = {"name": emp["name"], "company_id": False}
                if config.partner_match == "vat":
                    vals["vat"] = emp["code"]
                elif emp["code"]:
                    vals["ref"] = emp["code"]
                if config.partner_category_id:
                    vals["category_id"] = [(4, config.partner_category_id.id)]
                partner = self.env["res.partner"].create(vals)
            if partner:
                partners[emp["name"], emp["code"]] = partner
            else:
                missing.append(emp)
        return partners, missing

    # ------------------------------------------------------------------ move
    def _build(self, create_partners=False):
        self.ensure_one()
        config = self.config_id
        if not config.line_ids:
            raise ValidationError(self.env._("La configuración no tiene columnas."))
        parsed = self._parse()
        employees = parsed["employees"]
        need_partner = any(line.grouping == "employee" for line in config.line_ids)
        partners, missing = (
            self._get_partners(employees, create=create_partners) if need_partner else ({}, [])
        )

        need_department = any(
            line.grouping == "department" or (line.grouping == "employee" and line.analytic_department)
            for line in config.line_ids
        )
        if need_department and not need_partner:
            partners, missing = self._get_partners(employees, create=create_partners)
        departments = {}  # partner id -> hr.department
        if need_department and partners:
            Employee = self.env["hr.employee"].sudo().with_context(active_test=False)
            for employee in Employee.search(
                [("work_contact_id", "in", [p.id for p in partners.values()]),
                 ("company_id", "in", [False, config.company_id.id])]
            ):
                departments.setdefault(employee.work_contact_id.id, employee.department_id)

        def dept_analytic(dept):
            account = dept.with_company(config.company_id).analytic_account_id if dept else False
            return {str(account.id): 100.0} if account else False

        amounts = defaultdict(float)  # (config line, partner id / department id) -> signed amount
        col_totals = defaultdict(float)
        for emp in employees:
            partner = partners.get((emp["name"], emp["code"]))
            for line in config.line_ids:
                value = emp["values"].get(line.id, 0.0)
                if not value:
                    continue
                if line.tax_id and line.tax_role == "base_only":
                    side = "debit" if value > 0 else "credit"
                elif line.sign_mode == "abs":
                    side = line.side
                else:
                    side = line.side if value > 0 else ("credit" if line.side == "debit" else "debit")
                signed = abs(value) if side == "debit" else -abs(value)
                if line.grouping == "employee":
                    key = (line, partner.id if partner else emp["name"])
                elif line.grouping == "department":
                    dept = departments.get(partner.id) if partner else False
                    key = (line, ("dept", dept.id if dept else 0))
                else:
                    key = (line, line.partner_id.id or False)
                amounts[key] += signed
                col_totals[line] += signed

        currency = config.company_id.currency_id
        move_lines = []
        names = {p.id: p.name for p in partners.values()}
        Department = self.env["hr.department"].sudo()
        for (line, partner_key), amount in sorted(
            amounts.items(), key=lambda kv: (kv[0][0].sequence, kv[0][0].id, str(names.get(kv[0][1], kv[0][1])))
        ):
            amount = currency.round(amount)
            if float_is_zero(amount, precision_rounding=currency.rounding):
                continue
            label = line.name or line.column
            partner_id = partner_key if isinstance(partner_key, int) else False
            analytic = False
            if line.grouping == "employee":
                label = f"{label} - {names.get(partner_key, partner_key)}"
                if line.analytic_department and partner_id:
                    analytic = dept_analytic(departments.get(partner_id))
            elif line.grouping == "department":
                dept = Department.browse(partner_key[1]) if partner_key[1] else False
                label = f"{label} - {dept.name if dept else self.env._('Sin departamento')}"
                analytic = dept_analytic(dept)
                partner_id = line.partner_id.id or False
            vals = {
                "name": label,
                "account_id": line.account_id.id,
                "partner_id": partner_id,
                "debit": amount if amount > 0 else 0.0,
                "credit": -amount if amount < 0 else 0.0,
            }
            if analytic:
                vals["analytic_distribution"] = analytic
            if line.tax_id and line.tax_role == "base":
                # base line of the tax: Odoo puts the base tags (e.g. 111 box 02)
                vals["tax_ids"] = [(6, 0, line.tax_id.ids)]
                vals["tax_tag_ids"] = [(6, 0, line.tax_tag_ids.ids)]
            elif line.tax_id and line.tax_role == "tax":
                # tax line with the real amount of the sheet and the tax tags (e.g. 111 box 03)
                rep = line.tax_id.invoice_repartition_line_ids.filtered(
                    lambda r: r.repartition_type == "tax"
                )[:1]
                vals["tax_repartition_line_id"] = rep.id
                vals["tax_tag_ids"] = [(6, 0, rep.tag_ids.ids)]
            elif line.tax_id and line.tax_role == "base_only":
                # informative row: tagged line plus the same amount on the other side, without tags,
                # so the tax return gets the base and the entry and the account stay unchanged
                vals.pop("analytic_distribution", None)
                vals["tax_tag_ids"] = [(6, 0, line.tax_tag_ids.ids)]
                move_lines.append(vals)
                vals = dict(
                    vals,
                    name=self.env._("%s (contrapartida)", label),
                    debit=vals["credit"],
                    credit=vals["debit"],
                    tax_tag_ids=[(6, 0, [])],
                )
            move_lines.append(vals)

        debit = currency.round(sum(v["debit"] for v in move_lines))
        credit = currency.round(sum(v["credit"] for v in move_lines))
        return {
            "period": parsed["period"],
            "employees": employees,
            "missing": missing,
            "lines": move_lines,
            "col_totals": col_totals,
            "debit": debit,
            "credit": credit,
        }

    def _default_date(self, period):
        m = PERIOD_RE.search(period or "")
        if m:
            try:
                end = m.group(2)
                fmt = "%d/%m/%Y" if len(end.rsplit("/", 1)[-1]) == 4 else "%d/%m/%y"
                return datetime.strptime(end, fmt).date()
            except ValueError:
                pass
        return fields.Date.context_today(self)

    def _summary_html(self, res):
        fmt = lambda v: f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
        rows = "".join(
            f"<tr><td>{line.column}{self.env._(' (solo base fiscal)') if line.tax_role == 'base_only' and line.tax_id else ''}</td><td>{line.account_id.code}</td>"
            f"<td class='text-end'>{fmt(total) if total > 0 else ''}</td>"
            f"<td class='text-end'>{fmt(-total) if total < 0 else ''}</td></tr>"
            for line, total in sorted(res["col_totals"].items(), key=lambda kv: (kv[0].sequence, kv[0].id))
        )
        diff = res["debit"] - res["credit"]
        state = (
            "<p class='text-success'>El asiento cuadra.</p>"
            if abs(diff) < 0.005
            else f"<p class='text-danger'>Descuadre de {fmt(diff)}: revisa que todas las columnas con importes estén configuradas.</p>"
        )
        missing = ""
        if res["missing"]:
            who = ", ".join(e["name"] for e in res["missing"])
            action = (
                "Se crearán al importar."
                if self.config_id.create_missing_partners
                else "No existen como contacto y la configuración no permite crearlos."
            )
            missing = f"<p><b>{len(res['missing'])} trabajadores sin contacto:</b> {who}. {action}</p>"
        return (
            f"<p><b>{len(res['employees'])} trabajadores</b>{' · ' + res['period'] if res['period'] else ''}</p>"
            "<table class='table table-sm'><thead><tr><th>Columna</th><th>Cuenta</th>"
            "<th class='text-end'>Debe</th><th class='text-end'>Haber</th></tr></thead>"
            f"<tbody>{rows}</tbody><tfoot><tr><th colspan='2'>Total</th>"
            f"<th class='text-end'>{fmt(res['debit'])}</th><th class='text-end'>{fmt(res['credit'])}</th></tr></tfoot></table>"
            f"{state}{missing}"
        )

    @api.onchange("file", "config_id")
    def _onchange_file(self):
        if not (self.file and self.config_id):
            self.summary = False
            return
        try:
            res = self._build(create_partners=False)
        except (UserError, ValidationError) as e:
            self.summary = f"<p class='text-danger'>{e.args[0]}</p>"
            return
        if not self.date:
            self.date = self._default_date(res["period"])
        if not self.ref:
            self.ref = (self.config_id.ref_template or "Nóminas {period}").format(
                period=res["period"] or self._file_name()
            ).strip()
        self.summary = self._summary_html(res)

    def action_import(self):
        self.ensure_one()
        config = self.config_id
        res = self._build(create_partners=True)
        if res["missing"]:
            raise ValidationError(
                self.env._(
                    "Estos trabajadores no existen como contacto:\n- %s",
                    "\n- ".join(f"{e['code']} {e['name']}" for e in res["missing"]),
                )
            )
        currency = config.company_id.currency_id
        if float_compare(res["debit"], res["credit"], precision_rounding=currency.rounding):
            detail = "\n".join(
                f"{line.column} ({line.account_id.code}): {total:,.2f}"
                for line, total in res["col_totals"].items()
            )
            raise ValidationError(
                self.env._(
                    "El asiento no cuadra: Debe %(d).2f / Haber %(c).2f (diferencia %(diff).2f).\n"
                    "Revisa que todas las columnas con importes estén configuradas.\n\n%(detail)s",
                    d=res["debit"],
                    c=res["credit"],
                    diff=res["debit"] - res["credit"],
                    detail=detail,
                )
            )
        date = self.date or self._default_date(res["period"])
        ref = self.ref or (config.ref_template or "Nóminas {period}").format(
            period=res["period"] or self._file_name()
        ).strip()
        dup = self.env["account.move"].search_count(
            [("journal_id", "=", config.journal_id.id), ("ref", "=", ref), ("state", "!=", "cancel")]
        )
        if dup and not self.env.context.get("payroll_allow_duplicate"):
            raise ValidationError(
                self.env._(
                    "Ya existe un asiento de nóminas con la referencia «%s» en el diario %s. "
                    "Cambia la referencia si quieres importarlo otra vez.",
                    ref,
                    config.journal_id.display_name,
                )
            )
        move = self.env["account.move"].with_context(skip_invoice_sync=True).create(
            {
                "move_type": "entry",
                "journal_id": config.journal_id.id,
                "company_id": config.company_id.id,
                "date": date,
                "ref": ref,
                "line_ids": [(0, 0, vals) for vals in res["lines"]],
                "payroll_config_id": config.id,
            }
        )
        attachment = self.env["ir.attachment"].create(
            {
                "name": self._file_name() or "nominas.xls",
                "raw": self._file_content(),
                "res_model": "account.move",
                "res_id": move.id,
            }
        )
        move.message_post(
            body=self.env._(
                "Asiento generado desde el Excel de nóminas con la configuración «%(config)s» (%(n)s trabajadores).",
                config=config.name,
                n=len(res["employees"]),
            ),
            attachment_ids=attachment.ids,
        )
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "view_mode": "form",
            "res_id": move.id,
            "target": "current",
        }
