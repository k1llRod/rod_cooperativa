from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
from datetime import datetime
from dateutil.relativedelta import relativedelta

class FormAmortization(models.TransientModel):
    _name='form.amortization'
    _description='Form Amortization'

    name=fields.Char(string='Codigo de amortización', default='Nuevo')
    capital_initial=fields.Float(string='Monto de prestamo inicial')
    capital_rest=fields.Float(string='Saldo capital ($)')
    quantity_month_initial=fields.Integer(string='Cantidad de meses inicial')
    quantity_month_payment=fields.Integer(string='Cantidad de meses pagados')
    interest_days_rest=fields.Float(string='Días de Interés Restantes ($)')
    interest_days_rest_bs=fields.Float(string='Días de Interés Restantes (Bs)')
    total_capital_rest=fields.Float(string='Saldo capital (Bs)')
    amount_amortization=fields.Float(string='Monto a Amortizar', required=True)
    month_amortization=fields.Integer(string='Meses a Amortizar', required=True)
    date_amortization=fields.Date(string='Fecha de Amortización', required=True)
    data_loan_id=fields.Many2one('loan.application', string='Datos del prestamo')
    loan_currency_mode = fields.Selection(
        related='data_loan_id.loan_currency_mode',
        string='Moneda del préstamo',
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Moneda activa',
        compute='_compute_currency_id',
    )
    fixed_fee=fields.Float(string='Cuota fija', compute='_compute_index_loan_fixed_fee')
    index_loan=fields.Float(string='Indice de prestamo', compute='_compute_index_loan_fixed_fee')
    index_loan_bs=fields.Float(string='Indice de prestamo (Bs)')
    total_fixed_fee=fields.Float(string='Cuota fija total')
    recalculate_capital_rest=fields.Float(string='Recalcular saldo capital', compute='_compute_recalculate_capital_rest')
    month_rest=fields.Integer(string='Meses restantes')
    new_fixed_fee=fields.Float(string='Nueva cuota fija', compute='_compute_index_loan_fixed_fee')
    with_guarantor = fields.Selection(
        [('loan_guarantor', 'Prestamo regular con garantes'),
         ('no_loan_guarantor', 'Prestamo regular sin garantes'),
         ('mortgage', 'Prestamo hipotecario'),
         ('mortgage_especial', 'Prestamo especial')],
        string='Tipo de prestamo regular', related='data_loan_id.with_guarantor', store=True)
    monthly_interest_mortgage = fields.Float(string='Interes mensual hipotecario', related='data_loan_id.monthly_interest_mortgage', store=True)
    mortgage_loan = fields.Float(string='Prestamo hipotecario', related='data_loan_id.mortgage_loan', store=True)
    scheduled = fields.Boolean(string='Prestamo programado', store=True)
    confirmed = fields.Boolean(string='Confirmado', default=False)
    @api.depends('data_loan_id', 'loan_currency_mode')
    def _compute_currency_id(self):
        for rec in self:
            if rec.data_loan_id:
                rec.currency_id = (
                    rec.data_loan_id.currency_id
                    if rec.loan_currency_mode == 'bob'
                    else rec.data_loan_id.currency_id_dollar
                )
            else:
                rec.currency_id = self.env.company.currency_id

    @api.depends('month_amortization', 'amount_amortization', 'capital_rest', 'interest_days_rest',
                 'quantity_month_initial', 'quantity_month_payment')
    def _compute_recalculate_capital_rest(self):
        for record in self:
            if not record.amount_amortization or record.amount_amortization <= 0:
                record.recalculate_capital_rest = round(record.capital_rest or 0.0, 2)
            else:
                record.recalculate_capital_rest = round(
                    (record.capital_rest or 0.0) - ((record.amount_amortization or 0.0) - (record.interest_days_rest or 0.0)),
                    2,
                )
            record.month_rest = (record.quantity_month_initial or 0) - (record.quantity_month_payment or 0)

    @api.onchange('amount_amortization')
    def _onchange_amount_amortization_warning(self):
        for rec in self:
            if not rec.amount_amortization:
                continue
            max_amort = round((rec.capital_rest or 0.0) + (rec.interest_days_rest or 0.0), 2)
            if rec.amount_amortization <= (rec.interest_days_rest or 0.0):
                return {
                    'warning': {
                        'title': _('Monto insuficiente'),
                        'message': _(
                            'El monto a amortizar (%.2f) debe ser mayor a los días de interés restantes (%.2f).'
                        ) % (rec.amount_amortization, rec.interest_days_rest or 0.0),
                    }
                }
            if rec.amount_amortization >= max_amort:
                return {
                    'warning': {
                        'title': _('Monto excede el saldo del préstamo'),
                        'message': _(
                            'El monto ingresado (%.2f) iguala o supera el saldo total pendiente (%.2f = capital %.2f + días de interés %.2f). '
                            'Para amortizar ingrese un monto menor a %.2f, o utilice Liquidación de préstamo para cancelar la totalidad.'
                        ) % (
                            rec.amount_amortization,
                            max_amort,
                            rec.capital_rest or 0.0,
                            rec.interest_days_rest or 0.0,
                            max_amort,
                        ),
                    }
                }

    @api.depends('amount_amortization', 'month_amortization', 'recalculate_capital_rest', 'with_guarantor', 'data_loan_id')
    def _compute_index_loan_fixed_fee(self):
        for rec in self:
            rec.fixed_fee = rec.data_loan_id.fixed_fee if rec.data_loan_id else 0.0
            if not rec.month_amortization or rec.month_amortization <= 0 or rec.recalculate_capital_rest <= 0:
                rec.index_loan = 0.0
                rec.new_fixed_fee = 0.0
                continue

            if rec.with_guarantor in ('loan_guarantor', 'no_loan_guarantor'):
                interest = (rec.data_loan_id.monthly_interest + rec.data_loan_id.contingency_fund) / 100.0
            elif rec.with_guarantor == 'mortgage_especial':
                interest = (
                    rec.data_loan_id.monthly_interest_mortgage_especial + rec.data_loan_id.mortgage_especial_loan
                ) / 100.0
            else:
                interest = (rec.monthly_interest_mortgage + rec.mortgage_loan) / 100.0

            index_quantity = (1 - (1 + interest) ** (-rec.month_amortization))
            rec.index_loan = interest / index_quantity if index_quantity != 0 else 0.0
            rec.new_fixed_fee = round(rec.recalculate_capital_rest * rec.index_loan, 2)

    def action_confirm(self):
        self.ensure_one()
        if self.confirmed:
            raise ValidationError(_('Esta amortización ya fue confirmada.'))
        if not self.data_loan_id or self.data_loan_id.state != 'progress':
            raise ValidationError(_("Solo se puede amortizar un préstamo que esté en estado 'En Proceso'."))
        if not self.month_amortization or self.month_amortization <= 0:
            raise ValidationError(_('La cantidad de meses a amortizar debe ser mayor a 0.'))
        if not self.amount_amortization or self.amount_amortization <= 0:
            raise ValidationError(_('El monto a amortizar debe ser mayor a 0.'))
        if self.amount_amortization <= self.interest_days_rest:
            raise ValidationError(_('El monto a amortizar debe ser mayor a los días de interés restantes.'))
        if self.recalculate_capital_rest <= 0:
            raise ValidationError(_(
                'El saldo capital recalculado debe ser mayor a 0. Para cancelar la totalidad utilice Liquidación de préstamo.'
            ))

        self.confirmed = True
        self.data_loan_id.loan_payment_ids.filtered(lambda x: x.state == 'draft').unlink()

        existing_payments = self.data_loan_id.loan_payment_ids
        count_amortization = len(existing_payments.filtered(lambda x: x.state == 'amortization'))
        existing_cuota_count = len(existing_payments.filtered(lambda x: x.state != 'amortization'))
        last_existing_date = max(existing_payments.mapped('date')) if existing_payments else False
        base_date = max(d for d in (self.date_amortization, last_existing_date) if d)

        rate = self.data_loan_id._get_exchange_rate()
        create_loan_payment_amortization = self.env['loan.payment'].create({
            'loan_application_ids': self.data_loan_id.id,
            'name': 'AMORT ' + str(count_amortization + 1),
            'date': self.date_amortization,
            'date_payment': self.date_amortization,
            'amount_payment': round(self.amount_amortization * rate, 2),
            'capital_initial': self.capital_rest,
            'capital_index_initial': self.amount_amortization - self.interest_days_rest,
            'interest_month_surpluy': self.interest_days_rest,
            'amount_total': self.amount_amortization,
            'state': 'amortization'
        })
        if create_loan_payment_amortization:
            prev_payment = create_loan_payment_amortization
            next_date = base_date
            coa_commission = (1.25 / 100.0) * self.new_fixed_fee
            percentage_amount_min_def = self.new_fixed_fee * self.data_loan_id.amount_min_def
            for i in range(1, self.month_amortization + 1):
                capital_init = prev_payment.balance_capital
                next_date = (next_date + relativedelta(months=+1)).replace(day=1)
                prev_payment = self.env['loan.payment'].create({
                    'name': 'Cuota ' + str(existing_cuota_count + i),
                    'date': next_date,
                    'capital_initial': capital_init,
                    'mount': self.new_fixed_fee,
                    'loan_application_ids': self.data_loan_id.id,
                    'percentage_amount_min_def': percentage_amount_min_def,
                    'interest_month_surpluy': 0,
                    'coa_commission': coa_commission,
                    'state': 'draft',
                })



