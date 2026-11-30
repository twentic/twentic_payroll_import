from odoo import fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    payroll_config_id = fields.Many2one(
        "payroll.sheet.config", string="Importación de nóminas", copy=False, readonly=True
    )

    def _payroll_lines_to_pay(self):
        self.ensure_one()
        accounts = self.payroll_config_id.line_ids.filtered(
            lambda l: l.grouping == "employee"
        ).account_id
        return self.line_ids.filtered(
            lambda l: l.account_id in accounts
            and l.account_id.account_type in ("liability_payable", "asset_receivable")
            and l.partner_id
            and not l.reconciled
            and l.credit
        )

    def action_payroll_pay(self):
        """Create one payment per employee for the unpaid net salaries and group them
        in an outgoing batch payment, which generates the file for the bank."""
        self.ensure_one()
        config = self.payroll_config_id
        if self.state != "posted":
            raise UserError(self.env._("Contabiliza el asiento de nóminas antes de pagarlo."))
        if not (config.payment_journal_id and config.payment_method_line_id):
            raise UserError(
                self.env._("Indica el banco y el método de pago en la configuración «%s».", config.name)
            )
        lines = self._payroll_lines_to_pay()
        if not lines:
            raise UserError(self.env._("No quedan nóminas pendientes de pago en este asiento."))
        sepa = config.payment_method_line_id.code == "sepa_ct" or "iso20022" in (
            config.payment_method_line_id.code or ""
        )
        payable, no_bank = lines, self.env["account.move.line"]
        if sepa:
            trusted = lambda p: p.bank_ids.filtered("allow_out_payment")  # noqa: E731
            no_bank = lines.filtered(lambda l: not trusted(l.partner_id))
            payable = lines - no_bank
        if not payable:
            raise UserError(
                self.env._(
                    "Ningún empleado tiene una cuenta bancaria de confianza para la transferencia:\n- %s",
                    "\n- ".join(no_bank.partner_id.mapped("name")),
                )
            )
        wizard = (
            self.env["account.payment.register"]
            .with_context(active_model="account.move.line", active_ids=payable.ids)
            .create(
                {
                    "journal_id": config.payment_journal_id.id,
                    "payment_method_line_id": config.payment_method_line_id.id,
                    "payment_date": fields.Date.context_today(self),
                    "group_payment": True,
                }
            )
        )
        payments = wizard._create_payments()
        for payment in payments:
            if not payment.partner_bank_id and payment.partner_id.bank_ids:
                payment.partner_bank_id = payment.partner_id.bank_ids.filtered("allow_out_payment")[:1]
        body = self.env._("Pagos de nóminas creados: %s.", len(payments))
        if no_bank:
            body += " " + self.env._(
                "Sin cuenta bancaria de confianza (pagar aparte): %s.",
                ", ".join(no_bank.partner_id.mapped("name")),
            )
        if "account.batch.payment" in self.env:
            batch = self.env["account.batch.payment"].create(
                {
                    "journal_id": config.payment_journal_id.id,
                    "batch_type": "outbound",
                    "payment_method_id": config.payment_method_line_id.payment_method_id.id,
                    "payment_ids": [(6, 0, payments.ids)],
                    "date": fields.Date.context_today(self),
                }
            )
            self.message_post(body=body + " " + self.env._("Lote: %s.", batch.name))
            return {
                "type": "ir.actions.act_window",
                "res_model": "account.batch.payment",
                "res_id": batch.id,
                "view_mode": "form",
                "target": "current",
            }
        self.message_post(body=body)
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.payment",
            "domain": [("id", "in", payments.ids)],
            "view_mode": "list,form",
            "name": self.env._("Pagos de nóminas"),
        }
