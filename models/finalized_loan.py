from odoo import api, fields, models, tools, _
from odoo.exceptions import AccessError, UserError, ValidationError


class FinalizedLoan(models.Model):
    _name = 'finalized.loan'
    _description = 'Finalized Loan'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(string='Codigo')
    loan_application_id = fields.Many2one('loan.application', string='Codigo Prestamo')
    loan_currency_mode = fields.Selection(
        related='loan_application_id.loan_currency_mode',
        string='Moneda del préstamo',
        store=True,
        readonly=True,
    )
    date_finalize = fields.Date(string='Fecha de Finalizacion', required=True, default=fields.Date.context_today,
                                track_visibility='onchange')
    amount_loan_dollars_initial = fields.Float(string='Monto de prestamo inicial en $')
    amount_loan_initial = fields.Float(string='Monto de prestamo inicial Bs.')
    payment_count = fields.Integer(string='Cantidad de pagos realizados')
    balance_capital_dollar = fields.Float(string='Saldo de capital en $.')
    balance_capital_bolivianos = fields.Float(string='Saldo de capital en Bs.')
    balance_total_interest_month = fields.Float(string='Saldo total de interes mensual en $.')
    balance_total_interest_month_bolivianos = fields.Float(string='Saldo total de interes mensual en Bs.')

    journal_id = fields.Many2one('account.journal', string='Diario')
    accounting_finalized_loan_id = fields.Many2one('account.move', string='Asiento contable')
    accounting_finalized_loan_state = fields.Selection([
        ('draft', 'Borrador'),
        ('posted', 'Publicado'),
    ], string='Estado', default='draft', related='accounting_finalized_loan_id.state', store=True,
        track_visibility='onchange')
    account_loan_id = fields.Many2one('account.account', string='Cuenta de prestamo', track_visibility='onchange')
    amount_account_loan = fields.Float(string='Monto de cuenta de prestamo', track_visibility='onchange')

    account_regular_loan_amortization = fields.Many2one('account.account',
                                                        string='Cuenta de amortizacion de prestamo regular',
                                                        track_visibility='onchange')
    amount_regular_loan_amortization = fields.Float(string='Monto de amortizacion de prestamo regular',
                                                    track_visibility='onchange')
    account_other_income = fields.Many2one('account.account', string='Cuenta de otros ingresos')
    amount_other_income = fields.Float(string='Monto de otros ingresos', track_visibility='onchange')

    total_payment = fields.Float(string='Total de pagos', compute='_compute_total_payment', store=True)
    total_payment_bolivianos = fields.Float(string='Total de pagos en Bs.', compute='_compute_total_payment',
                                            store=True)
    state_payment = fields.Selection(
        selection=[
            ('draft', 'Sin Liquidar'),
            ('debt_settlement_mindef', 'Liquidación de deuda MINDEF'),
            ('debt_settlement_deposit', 'Liquidación de deuda por depósito'),
            ('debt_settlement_contributions', 'Liquidación de deuda por aportes'),
        ],
        string='Estado de Liquidación',
        default='draft',
        tracking=True,
        help="Define el mecanismo y estado de liquidación de la deuda del socio.",
    )

    @api.depends('balance_capital_dollar', 'balance_total_interest_month')
    def _compute_total_payment(self):
        for record in self:
            record.total_payment = round(record.balance_capital_dollar + record.balance_total_interest_month, 2)
            record.total_payment_bolivianos = round(
                record.balance_capital_bolivianos + record.balance_total_interest_month_bolivianos, 2)

    state = fields.Selection([
        ('draft', 'Borrador'),
        ('confirmed', 'Confirmado'),
        ('done', 'Hecho'),
    ], string='Estado', default='draft', required=True, track_visibility='onchange')

    def action_draft(self):
        self.state = 'draft'

    def action_confirm(self):
        settlement_states = (
            'debt_settlement_mindef',
            'debt_settlement_deposit',
            'debt_settlement_contributions',
        )
        for record in self:
            if not record.state_payment or record.state_payment == 'draft':
                raise ValidationError(_(
                    "Debe seleccionar un Estado de Liquidación válido antes de confirmar."
                ))

            draft_payments = record.loan_application_id.loan_payment_ids.filtered(
                lambda x: x.state == 'draft'
            )
            if draft_payments:
                draft_payments.unlink()

            record.state = 'confirmed'
            existing_liquid = record.loan_application_id.loan_payment_ids.filtered(
                lambda x: x.state in settlement_states
            )
            if existing_liquid:
                payment = existing_liquid[0]
            else:
                payment = record.loan_application_id.loan_payment_ids.create(
                    {
                        'loan_application_ids': record.loan_application_id.id,
                        'name': 'LIQUID 1',
                        'date': record.date_finalize,
                        'date_payment': record.date_finalize,
                        'amount_payment': record.total_payment_bolivianos,
                        'capital_initial': record.balance_capital_dollar,
                        'capital_index_initial': record.balance_capital_dollar,
                        'interest_month_surpluy': record.balance_total_interest_month,
                        'amount_total': record.total_payment,
                        'state': record.state_payment,
                    }
                )
            has_active_move = (
                record.accounting_finalized_loan_id
                and record.accounting_finalized_loan_id.state != 'cancel'
            )
            if payment and record.journal_id and not has_active_move:
                if not self.env.su and not (
                    self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_operator')
                    or self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_administrator')
                ):
                    raise AccessError(_(
                        "Solo los roles Operador o Administrador pueden generar el asiento contable de liquidación."
                    ))
                move_line = []
                bank_partner_id = False
                if record.journal_id.bank_id:
                    bank_partner = self.env['res.partner'].search(
                        [('name', '=', record.journal_id.bank_id.display_name.upper())],
                        limit=1,
                    )
                    bank_partner_id = bank_partner.id if bank_partner else False

                debit_loan = round(record.amount_account_loan or 0.0, 2)
                credit_amort = round(record.amount_regular_loan_amortization or 0.0, 2)
                credit_other = round(record.amount_other_income or 0.0, 2)

                if debit_loan < 0 or credit_amort < 0 or credit_other < 0:
                    raise ValidationError(_("Los montos del asiento de liquidación no pueden ser negativos."))

                if debit_loan > 0:
                    if not record.account_loan_id:
                        raise ValidationError(_("Debe seleccionar la Cuenta de Préstamo antes de confirmar."))
                    move_line.append((0, 0, {
                        'account_id': record.account_loan_id.id,
                        'debit': debit_loan, 'credit': 0,
                        'partner_id': bank_partner_id,
                        'amount_currency': 0
                    }))

                if credit_amort > 0:
                    if not record.account_regular_loan_amortization:
                        raise ValidationError(_("Debe seleccionar la Cuenta de Amortización antes de confirmar."))
                    move_line.append((0, 0, {
                        'account_id': record.account_regular_loan_amortization.id,
                        'debit': 0, 'credit': credit_amort,
                        'partner_id': record.loan_application_id.partner_id.id,
                        'amount_currency': 0
                    }))

                if credit_other > 0:
                    if not record.account_other_income:
                        raise ValidationError(_("Debe seleccionar la Cuenta de Otros Ingresos antes de confirmar."))
                    move_line.append((0, 0, {
                        'account_id': record.account_other_income.id,
                        'debit': 0, 'credit': credit_other,
                        'partner_id': record.loan_application_id.partner_id.id,
                        'amount_currency': 0
                    }))

                if move_line:
                    total_debit = round(sum(line[2]['debit'] for line in move_line), 2)
                    total_credit = round(sum(line[2]['credit'] for line in move_line), 2)
                    if total_debit != total_credit:
                        raise ValidationError(_(
                            "El asiento de liquidación no cuadra (Debe: %.2f Bs. / Haber: %.2f Bs.). "
                            "Verifique los montos antes de confirmar."
                        ) % (total_debit, total_credit))
                    move_vals = {
                        'journal_id': record.journal_id.id,
                        'date': record.date_finalize,
                        'ref': "LIQUIDACION DE PRESTAMO DEL SOCIO " + (record.loan_application_id.partner_id.name or ''),
                        'state': 'draft',
                        'line_ids': move_line
                    }
                    move = self.env['account.move'].create(move_vals)
                    record.accounting_finalized_loan_id = move.id
                    move.finalized_loan_id = record.id
                    move.loan_payment_id = payment.id
                    payment.write({
                        'account_move_id': move.id,
                        'journal_id': record.journal_id.id,
                    })
            elif payment and has_active_move:
                active_move = record.accounting_finalized_loan_id
                link_vals = {}
                if not payment.account_move_id or payment.account_move_id.state == 'cancel':
                    link_vals['account_move_id'] = active_move.id
                if not payment.journal_id and record.journal_id:
                    link_vals['journal_id'] = record.journal_id.id
                if link_vals:
                    payment.write(link_vals)
                if not active_move.loan_payment_id:
                    active_move.loan_payment_id = payment.id

    @api.model
    def create(self, vals):
        vals['name'] = self.env['ir.sequence'].next_by_code('finalized.loan')
        loan_id = vals.get('loan_application_id')
        if loan_id:
            loan = self.env['loan.application'].browse(loan_id)
            config = self.env['loan.accounting.config'].get_config_for_type(
                loan.with_guarantor,
                company_id=loan.company_id.id,
            )
            if config:
                for field_name, default_val in config.get_finalized_accounting_vals().items():
                    if default_val and not vals.get(field_name):
                        vals[field_name] = default_val
        res = super(FinalizedLoan, self).create(vals)
        if res.account_loan_id and not any([
            res.amount_account_loan,
            res.amount_regular_loan_amortization,
            res.amount_other_income,
        ]):
            res.write({
                'amount_account_loan': round(res.total_payment_bolivianos or 0.0, 2),
                'amount_regular_loan_amortization': round(res.balance_capital_bolivianos or 0.0, 2),
                'amount_other_income': round(res.balance_total_interest_month_bolivianos or 0.0, 2),
            })
        return res

    def open_finalized_loan(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Finalized Loan'),
            'res_model': 'finalized.loan',
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'current',
        }

    @api.onchange('account_loan_id')
    def _onchange_account_loan_id(self):
        self.amount_account_loan = round(self.total_payment_bolivianos, 2)
        self.amount_regular_loan_amortization = round(self.balance_capital_bolivianos, 2)
        self.amount_other_income = round(self.balance_total_interest_month_bolivianos, 2)

    def _format_name(self, name):
        """Transforma un nombre en mayúsculas a minúsculas con la primera letra en mayúscula."""
        if name:
            return " ".join(word.capitalize() for word in name.split())
        return ""
