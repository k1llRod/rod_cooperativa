from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

class FormRefinance(models.TransientModel):
    _name = 'form.refinance'

    name = fields.Char(string='Codigo de refinancimiento', default='Nuevo')
    capital_initial = fields.Float(string='Monto de prestamo inicial (Bs)')
    capital_rest = fields.Float(string='Capital Restante (Bs)')
    capital_rest_scheduled = fields.Float(string='Capital restante programado (Bs)')
    quantity_month_initial = fields.Integer(string='Cantidad de meses inicial')
    interest_days_rest = fields.Float(string='Días de Interés Restantes (Bs)')
    interest_days_rest_scheduled = fields.Float(string='Días de Interés Restantes Programados (Bs)')
    total_capital_rest = fields.Float(string='Total Capital Restante (Bs)')
    amount_refinance = fields.Float(string='Monto a Refinanciar (Bs)', required=True)
    month_refinance = fields.Integer(string='Meses a Refinanciar', required=True)
    date_refinance = fields.Date(string='Fecha de Refinanciamiento', required=True)
    date_initial_loan = fields.Date(string='Fecha de inicio del prestamo')
    data_loan_id = fields.Many2one('loan.application', string='Datos del prestamo')
    amount_delivered = fields.Float(string='Monto a entregar (Bs)', compute='_compute_amount_delivered', store=True)

    fixed_fee = fields.Float(string='Cuota fija (Bs)', compute='_compute_index_loan_fixed_fee')
    index_loan = fields.Float(string='Indice de prestamo (Bs)', compute='_compute_index_loan_fixed_fee')
    index_loan_bs = fields.Float(string='Indice de prestamo (Bs)')
    contingency_fund = fields.Float(string='Fondo de contingencia %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.contingency_fund')))
    monthly_interest = fields.Float(string='Indice de prestamo por mes %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.monthly_interest')))
    amount_min_def = fields.Float(string='Min. Defensa %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.percentage_min_def')), digits=(6, 3))
    commission_min_def = fields.Float(string='Comision Min. Defensa %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.percentage_commission_min_def')),
                                      digits=(6, 3))
    flag_expansion = fields.Boolean(string='Ampliacion')

    @api.depends('month_refinance', 'amount_refinance', 'data_loan_id', 'monthly_interest', 'contingency_fund')
    def _compute_index_loan_fixed_fee(self):
        for rec in self:
            try:
                if not rec.month_refinance or rec.month_refinance <= 0:
                    rec.index_loan = 0.0
                    rec.fixed_fee = 0.0
                    continue
                loan = rec.data_loan_id
                if loan and loan.with_guarantor == 'mortgage_especial':
                    interest = (loan.monthly_interest_mortgage_especial + loan.mortgage_especial_loan) / 100.0
                elif loan and loan.with_guarantor == 'mortgage':
                    interest = (loan.monthly_interest_mortgage + loan.mortgage_loan) / 100.0
                else:
                    interest = (rec.monthly_interest + rec.contingency_fund) / 100.0
                index_quantity = (1 - (1 + interest) ** (-rec.month_refinance))
                rec.index_loan = interest / index_quantity if index_quantity != 0 else 0.0
                rec.fixed_fee = round((rec.amount_refinance or 0.0) * rec.index_loan, 2)
            except Exception:
                rec.index_loan = 0.0
                rec.fixed_fee = 0.0

    def _validate_refinance(self):
        self.ensure_one()
        if not self.data_loan_id or self.data_loan_id.state != 'progress':
            raise ValidationError(_(
                "Solo se puede refinanciar o ampliar un préstamo que esté en estado 'En Proceso'."
            ))
        if not self.amount_refinance or self.amount_refinance <= 0:
            raise ValidationError(_("El monto a refinanciar debe ser mayor a 0."))
        if not self.month_refinance or self.month_refinance <= 0:
            raise ValidationError(_("La cantidad de meses a refinanciar debe ser mayor a 0."))
        if round(self.amount_delivered or 0.0, 2) < 0:
            raise ValidationError(_(
                "El monto a entregar (%.2f Bs.) no puede ser negativo. "
                "El monto a refinanciar debe cubrir el saldo pendiente del préstamo."
            ) % (self.amount_delivered or 0.0))

    def _get_effective_interest_days_rest(self):
        """Retorna el saldo de días excedentes que realmente se descuenta en el egreso."""
        self.ensure_one()
        if self.flag_expansion:
            return 0.0
        if self.capital_rest_scheduled > 0:
            return round(self.interest_days_rest_scheduled or 0.0, 2)
        return round(self.interest_days_rest or 0.0, 2)

    def init_refinance(self):
        """Entrada del botón: valida datos, verifica pagos programados y, si hay, abre confirmación."""
        self.ensure_one()
        self._validate_refinance()
        programmed = self.data_loan_id.loan_payment_ids.filtered(lambda p: p.state == 'scheduled')
        if programmed:
            # --- Construir etiquetas de periodo únicas y ordenadas ---
            period_labels = []
            for p in programmed:
                val = getattr(p, 'period', False)
                if val:
                    period_labels.append(val)
            unique_periods = sorted(set(period_labels))
            periods_str = ', '.join(unique_periods) if unique_periods else _('(sin periodo)')

            message = _(
                "El préstamo tiene pagos PROGRAMADOS para el siguiente ciclo.\n\n"
                "- N° pagos programados: %(n)d\n"
                "- Períodos: %(periods)s\n\n"
                "Si continúas, el sistema procederá con el refinanciamiento igualmente."
            ) % {'n': len(programmed), 'periods': periods_str}

            return {
                'type': 'ir.actions.act_window',
                'name': _('Confirmar refinanciamiento'),
                'res_model': 'loan.refinance.confirm.wizard',
                'view_mode': 'form',
                'target': 'new',
                'context': {
                    'default_original_wizard_id': self.id,
                    'default_message': message,
                }
            }
        # Si no hay programados, ejecutar directamente
        return self._do_refinance()

    def _do_refinance(self):
        """Ejecución real del refinanciamiento (crea el nuevo loan, limpia borradores y cambia estado del actual)."""
        self.ensure_one()
        self._validate_refinance()

        interest_days_effective = self._get_effective_interest_days_rest()
        amount_delivered_bs = round(self.amount_delivered or 0.0, 2)
        amount_refinance_bs = round(self.amount_refinance or 0.0, 2)

        # Crea el nuevo préstamo heredando with_guarantor (loan.application.create carga loan.accounting.config)
        create_vals = {
            'name': self.name,
            'type_loan': self.data_loan_id.type_loan or 'regular',
            'with_guarantor': self.data_loan_id.with_guarantor,
            'loan_currency_mode': 'bob',
            'value_dolar': 1.0,
            'partner_id': self.data_loan_id.partner_id.id,
            'months_quantity': self.month_refinance,
            'amount_loan': amount_refinance_bs,
            'amount_loan_dollars': amount_refinance_bs,
            'date_application': self.date_refinance,
            'refinance_loan_id': self.data_loan_id.id,
            'amount_devolution': amount_delivered_bs,
            'amount_devolution_bs': amount_delivered_bs,
            'interest_day_rest': interest_days_effective,
            'interest_day_rest_bs': interest_days_effective,
            'state': 'init',
        }
        new_loan = self.env['loan.application'].create(create_vals)

        if not new_loan:
            raise ValidationError(_('Error en el proceso de refinanciamiento'))

        # Respaldo con parámetros legacy de Ajustes SOLO si alguna cuenta quedó vacía tras loan.accounting.config
        ICP = self.env['ir.config_parameter'].sudo()
        legacy_map = {
            'account_loan_id': 'rod_cooperativa.account_loan_id',
            'account_egreso_id': 'rod_cooperativa.account_egreso_id',
            'account_monto_refinanciamiento': 'rod_cooperativa.account_monto_refinanciamiento',
            'account_monto_meses_interes': 'rod_cooperativa.account_monto_meses_interes',
        }
        fallback_vals = {}
        for field_name, param_key in legacy_map.items():
            if not new_loan[field_name]:
                raw_val = ICP.get_param(param_key)
                raw_str = str(raw_val).strip() if raw_val else ''
                if raw_str.isdigit() and raw_str != '0':
                    fallback_vals[field_name] = int(raw_str)
        if fallback_vals:
            new_loan.write(fallback_vals)

        # Limpia únicamente cuotas en Borrador del préstamo original y actualiza su estado
        draft_payments = self.data_loan_id.loan_payment_ids.filtered(lambda p: p.state == 'draft')
        if draft_payments:
            draft_payments.unlink()

        new_state = 'expansion' if self.flag_expansion else 'refinanced'
        self.data_loan_id.state = new_state

        return {
            'type': 'ir.actions.act_window',
            'name': _('Préstamo'),
            'view_mode': 'form',
            'res_model': 'loan.application',
            'res_id': new_loan.id,
            'target': 'current',
        }

    @api.depends(
        'amount_refinance', 'flag_expansion',
        'capital_rest', 'capital_rest_scheduled',
        'interest_days_rest', 'interest_days_rest_scheduled',
    )
    def _compute_amount_delivered(self):
        for rec in self:
            if not rec.flag_expansion:
                if rec.capital_rest_scheduled > 0:
                    rec.amount_delivered = round(
                        (rec.amount_refinance or 0.0)
                        - (rec.capital_rest_scheduled or 0.0)
                        - (rec.interest_days_rest_scheduled or 0.0),
                        2,
                    )
                else:
                    rec.amount_delivered = round(
                        (rec.amount_refinance or 0.0)
                        - (rec.capital_rest or 0.0)
                        - (rec.interest_days_rest or 0.0),
                        2,
                    )
            else:
                if rec.capital_rest_scheduled > 0:
                    rec.amount_delivered = round(
                        (rec.amount_refinance or 0.0) - (rec.capital_rest_scheduled or 0.0),
                        2,
                    )
                else:
                    rec.amount_delivered = round(
                        (rec.amount_refinance or 0.0) - (rec.capital_rest or 0.0),
                        2,
                    )
