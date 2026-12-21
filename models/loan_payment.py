from odoo import api, fields, models, tools, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import sql


# from server.odoo.tools.populate import compute


class LoanPayment(models.Model):
    _name = 'loan.payment'
    _description = 'Pagos de prestamos'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date asc'

    name = fields.Char(string='Codigo de pago', required=True)
    loan_application_ids = fields.Many2one('loan.application', string='Solicitud de prestamo', required=True)
    partner_id = fields.Many2one('res.partner', string='Socio', related='loan_application_ids.partner_id', store=True)

    type_loan = fields.Selection([('regular', 'Regular'), ('emergency', 'Emergencia')], string='Tipo de prestamo',
                                 related='loan_application_ids.type_loan')
    with_guarantor = fields.Selection(
        [('loan_guarantor', 'Prestamo regular con garantes'),
         ('no_loan_guarantor', 'Prestamo regular sin garantes'),
         ('mortgage', 'Prestamo hipotecario'),
         ('mortgage_especial', 'Prestamo especial')],
        string='Tipo de prestamo regular', related='loan_application_ids.with_guarantor', store=True)
    code_contact = fields.Char(string='Codigo de contacto', related='loan_application_ids.code_contact', store=True)
    ci_partner = fields.Char(string='Carnet de identidad', related='loan_application_ids.ci_partner', store=True)
    partner_status_especific = fields.Selection([('active_service', 'Servicio activo'),
                                                 ('letter_a', 'Letra "A" de disponibilidad'),
                                                 ('guest', 'Invitado'),
                                                 ('passive_reserve_a', 'Pasivo categoria "A"'),
                                                 ('passive_reserve_b', 'Pasivo categoria "B"'),
                                                 ('emergency_military', 'Prestamo emergencia militar'),
                                                 ('emergency_civil', 'Prestamo emergencia civil'),
                                                 ('leave', 'Baja')], string='Tipo de asociado',
                                                related='loan_application_ids.partner_id.partner_status_especific',
                                                store=True)
    type_payment = fields.Selection([('1', 'Abono'), ('2', 'Transferencia')], string='Tipo de pago')

    guarantor_one = fields.Many2one('res.partner', string='Garante 1', related='loan_application_ids.guarantor_one',
                                    store=True, tracking=True)
    guarantor_two = fields.Many2one('res.partner', string='Garante 2', related='loan_application_ids.guarantor_two',
                                    store=True, tracking=True)
    code_garantor_one = fields.Char(string='Codigo de garante 1', related='guarantor_one.code_contact', store=True)
    code_garantor_two = fields.Char(string='Codigo de garante 2', related='guarantor_two.code_contact', store=True)
    flag_collect_guarantors = fields.Boolean(string='Cobrar a garantes',
                                             related='loan_application_ids.flag_collect_guarantors', store=True)
    amount_desc_guarantor_one = fields.Float(string='Monto descontado garante 1', compute='_compute_guarantor_fields',
                                             store=True, digits=(16, 2))
    amount_desc_guarantor_two = fields.Float(string='Monto descontado garante 2', compute='_compute_guarantor_fields',
                                             store=True, digits=(16, 2))

    date = fields.Date(string='Fecha pivote', required=True)
    date_payment = fields.Date(string='Fecha de pago')
    period = fields.Char(string='Periodo', compute='_compute_period', store=True)

    # Moneda base (Bs) = la de la compañía
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one('res.currency', string='Moneda (Bs)', related='company_id.currency_id', store=True,
                                  readonly=True)
    # Moneda USD fija
    currency_id_dollar = fields.Many2one('res.currency', string='Moneda (USD)',
                                         default=lambda self: self.env.ref('base.USD'), readonly=True)
    loan_currency_mode = fields.Selection(
        related='loan_application_ids.loan_currency_mode',
        string='Moneda del préstamo',
        store=True,
        readonly=True,
    )

    capital_initial = fields.Float(string='Capital inicial', currency_field='currency_id_dollar')
    capital_initial_bs = fields.Float(string='Capital inicial (Bs)', currency_field='currency_id')
    capital_index_initial = fields.Float(string='Capital', currency_field='currency_id_dollar')
    mount = fields.Float(string='Cuota fija', currency_field='currency_id_dollar')
    mount_bs = fields.Float(string='Cuota fija (Bs)', currency_field='currency_id')
    interest = fields.Float(string='Interes', compute='_compute_interest', store=True,
                            currency_field='currency_id_dollar')
    interest_base = fields.Float(string='0.7%', compute='_compute_interest', store=True,
                                 currency_field='currency_id_dollar')
    interest_mortgage = fields.Float(string='Interes H.', compute='_compute_interest', store=True,
                                     currency_field='currency_id_dollar')
    interest_mortgage_bs = fields.Float(string='Interes H. Bs', store=True,
                                        currency_field='currency_id')
    interest_base_mortgage = fields.Float(string='Int.Hip.%', compute='_compute_interest', digits=(16, 2), store=True,
                                          currency_field='currency_id_dollar')
    interest_base_mortgage_bs = fields.Float(string='Int.Hip.% Bs', digits=(16, 2), store=True,
                                             currency_field='currency_id')
    # interest_especial = fields.Float(string='Interes especial', compute='_compute_interest', digits=(16, 2), store=True,currency_field='currency_id_dollar')
    # interest_base_especial = fields.Float(string='0.3%', compute='_compute_interest', digits=(16, 2), store=True,currency_field='currency_id_dollar')
    res_social = fields.Float(string='F.C. 0.04%', compute='_compute_interest', digits=(16, 2), store=True,
                              currency_field='currency_id_dollar')
    res_mortgage = fields.Float(string='P.H. 0.04%', compute='_compute_interest', digits=(16, 2), store=True,
                                currency_field='currency_id_dollar')
    balance_capital = fields.Float(string='Saldo capital', compute='_compute_interest', digits=(16, 2),
                                   currency_field='currency_id_dollar', store=True)
    balance_capital_bs = fields.Float(string='Saldo capital Bs', digits=(16, 2), currency_field='currency_id',
                                      store=True)
    percentage_amount_min_def = fields.Float(string='%MINDEF', digits=(16, 2), store=True,
                                             currency_field='currency_id_dollar')
    commission_min_def = fields.Float(string='0.25% MINDEF', digits=(16, 2), store=True,
                                      currency_field='currency_id_dollar')
    coa_commission = fields.Float(string='%COA', currency_field='currency_id_dollar')
    coa_commission_bs = fields.Float(string='%COA Bs', currency_field='currency_id')
    interest_month_surpluy = fields.Float(string='D/E', digits=(16, 2), store=True, currency_field='currency_id_dollar')

    amount_total = fields.Float(string='D/MINDEF $', digits=(16, 2), currency_field='currency_id_dollar')
    amount_total_bs = fields.Float(string='D/MINDEF Bs', digits=(16, 2), store=True, currency_field='currency_id')
    amount_returned_coa = fields.Float(string='Monto devuelto COA', digits=(16, 2), store=True,
                                       currency_field='currency_id')
    amount_payment = fields.Float(string='Monto a pagar', digits=(16, 2), store=True, currency_field='currency_id')
    state = fields.Selection(
        [('draft', 'Borrador'),
         ('scheduled', 'Programado'),
         ('transfer', 'Transferencia bancaria'),
         ('ministry_defense', 'Ministerio de defensa'),
         ('ministry_defense_warrantor', 'Ministerio de defensa garantes'),
         ('not_discounted', 'No descontado'),
         ('debt_settlement_mindef', 'Liquidacion de deuda MINDEF'),
         ('debt_settlement_deposit', 'Liquidacion de deuda por deposito'),
         ('debt_settlement_contributions', 'Liquidacion de deuda con aportes'),
         ('amortization', 'Amortizacion'),
         ('payment_mora', 'Descuento con mora'),
         ('scheduled_mora', 'Programado con mora')], string='Estado',
        default='draft', tracking=True)

    flag_state = fields.Selection([
        ('init', 'Inicio'),
        ('verificate', 'Verificación'),
        ('approval', 'Aprobar'),
        ('progress', 'En Proceso'),
        ('liquidation_process', 'Proceso de liquidación'),
        ('done', 'Concluido'),
        ('refinanced', 'Refinanciado'),
        ('expansion', 'Ampliación'),
        ('cancel', 'Cancelado'),
        ('observed', 'Observado'),
    ], string='Flag state', related='loan_application_ids.state', store=True)

    capital_index_initial_bolivianos = fields.Float(string='Capital BS', compute='_compute_bolivianos', store=True,
                                                    digits=(16, 2), currency_field='currency_id')
    interest_bolivianos = fields.Float(string='Interes BS', store=True, digits=(16, 2), currency_field='currency_id')
    interest_base_bolivianos = fields.Float(string='0.7% BS', compute='_compute_bolivianos', store=True, digits=(16, 2),
                                            currency_field='currency_id')
    res_social_bolivianos = fields.Float(string='F.C. BS', compute='_compute_bolivianos', store=True, digits=(16, 2),
                                         currency_field='currency_id')
    percentage_amount_min_def_bolivianos = fields.Float(string='%MINDEF BS', compute='_compute_bolivianos', store=True,
                                                        digits=(16, 2), currency_field='currency_id')
    interest_month_surpluy_bolivianos = fields.Float(string='D/E BS', compute='_compute_bolivianos', store=True,
                                                     digits=(16, 2), currency_field='currency_id')
    amount_total_bolivianos = fields.Float(string='DIF/MINDEF Bs', compute='_compute_bolivianos', digits=(16, 2),
                                           store=True, currency_field='currency_id')
    res_mortgage_bolivianos = fields.Float(string='P.H. BS', store=True, digits=(16, 2), currency_field='currency_id')

    account_move_id = fields.Many2one('account.move', string='Asiento contable')
    state_account = fields.Selection([('draft', 'Borrador'), ('posted', 'Contabilizado'), ('cancel', 'Cancelado')],
                                     default='draft', related='account_move_id.state', store=True)

    account_income_id = fields.Many2one('account.account', string='Cuenta de ingreso')
    account_capital_index_id = fields.Many2one('account.account', string='Cuenta de capital')
    account_interest_base = fields.Many2one('account.account', string='Interes 0.7%')
    account_res_social = fields.Many2one('account.account', string='Fondo por Contingencia 0.04%')
    account_percentage_mindef = fields.Many2one('account.account', string='Porcentaje Min. Defensa')
    account_overage_days = fields.Many2one('account.account', string='Dias excedentes')
    account_overage_amount = fields.Many2one('account.account', string='Cuenta Monto excedente')

    journal_id = fields.Many2one('account.journal', string='Diario')
    amount_income = fields.Monetary(string='Monto ingreso')
    amount_capital_index = fields.Monetary(string='Monto Capital', digits=(16, 2), store=True,
                                           currency_field='currency_id_dollar')
    amount_interest = fields.Monetary(string='Monto interes', digits=(16, 2), store=True,
                                      currency_field='currency_id_dollar')
    amount_res_social = fields.Monetary(string='Monto contingencia', digits=(16, 2), store=True,
                                        currency_field='currency_id_dollar')
    amount_percentage_mindef = fields.Monetary(string='Monto porcentaje MINDEF', digits=(16, 2), store=True,
                                               currency_field='currency_id_dollar')
    amount_overage_days = fields.Monetary(string='Monto Dias D/E', digits=(16, 2), store=True,
                                          currency_field='currency_id_dollar')
    amount_overage = fields.Monetary(string='Monto excedente', digits=(16, 2), store=True,
                                     currency_field='currency_id_dollar')

    amount_interest_bs = fields.Float(string='Monto interes Bs', compute='_onchange_values_amount', digits=(16, 2),
                                      store=True, currency_field='currency_id')
    amount_capital_index_bs = fields.Float(string='Monto Capital Bs', compute='_onchange_values_amount', digits=(16, 2),
                                           store=True, currency_field='currency_id')
    amount_res_social_bs = fields.Float(string='Monto contingencia Bs', compute='_onchange_values_amount',
                                        digits=(16, 2), store=True, currency_field='currency_id')
    amount_percentage_mindef_bs = fields.Float(string='Monto porcentaje MINDEF Bs', compute='_onchange_values_amount',
                                               digits=(16, 4), store=True, currency_field='currency_id')
    amount_overage_days_bs = fields.Float(string='Monto Dias D/E Bs', compute='_onchange_values_amount', digits=(16, 2),
                                          store=True, currency_field='currency_id')
    amount_overage_bs = fields.Float(string='Monto excedente Bs', compute='_onchange_values_amount', digits=(16, 2),
                                     store=True, currency_field='currency_id')

    amount_sum = fields.Float(string='Total', compute='_sum_total', digits=(16, 2), store=True,
                              currency_field='currency_id')
    amount_sum_bs = fields.Float(string='Total Bs', compute='_onchange_values_amount', digits=(16, 2), store=True,
                                 currency_field='currency_id')

    date_scheduled = fields.Date(string='Fecha programada', help="Fecha programada para el pago del préstamo")
    special_case = fields.Boolean(string='Caso especial', related='loan_application_ids.special_case', store=True)

    date_initial_mora = fields.Date(string='Fecha inicial de mora')
    date_end_mora = fields.Date(string='Fecha fin de mora')
    days_mora = fields.Integer(string='Días de mora')
    amount_mora = fields.Float(string='Monto de mora', digits=(16, 2), compute='_calculate_mora', store=True,
                               currency_field='currency_id_dollar')
    amount_mora_bs = fields.Float(string='Monto de mora Bs', compute='_onchange_amount_mora', digits=(16, 2),
                                  store=True, currency_field='currency_id')
    amount_total_original = fields.Float(string='Desc Original', digits=(16, 2), store=True,
                                         currency_field='currency_id_dollar')
    mora_applied = fields.Boolean(string='Mora aplicada', store=True, default=False)
    sancion = fields.Boolean(string='Sanción', store=True, default=False)

    def _auto_init(self):
        if sql.table_exists(self.env.cr, self._table) and not sql.column_exists(
            self.env.cr, self._table, 'loan_currency_mode'
        ):
            sql.create_column(self.env.cr, self._table, 'loan_currency_mode', 'varchar')
            if sql.table_exists(self.env.cr, 'loan_application') and sql.column_exists(
                self.env.cr, 'loan_application', 'loan_currency_mode'
            ):
                self.env.cr.execute("""
                    UPDATE loan_payment lp
                       SET loan_currency_mode = COALESCE(la.loan_currency_mode, 'usd')
                      FROM loan_application la
                     WHERE lp.loan_application_ids = la.id
                       AND lp.loan_currency_mode IS NULL
                """)
            self.env.cr.execute(
                "UPDATE loan_payment SET loan_currency_mode = 'usd' WHERE loan_currency_mode IS NULL"
            )
        return super(LoanPayment, self)._auto_init()

    def _get_exchange_rate(self, rounded=False):
        self.ensure_one()
        mode = self.loan_currency_mode or self.loan_application_ids.loan_currency_mode
        if mode == 'bob':
            return 1.0
        rate = self.currency_id_dollar.inverse_rate if self.currency_id_dollar and self.currency_id_dollar.inverse_rate else 6.96
        return round(rate, 2) if rounded else rate

    @api.depends('capital_index_initial', 'interest', 'res_social', 'percentage_amount_min_def',
                 'interest_month_surpluy')
    def _compute_bolivianos(self):
        for rec in self:
            rate_round = rec._get_exchange_rate(rounded=True)
            rate_exact = rec._get_exchange_rate(rounded=False)
            rec.capital_index_initial_bolivianos = rec.capital_index_initial * rate_round
            rec.interest_base_bolivianos = rec.interest_base * rate_round
            rec.res_social_bolivianos = rec.res_social * rate_exact
            rec.percentage_amount_min_def_bolivianos = rec.percentage_amount_min_def * rate_round
            rec.interest_month_surpluy_bolivianos = rec.interest_month_surpluy * rate_round
            rec.amount_total_bolivianos = (rec.capital_index_initial_bolivianos + rec.interest_base_bolivianos +
                                           rec.res_social_bolivianos + rec.percentage_amount_min_def_bolivianos + rec.interest_month_surpluy_bolivianos)
            rec.capital_initial_bs = rec.capital_initial * rate_exact

    @api.onchange('amount_total')
    def _change_amount_total_bs(self):
        for rec in self:
            rec.amount_total_bs = rec.amount_total * rec._get_exchange_rate(rounded=False)

    @api.depends('date')
    def _compute_period(self):
        for rec in self:
            rec.period = rec.date.strftime('%m/%Y') if rec.date else ''

    # @api.depends('mount')
    # def _compute_interest(self):
    #     for rec in self:
    #         rec.interest = rec.mount * 0.1

    @api.depends('capital_initial', 'capital_index_initial', 'balance_capital', 'interest', 'res_social')
    def _compute_interest(self):
        percentage_interest = float(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.monthly_interest'))
        contingency_found = float(self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.contingency_fund'))
        interest = (percentage_interest + contingency_found) / 100
        mortgage_loan = float(self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.mortgage_loan'))
        percentage_interest_mortgage = float(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.monthly_interest_mortgage'))
        interest_mortgage = (percentage_interest_mortgage + mortgage_loan) / 100

        mortgage_loan_especial = float(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.mortgage_especial_loan'))
        monthly_interest_mortgage_especial = float(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.monthly_interest_mortgage_especial'))
        interest_mortgage_especial = round((monthly_interest_mortgage_especial + mortgage_loan_especial) / 100, 5)
        special_states = (
            'amortization',
            'debt_settlement_mindef',
            'debt_settlement_deposit',
            'debt_settlement_contributions',
        )

        for rec in self:
            rec.interest = 0.0
            rec.interest_base = 0.0
            rec.interest_mortgage = 0.0
            rec.interest_base_mortgage = 0.0
            rec.res_social = 0.0
            rec.res_mortgage = 0.0
            guarantor_type = rec.loan_application_ids.with_guarantor
            if rec.state not in special_states:
                if guarantor_type in ('loan_guarantor', 'no_loan_guarantor'):
                    rec.interest = rec.capital_initial * interest
                    rec.interest_base = rec.capital_initial * (percentage_interest / 100.0)
                    rec.res_social = round(rec.capital_initial * (contingency_found / 100.0), 2)
                    rec.capital_index_initial = round(rec.mount - rec.interest, 2)

                elif guarantor_type == 'mortgage':
                    rec.interest_mortgage = rec.capital_initial * interest_mortgage
                    rec.interest_base_mortgage = rec.capital_initial * (percentage_interest_mortgage / 100.0)
                    rec.res_mortgage = round(rec.capital_initial * (mortgage_loan / 100.0), 2)
                    rec.capital_index_initial = round(rec.mount - rec.interest_mortgage, 2)

                elif guarantor_type == 'mortgage_especial':
                    rec.interest_mortgage = rec.capital_initial * interest_mortgage_especial
                    rec.interest_base_mortgage = rec.capital_initial * (mortgage_loan_especial / 100.0)
                    rec.res_mortgage = round(rec.capital_initial * (monthly_interest_mortgage_especial / 100.0), 2)
                    rec.capital_index_initial = round(rec.mount - rec.interest_mortgage, 2)

            rec.balance_capital = rec.capital_initial - rec.capital_index_initial
            if rec.state not in special_states:
                if -1.0 <= rec.balance_capital <= 1.0:
                    if guarantor_type in ('loan_guarantor', 'no_loan_guarantor'):
                        rec.capital_index_initial = round(rec.mount - rec.interest + rec.balance_capital, 2)
                    elif guarantor_type in ('mortgage', 'mortgage_especial'):
                        rec.capital_index_initial = round(rec.mount - rec.interest_mortgage + rec.balance_capital, 2)
                    rec.balance_capital = rec.capital_initial - rec.capital_index_initial
                if guarantor_type in ('loan_guarantor', 'no_loan_guarantor'):
                    rec.res_social = rec.capital_initial * round((contingency_found / 100), 4)
                elif guarantor_type == 'mortgage':
                    rec.res_mortgage = rec.capital_initial * round((mortgage_loan / 100), 4)
                elif guarantor_type == 'mortgage_especial':
                    rec.res_mortgage = rec.capital_initial * round((monthly_interest_mortgage_especial / 100), 4)

            rec.amount_total = (
                round(rec.mount, 2) + round(rec.percentage_amount_min_def, 2) + round(rec.interest_month_surpluy, 2)
                if rec.state not in special_states
                else rec.capital_index_initial + rec.interest_month_surpluy
            )
            rec._change_amount_total_bs()
            rec.action_change_dollar()

    def open_loan_payment(self, context=None):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Model Title',
            'view_type': 'form',
            'view_mode': 'form',
            'res_model': self._name,
            'res_id': self.id,
            'target': 'current',
        }

    def confirm_payment(self):
        for record in self:
            if record.state == 'draft':
                record.write({'state': 'transfer'})

    def confirm_ministry_defense(self):
        for record in self:
            if record.state == 'draft' or record.state == 'scheduled':
                record.write({'state': 'ministry_defense'})

    def draft_massive(self):
        if not self.env.su and not self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_administrator'):
            raise AccessError(_("Solo el rol Administrador puede pasar pagos a Borrador de forma masiva."))
        posted_payments = self.filtered(lambda r: r.account_move_id and r.account_move_id.state == 'posted')
        if posted_payments:
            details = ', '.join(
                f"{p.name or p.id} ({p.account_move_id.name or p.account_move_id.id})"
                for p in posted_payments[:5]
            )
            if len(posted_payments) > 5:
                details += f" y {len(posted_payments) - 5} más"
            raise ValidationError(_(
                "No se pueden pasar a Borrador pagos con asiento contable publicado: %s. "
                "Primero debe cancelar o pasar a borrador el asiento en Contabilidad."
            ) % details)
        for record in self:
            record.write({'state': 'draft'})

    def debt_settlement_min_def(self):
        for record in self:
            if record.state == 'draft':
                record.write({'state': 'debt_settlement_mindef'})

    def debt_settlement_deposit(self):
        for record in self:
            if record.state == 'draft':
                record.write({'state': 'debt_settlement_deposit'})

    def debt_settlement_contributions(self):
        for record in self:
            if record.state == 'draft':
                record.write({'state': 'debt_settlement_contributions'})

    @api.onchange('amount_payment')
    def _onchange_amount_payment(self):
        for record in self:
            if record.amount_payment < record.amount_total_bs:
                raise ValidationError('El pago no puede ser menor al establecido en el plan de pagos.')
            else:
                record.amount_returned_coa = 0

    def create_account_move(self):
        if not self.env.su and not (
            self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_operator')
            or self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_administrator')
        ):
            raise AccessError(_(
                "Solo los roles Operador o Administrador pueden generar asientos contables de pagos."
            ))

        last_move = False
        for rec in self:
            if rec.account_move_id and rec.account_move_id.state != 'cancel':
                last_move = rec.account_move_id
                continue
            if rec.state not in ('transfer', 'amortization'):
                raise ValidationError(_(
                    "Solo se puede generar el asiento contable para pagos en estado 'Transferencia bancaria' o 'Amortización'."
                ))
            if not rec.date_payment:
                raise ValidationError(_("Debe registrar la Fecha de pago antes de generar el asiento contable."))

            amount_payment_bs = round(rec.amount_payment or 0.0, 2)
            if amount_payment_bs <= 0:
                raise ValidationError(_("El Monto a pagar debe ser mayor a 0 antes de generar el asiento contable."))

            journal_id = rec.journal_id.id if rec.journal_id else rec.loan_application_ids.journal_income_id.id
            if not journal_id:
                raise ValidationError(_("Debe seleccionar un Diario de Ingreso antes de generar el asiento."))

            # Si aún no se poblaron los rubros contables en Bs (p.ej. ejecutado desde vista lista), inicializarlos automáticamente
            if not any([
                rec.amount_capital_index_bs,
                rec.amount_interest_bs,
                rec.amount_res_social_bs,
                rec.amount_percentage_mindef_bs,
                rec.amount_overage_days_bs,
            ]):
                rec._onchange_account_income_id()
                rec._onchange_values_amount()

            amount = 0.0
            move_line = []
            income_account_id = rec.account_income_id.id if rec.account_income_id else rec.loan_application_ids.account_income.id
            if not income_account_id:
                raise ValidationError(_("Debe seleccionar una Cuenta de Ingreso antes de generar el asiento."))
            move_line.append((0, 0, {
                'account_id': income_account_id,
                'debit': amount_payment_bs,
                'credit': 0,
                'partner_id': rec.loan_application_ids.partner_id.id,
                'amount_currency': 0
            }))

            cap_bs = round(rec.amount_capital_index_bs or 0.0, 2)
            int_bs = round(rec.amount_interest_bs or 0.0, 2)
            res_bs = round(rec.amount_res_social_bs or 0.0, 2)
            mindef_bs = round(rec.amount_percentage_mindef_bs or 0.0, 2)
            days_bs = round(rec.amount_overage_days_bs or 0.0, 2)
            overage_bs = round(rec.amount_overage or 0.0, 2)

            if cap_bs < 0 or int_bs < 0 or res_bs < 0 or mindef_bs < 0 or days_bs < 0 or overage_bs < 0:
                raise ValidationError(_("Los montos de los rubros contables del pago no pueden ser negativos."))

            if cap_bs > 0:
                capital_account_id = rec.account_capital_index_id.id if rec.account_capital_index_id else rec.loan_application_ids.account_capital_index_id.id
                if not capital_account_id:
                    raise ValidationError(_("Debe seleccionar una Cuenta de Capital antes de generar el asiento."))
                move_line.append((0, 0, {
                    'account_id': capital_account_id,
                    'debit': 0, 'credit': cap_bs,
                    'partner_id': rec.loan_application_ids.partner_id.id,
                    'amount_currency': 0
                }))
                amount = round(amount + cap_bs, 2)
            if int_bs > 0:
                interest_account_id = rec.account_interest_base.id if rec.account_interest_base else rec.loan_application_ids.account_interest_base.id
                if not interest_account_id:
                    raise ValidationError(_("Debe seleccionar una Cuenta de Interés antes de generar el asiento."))
                move_line.append((0, 0, {
                    'account_id': interest_account_id,
                    'debit': 0, 'credit': int_bs,
                    'partner_id': rec.loan_application_ids.partner_id.id,
                    'amount_currency': 0
                }))
                amount = round(amount + int_bs, 2)
            if res_bs > 0:
                res_social_account_id = rec.account_res_social.id if rec.account_res_social else rec.loan_application_ids.account_interest_surplus.id
                if not res_social_account_id:
                    raise ValidationError(_("Debe seleccionar una Cuenta de Fondo por Contingencia antes de generar el asiento."))
                move_line.append((0, 0, {
                    'account_id': res_social_account_id,
                    'debit': 0, 'credit': res_bs,
                    'partner_id': rec.loan_application_ids.partner_id.id,
                    'amount_currency': 0
                }))
                amount = round(amount + res_bs, 2)
            if mindef_bs > 0:
                mindef_account_id = rec.account_percentage_mindef.id if rec.account_percentage_mindef else rec.loan_application_ids.account_percentage_mindef.id
                if not mindef_account_id:
                    raise ValidationError(_("Debe seleccionar una Cuenta de Porcentaje Min. Defensa antes de generar el asiento."))
                move_line.append((0, 0, {
                    'account_id': mindef_account_id,
                    'debit': 0, 'credit': mindef_bs,
                    'partner_id': rec.loan_application_ids.partner_id.id,
                    'amount_currency': 0
                }))
                amount = round(amount + mindef_bs, 2)
            if days_bs > 0:
                overage_days_account_id = rec.account_overage_days.id if rec.account_overage_days else rec.loan_application_ids.account_surpluy_days.id
                if not overage_days_account_id:
                    raise ValidationError(_("Debe seleccionar una Cuenta de Días Excedentes antes de generar el asiento."))
                move_line.append((0, 0, {
                    'account_id': overage_days_account_id,
                    'debit': 0, 'credit': days_bs,
                    'partner_id': rec.loan_application_ids.partner_id.id,
                    'amount_currency': 0
                }))
                amount = round(amount + days_bs, 2)
            if overage_bs > 0:
                overage_account_id = rec.account_overage_amount.id if rec.account_overage_amount else rec.loan_application_ids.account_surpluy_days.id
                if not overage_account_id:
                    raise ValidationError(_("Debe seleccionar una Cuenta de Monto Excedente antes de generar el asiento."))
                move_line.append((0, 0, {
                    'account_id': overage_account_id,
                    'debit': 0, 'credit': overage_bs,
                    'partner_id': rec.loan_application_ids.partner_id.id,
                    'amount_currency': 0
                }))
                amount = round(amount + overage_bs, 2)

            diff = round(amount_payment_bs - amount, 2)
            if diff > 0:
                overage_account_id = rec.account_overage_amount.id if rec.account_overage_amount else rec.loan_application_ids.account_surpluy_days.id
                if not overage_account_id:
                    raise ValidationError(_("Debe seleccionar una Cuenta de Monto Excedente antes de generar el asiento."))
                move_line.append((0, 0, {
                    'account_id': overage_account_id,
                    'debit': 0, 'credit': diff,
                    'partner_id': rec.loan_application_ids.partner_id.id,
                    'amount_currency': 0
                }))
                amount = round(amount + diff, 2)
            elif diff < 0:
                raise ValidationError(_(
                    "El monto pagado (%.2f Bs.) es menor a la suma de los rubros contables (%.2f Bs., diferencia: %.2f Bs.). "
                    "Verifique los importes del pago antes de generar el asiento."
                ) % (amount_payment_bs, amount, diff))

            total_debit = round(sum(line[2]['debit'] for line in move_line), 2)
            total_credit = round(sum(line[2]['credit'] for line in move_line), 2)
            if total_debit <= 0 or total_debit != total_credit:
                raise ValidationError(_(
                    "El asiento de ingreso no cuadra (Debe: %.2f Bs. / Haber: %.2f Bs.)."
                ) % (total_debit, total_credit))

            move_vals = {
                "date": rec.date_payment,
                "journal_id": journal_id,
                "ref": "PAGO PREST " + (rec.loan_application_ids.partner_id.name or '') + " " + (rec.period or ''),
                "state": "draft",
                "line_ids": move_line,
            }
            account_move_id = rec.env['account.move'].create(move_vals)
            rec.account_move_id = account_move_id.id
            account_move_id.loan_payment_id = rec.id
            last_move = account_move_id

        if len(self) == 1 and last_move:
            return {
                'name': _('Asiento de Ingreso de Préstamo'),
                'type': 'ir.actions.act_window',
                'res_model': 'account.move',
                'view_mode': 'form',
                'res_id': last_move.id,
                'views': [(False, 'form')],
                'target': 'current',
            }

    @api.onchange('account_income_id')
    def _onchange_account_income_id(self):
        for record in self:
            record.amount_income = record.amount_payment
            record.amount_capital_index = record.capital_index_initial
            if record.with_guarantor in ('mortgage', 'mortgage_especial'):
                record.amount_interest = record.interest_base_mortgage
                record.amount_res_social = record.res_mortgage
            else:
                record.amount_interest = record.interest_base
                record.amount_res_social = record.res_social
            record.amount_percentage_mindef = record.percentage_amount_min_def
            record.amount_overage_days = record.interest_month_surpluy

    @api.depends('amount_income', 'amount_capital_index', 'amount_interest', 'amount_res_social',
                 'amount_percentage_mindef', 'amount_overage_days', 'amount_overage')
    def _onchange_values_amount(self):
        for record in self:
            rate = record._get_exchange_rate(rounded=False)
            record.amount_interest_bs = record.amount_interest * rate
            record.amount_capital_index_bs = record.amount_capital_index * rate
            record.amount_res_social_bs = record.amount_res_social * rate
            record.amount_percentage_mindef_bs = record.amount_percentage_mindef * rate
            record.amount_overage_days_bs = record.amount_overage_days * rate
            # record.amount_sum_bs = record.amount_sum * record.currency_id_dollar.inverse_rate

    @api.depends('amount_capital_index', 'amount_interest', 'amount_res_social', 'amount_percentage_mindef',
                 'amount_overage_days', 'amount_overage')
    def _sum_total(self):
        for record in self:
            record.amount_sum = record.amount_capital_index + record.amount_interest + record.amount_res_social + record.amount_percentage_mindef + record.amount_overage_days
            record.amount_sum_bs = record.amount_capital_index_bs + record.amount_interest_bs + record.amount_res_social_bs + record.amount_percentage_mindef_bs + record.amount_overage_days_bs
            if record.amount_income > record.amount_sum_bs:
                record.amount_overage = record.amount_income - record.amount_sum_bs

    @api.depends('flag_collect_guarantors', 'guarantor_one', 'guarantor_two')
    def _compute_guarantor_fields(self):
        for rec in self:
            if rec.flag_collect_guarantors:
                rec.amount_desc_guarantor_one = rec.amount_total_bs * 0.5 if rec.guarantor_one else 0
                rec.amount_desc_guarantor_two = rec.amount_total_bs * 0.5 if rec.guarantor_two else 0
            else:
                rec.amount_desc_guarantor_one = 0
                rec.amount_desc_guarantor_two = 0

    def create_report_excel(self):
        action = self.env["ir.actions.actions"]._for_xml_id("rod_cooperativa.action_loan_payment_excel")
        action['context'] = {
            'active_model': 'loan.payment',
            'active_ids': self.ids,
        }
        return action

    def confirm_ministry_defense_warrantor(self):
        for record in self:
            if record.state == 'draft' or record.state == 'scheduled':
                record.write({'state': 'ministry_defense_warrantor'})

    def not_discounted_loan(self):
        for rec in self:
            if rec.state == 'draft' or rec.state == 'scheduled':
                rec.state = 'not_discounted'
                rec.message_post(body="El prestamo ha sido marcado como NO DESCONTADO correctamente.")
                # Aquí podrías agregar lógica adicional si es necesario, como enviar notificaciones o actualizar otros registros.
            else:
                raise ValidationError('No se puede marcar como no descontado este pago.')

    def _get_mora_params(self):
        mora_interest = float(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.mora_interest', default=0))
        grace_days = int(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.days_grace', default=0))
        return grace_days, mora_interest

    def _compute_mora_core(self, as_of=None):
        self.ensure_one()
        if self.state in ('payment_mora', 'scheduled_mora'):
            if not self.date_initial_mora:
                return 0, 0.0
            as_of = self.date_end_mora or fields.Date.context_today(self) if as_of is None else as_of
            grace_days, mora_interest = self._get_mora_params()
            if mora_interest == 0:
                validation = 'El interés de mora no ha sido configurado. Por favor, configurelo en los parámetros del sistema.'
                raise ValidationError(validation)
            days_mora = max((as_of - self.date_initial_mora).days, 0)
            # Se mantiene la regla actual de tasa y no se descuentan grace_days para no alterar cálculos históricos
            if self.sancion:
                daily_rate = (mora_interest / 100)
            else:
                daily_rate = (mora_interest / 100) / 30
            overdue_capital = round(self.capital_index_initial * days_mora * daily_rate, 2)
            return days_mora, overdue_capital
        else:
            return 0, 0.0

    @api.depends('state', 'date_initial_mora', 'date_end_mora', 'capital_index_initial', 'sancion')
    def _calculate_mora(self):
        for rec in self:
            days, overdue_capital = rec._compute_mora_core()
            rec.amount_mora = overdue_capital
            rec.days_mora = days

    def action_pay_mora(self):
        for record in self:
            if record.state == 'not_discounted':
                if not record.date_initial_mora:
                    raise ValidationError(
                        "Debes completar la fecha inicial de mora antes de pasar a Descuento con mora."
                    )
                record.write({'state': 'payment_mora'})

    @api.depends('amount_mora')
    def _onchange_amount_mora(self):
        for rec in self:
            rec.amount_mora_bs = rec.amount_mora * rec._get_exchange_rate(rounded=False)

    def _compute_base_total_now(self):
        self.ensure_one()
        if (self.amount_total or 0.0) > 0.0:
            return round(self.amount_total, 2)
        return (self.capital_index_initial or 0.0) + (self.interest_month_surpluy or 0.0)

    def _apply_mora_to_amount_total(self):
        self.ensure_one()
        days, overdue_capital = self._compute_mora_core()
        self.write({
            'amount_mora': overdue_capital,
            'days_mora': days,
        })
        base_total = self.amount_total_original or self._compute_base_total_now()
        new_total = base_total + (overdue_capital or 0.0)
        self.write({
            'amount_total_original': base_total,
            'amount_total': new_total,
            'amount_total_bs': new_total * self._get_exchange_rate(rounded=False),
            'mora_applied': True,
        })

    def _unapply_mora_if_any(self):
        self.ensure_one()
        if self.mora_applied:
            base_total = self.amount_total_original or self._compute_base_total_now()
            self.write({
                'amount_mora': 0.0,
                'days_mora': 0,
                'amount_total': base_total,
                'amount_total_bs': base_total * self._get_exchange_rate(rounded=False),
                'amount_total_original': base_total,
                'mora_applied': False,
            })

    @api.model
    def create(self, vals):
        rec = super().create(vals)
        # Fija el original a la creación si no viene
        if not rec.amount_total_original:
            rec.amount_total_original = rec._compute_base_total_now()
        return rec

    def write(self, vals):
        protected_fields = {
            'state',
            'date_payment',
            'amount_payment',
            'amount_total',
            'amount_total_bs',
            'amount_returned_coa',
            'capital_initial',
            'capital_index_initial',
            'mount',
            'interest_month_surpluy',
            'percentage_amount_min_def',
            'amount_income',
            'amount_capital_index',
            'amount_interest',
            'amount_res_social',
            'amount_percentage_mindef',
            'amount_overage_days',
            'amount_overage',
            'date_initial_mora',
            'date_end_mora',
            'amount_mora',
            'amount_mora_bs',
            'sancion',
        }
        if not self.env.su and protected_fields.intersection(vals.keys()):
            posted_payments = self.filtered(lambda r: r.account_move_id and r.account_move_id.state == 'posted')
            if posted_payments:
                details = ', '.join(
                    f"{p.name or p.id} ({p.account_move_id.name or p.account_move_id.id})"
                    for p in posted_payments[:5]
                )
                if len(posted_payments) > 5:
                    details += f" y {len(posted_payments) - 5} más"
                raise ValidationError(_(
                    "No se puede modificar el estado, la fecha de pago ni los montos de cuotas "
                    "con asiento contable publicado: %s. Primero debe cancelar o pasar a borrador "
                    "el asiento en Contabilidad."
                ) % details)

        # Estados previos para detectar transición
        prev = {r.id: (r.state, r.mora_applied) for r in self}
        res = super().write(vals)

        mora_states = ('payment_mora', 'scheduled_mora')
        if 'state' in vals:
            for rec in self:
                old_state, old_mora_applied = prev.get(rec.id, (None, False))
                # Si entra a estado de mora y aún no aplicamos
                if old_state not in mora_states and rec.state in mora_states and not rec.mora_applied:
                    rec._apply_mora_to_amount_total()
                # Si sale de un estado de mora, revertir
                elif old_state in mora_states and rec.state not in mora_states and rec.mora_applied:
                    rec._unapply_mora_if_any()
        return res

    def unlink(self):
        non_draft = self.filtered(lambda r: r.state != 'draft')
        if non_draft:
            state_labels = dict(self._fields['state'].selection)
            details = ', '.join(
                f"{p.name or p.id} ({state_labels.get(p.state, p.state)})"
                for p in non_draft[:5]
            )
            if len(non_draft) > 5:
                details += f" y {len(non_draft) - 5} más"
            raise ValidationError(_(
                "No se pueden eliminar pagos que no estén en estado Borrador: %s."
            ) % details)
        return super().unlink()

    def scheduled_mora(self):
        for record in self:
            if record.state == 'draft':
                # Validación: ambos campos deben tener valor
                if not record.date_initial_mora or not record.date_end_mora:
                    raise ValidationError(
                        "Debes completar las fechas de inicio y fin de mora antes de programar la mora."
                    )
                record.write({'state': 'scheduled_mora'})

    def _check_admin_role(self, action_label=None):
        if self.env.su:
            return
        if not self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_administrator'):
            raise AccessError(_(
                "Solo el rol Administrador puede ejecutar '%s'."
            ) % (action_label or _("esta acción de mantenimiento")))

    def update_amount_total_original(self):
        self._check_admin_role(_("Actualizar monto original"))
        ctx = dict(self.env.context, mail_notrack=True, tracking_disable=True)
        # No sobrescribir cuotas con mora ya aplicada para no perder el monto base original
        targets = self.with_context(ctx).filtered(lambda r: not r.mora_applied)
        for rec in targets:
            rec.amount_total_original = rec.amount_total
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Monto original actualizado"),
                'message': _("Se actualizaron %s cuota(s) (omitiendo cuotas con mora aplicada).") % len(targets),
                'sticky': False,
                'type': 'success',
            }
        }

    def action_update_exchange_rate(self):
        """Acción de servidor para recalcular equivalencias en Bs en lote (solo Administrador)."""
        self._check_admin_role(_("Cambiar tipo de cambio"))
        ctx = dict(self.env.context, mail_notrack=True, tracking_disable=True)
        records = self.with_context(ctx)
        records.action_change_dollar()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Tipo de cambio actualizado"),
                'message': _("Se actualizaron %s cuota(s).") % len(records),
                'sticky': False,
                'type': 'success',
            }
        }

    def action_change_dollar(self):
        usd_currency = self.env['res.currency'].search([('name', '=', 'USD')], limit=1)
        usd_rate_round = round(usd_currency.inverse_rate, 2) if usd_currency and usd_currency.inverse_rate else 6.96
        for rec in self:
            mode = rec.loan_currency_mode or rec.loan_application_ids.loan_currency_mode
            rate_round = 1.0 if mode == 'bob' else usd_rate_round
            rec.capital_index_initial_bolivianos = round(rec.capital_index_initial * rate_round, 2)
            rec.capital_initial_bs = round(rec.capital_initial * rate_round, 2)
            rec.mount_bs = round(rec.mount * rate_round, 2)
            rec.balance_capital_bs = round(rec.balance_capital * rate_round, 2)
            rec.interest_base_mortgage_bs = round(rec.interest_base_mortgage * rate_round, 2)
            rec.interest_mortgage_bs = round(rec.interest_mortgage * rate_round, 2)
            rec.coa_commission_bs = round(rec.coa_commission * rate_round, 2)
            rec.res_mortgage_bolivianos = round(rec.res_mortgage * rate_round, 2)
            rec.interest_bolivianos = round(rec.interest * rate_round, 2)