import calendar
from odoo import api, fields, models, tools, _
from odoo.tools import sql

from datetime import datetime, timedelta, date
from odoo.exceptions import AccessError, UserError, ValidationError
from dateutil.relativedelta import relativedelta
from collections import OrderedDict
from docutils.parsers.rst.directives import percentage
from encodings.punycode import digits
import logging

_logger = logging.getLogger(__name__)


class LoanApplication(models.Model):
    _name = 'loan.application'
    _description = 'Solicitud de prestamo'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _columns = {
        'partner_id': fields.Many2one('res.partner', string='Socio solicitante', required=True)
    },


    name = fields.Char(string='Código de solicitud', tracking=True)
    state = fields.Selection([
        ('init', 'Inicio'),
        ('verificate', 'Verificación'),
        ('approval', 'Aprobar'),
        ('progress', 'En Proceso'),
        ('liquidation_process', 'Proceso de liquidación'),
        ('done', 'Concluido'),
        ('refinanced', 'Refinanciado'),
        ('expansion', 'Ampliación'),
        ('cancel', 'Cancelado'),
        ('observed', 'Observado')
    ], string='Estado', default='init', tracking=True)
    type_loan = fields.Selection([('regular', 'Regular'), ('emergency', 'Emergencia')], string='Tipo de prestamo')
    partner_id = fields.Many2one('res.partner', string='Socio solicitante', tracking=True)
    code_contact = fields.Char(string='Codigo de socio', related='partner_id.code_contact', store=True)
    category_partner = fields.Char(string='Grado', related='partner_id.category_partner_id.name', store=True)
    ci_partner = fields.Char(string='Carnet de identidad', related='partner_id.vat', store=True)
    partner_status_especific = fields.Selection([('active_service', 'Servicio activo'),
                                                 ('letter_a', 'Letra "A" de disponibilidad'),
                                                 ('passive_reserve_a', 'Reserva pasivo "A"'),
                                                 ('passive_reserve_b', 'Reserva pasivo "B"'),
                                                 ('leave', 'Baja')], string='Tipo de asociado',
                                                related='partner_id.partner_status_especific', store=True, track_visibility='always')
    letter_of_request = fields.Boolean(string='Carta de solicitud', tracking=True)
    contact_request = fields.Boolean(string='Solicitud de prestamo', tracking=True)
    last_copy_paid_slip = fields.Boolean(string='Ultima copia de boleta de pago', tracking=True, track_visibility='always')
    ci_photocopy = fields.Boolean(string='Fotocopia de CI', tracking=True)
    photocopy_military_ci = fields.Boolean(string='Fotocopia de Carnet militar', tracking=True)
    # photocopy_payment_slip = fields.Boolean(string='Fotocopia de boleta de pago', tracking=True)
    # category_loan = fields.Many2one('type.loan', string='Categoria', tracking=True)
    guarantor_one = fields.Many2one('res.partner', string='Garante 1', tracking=True)
    guarantor_two = fields.Many2one('res.partner', string='Garante 2', tracking=True)
    code_garantor_one = fields.Char(string='Codigo de garante 1', related='guarantor_one.code_contact', store=True)
    code_garantor_two = fields.Char(string='Codigo de garante 2', related='guarantor_two.code_contact', store=True)
    code_loan = fields.Char(string='Codigo de prestamo')

    # Moneda base (Bs) = la de la compañía
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one('res.currency', string='Moneda (Bs)', related='company_id.currency_id', store=True,
                                  readonly=True)
    # Moneda USD fija
    currency_id_dollar = fields.Many2one('res.currency', string='Moneda (USD)',
                                         default=lambda self: self.env.ref('base.USD'), readonly=True)
    loan_currency_mode = fields.Selection(
        [('usd', 'Dólares (Histórico)'), ('bob', 'Bolivianos')],
        string='Moneda del préstamo',
        default='bob',
        required=True,
        tracking=True,
    )

    amount_loan = fields.Monetary(string='Monto de préstamo (Bolivianos)', currency_field='currency_id')
    amount_loan_dollars = fields.Monetary(string='Monto de préstamo (Dólares)', currency_field='currency_id_dollar')
    months_quantity = fields.Integer(string='Cantidad de meses', tracking=True)
    # valores calculados para prestamos
    amount_loan_max = fields.Float(string='Monto maximo de prestamo (Bolivianos)', compute='_compute_set_amount')
    amount_loan_max_dollars = fields.Float(string='Monto maximo de prestamo (dolares)', )
    # monthly_interest = fields.Float(string='Interes mensual %', compute='_compute_interest_monthly')
    # contingency_fund = fields.Float(string='Fondo de contingencia %', compute='_compute_interest_monthly')
    index_loan = fields.Float(string='Indice de prestamo ($)', compute='_compute_index_loan_fixed_fee', currency_field='currency_id_dollar')
    index_loan_bs = fields.Monetary(string='Indice de prestamo (Bs)', currency_field='currency_id')
    fixed_fee = fields.Float(string='Cuota fija ($)', compute='_compute_index_loan_fixed_fee', currency_field='currency_id_dollar')
    fixed_fee_bs = fields.Float(string='Cuota fija (Bs)', compute='_compute_index_loan_fixed_fee_bs', currency_field='currency_id')
    total_fixed_fee = fields.Monetary(string='Total cuota fija', compute='_compute_total_fixed_fee', store=True, currency_field='currency_id_dollar')
    total_fixed_fee_bs = fields.Monetary(string='Total cuota fija Bs', compute='_compute_index_loan_fixed_fee_bs', currency_field='currency_id')
    date_application = fields.Date(string='Fecha de solicitud', default=fields.Date.context_today)
    date_approval = fields.Date(string='Fecha de aprobacion')
    with_guarantor = fields.Selection(string='Tipo de prestamo regular',
                                      selection=[('loan_guarantor', 'Prestamo regular con garantes'),
                                                 ('no_loan_guarantor', 'Prestamo regular sin garantes'),
                                                 ('mortgage', 'Prestamo hipotecario'),
                                                 ('mortgage_especial','Prestamo especial')])
    signature_recognition = fields.Boolean(string='Reconocimiento de firmas')
    contract = fields.Boolean(string='Contrato')
    surplus_days = fields.Integer(string='Dias excedentes')
    interest_month_surpluy = fields.Float(string='Interes dias excedente')
    total_interest_month_surpluy = fields.Float(string='Total interes mensual excedente',
                                                compute='_compute_total_interest_month_surpluy', store=True)
    reason_loan = fields.Text(string='Motivo del prestamo')
    number_account = fields.Char(string='Numero de cuenta')
    # company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    # currency_id = fields.Many2one('res.currency', string='Moneda (Bs)', related='company_id.currency_id')
    # currency_id_dollar = fields.Many2one('res.currency', string='Moneda (USD)',
    #                                      default=lambda self: self.env.ref('base.USD'))
    turn_name = fields.Char(string='Girar a', tracking=True)
    account_deposit = fields.Char(string='Cuenta de deposito', tracking=True)
    special_case = fields.Boolean(string='Caso especial', default=False)
    special_case_glosa = fields.Text(string='Glosa caso especial')
    refinance_loan_id = fields.Many2one('loan.application', string='Prestamo anterior')
    amount_devolution = fields.Float(string='Monto a entregar', digits=(6, 2), store=True)
    amount_devolution_bs = fields.Float(string="Monto a entregar Bs.", digits=(6, 2), store=True)
    balance_capital = fields.Monetary(string='Saldo capital', compute='_compute_balance_capital', store=True, digits=(6, 2), currency_field='currency_id_dollar')
    balance_capital_scheduled = fields.Monetary(string='Saldo capital programado', compute='_compute_balance_capital', store=True, digits=(6, 2), currency_field='currency_id_dollar')
    balance_capital_scheduled_bs = fields.Monetary(string='Saldo capital programado Bs.', compute='_compute_balance_capital_bs', store=True, digits=(6, 2), currency_field='currency_id')
    balance_capital_bs = fields.Monetary(string='Saldo capital Bs.', compute='_compute_balance_capital_bs', store=True, digits=(6, 2), currency_field='currency_id')
    balance_total_interest_month = fields.Monetary(string='Saldo total interes mensual',
                                                compute='_compute_balance_capital', digits=(6, 2), store=True, currency_field='currency_id_dollar')
    balance_total_interest_month_scheduled = fields.Monetary(string='Saldo total interes mensual programado',
                                                            compute='_compute_balance_capital', digits=(6, 2), store=True, currency_field='currency_id_dollar')
    balance_total_interest_month_scheduled_bs = fields.Monetary(string='Saldo total interes mensual programado Bs.',
                                                            compute='_compute_balance_capital_bs', digits=(6, 2), store=True, currency_field='currency_id')
    balance_total_interest_month_bs = fields.Monetary(string='Saldo total interes mensual Bs.',
                                                   compute='_compute_balance_capital_bs', digits=(6, 2), store=True, currency_field='currency_id')

    balance_total_interest_month_auxiliar = fields.Float(string='Saldo total interes mensual auxiliar')
    balance_capital_auxiliar = fields.Float(string='Saldo capital auxiliar')
    # amount_min_def = fields.Float(string='Min. Defensa %', currency_field='company_currency_id',compute='_compute_min_def')
    pending_payment = fields.Integer(string='Pendiente de pago', compute='_compute_pending_payment')
    alert_pending_payment = fields.Boolean(string='Alerta de pago', compute='_compute_pending_payment')
    pay_slip_balance = fields.Monetary(string='Saldo boleta de pago', currency_field='currency_id')
    missing_payments = fields.Integer(string='Pagos pendientes', compute='_compute_missing_payments')
    total_payments_confirm = fields.Integer(string='Total pagos confirmados', compute='_compute_missing_payments')
    report_missing_payments = fields.Integer(string='Pagos pendientes')
    loan_historical_coaa = fields.Float(string='Prestamos historico COAA')

    flag_collect_guarantors = fields.Boolean(string='Cobrar a garantes', default=False)

    journal_id = fields.Many2one('account.journal', string='Diario Egreso')

    account_loan_id = fields.Many2one('account.account', string='Cuenta de prestamo', domain=[('deprecated','=',False)])
    account_egreso_id = fields.Many2one('account.account', string='Cuenta de egreso', domain=[('deprecated','=',False)])
    accounting_entry_id = fields.Many2one('account.move', string='Asiento contable egreso')
    nro_cheque = fields.Char(string='Nro. de cheque', compute='_compute_nro_cheque')

    account_monto_refinanciamiento = fields.Many2one('account.account', string="Cuenta Saldo anterior", domain=[('deprecated','=',False)])
    account_monto_meses_interes = fields.Many2one('account.account', string="Cuenta Saldo dias excedentes", domain=[('deprecated','=',False)])

    journal_income_id = fields.Many2one('account.journal', string='Diario Ingreso')
    account_income = fields.Many2one('account.account', string='Cuenta de ingreso', domain=[('deprecated','=',False)])
    account_capital_index_id = fields.Many2one('account.account', string='Cuenta de capital', domain=[('deprecated','=',False)])
    account_interest_base = fields.Many2one('account.account', string='Interes 0.7%', domain=[('deprecated','=',False)])
    account_interest_surplus = fields.Many2one('account.account', string='Fondo por Contingencia', domain=[('deprecated','=',False)])
    account_percentage_mindef = fields.Many2one('account.account', string='Porcentaje Min. Defensa', domain=[('deprecated','=',False)])
    account_surpluy_days = fields.Many2one('account.account', string='Interes dias excedentes', domain=[('deprecated','=',False)])

    finalized_loan_id = fields.One2many('finalized.loan', 'loan_application_id', string='Prestamos finalizados')

    def _is_only_loan_user(self):
        """Retorna True si el usuario solo tiene rol Usuario (no Operador ni Administrador)."""
        if self.env.su:
            return False
        user = self.env.user
        return (
            user.has_group('rod_cooperativa.group_rod_cooperativa_user')
            and not user.has_group('rod_cooperativa.group_rod_cooperativa_operator')
            and not user.has_group('rod_cooperativa.group_rod_cooperativa_administrator')
        )

    def _check_not_only_loan_user(self, message=None):
        if self._is_only_loan_user():
            raise AccessError(message or _(
                "No tiene permisos para cambiar el estado o generar el plan de pagos de un préstamo."
            ))

    def _check_accounting_role(self):
        if self.env.su:
            return
        user = self.env.user
        if not (
            user.has_group('rod_cooperativa.group_rod_cooperativa_operator')
            or user.has_group('rod_cooperativa.group_rod_cooperativa_administrator')
        ):
            raise AccessError(_(
                "Solo los roles Operador o Administrador pueden generar asientos contables de préstamos."
            ))

    def _check_admin_role(self, action_label=None):
        if self.env.su:
            return
        if not self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_administrator'):
            raise AccessError(_(
                "Solo el rol Administrador puede ejecutar '%s'."
            ) % (action_label or _("esta acción de mantenimiento")))

    def _auto_init(self):
        if sql.table_exists(self.env.cr, self._table) and not sql.column_exists(
            self.env.cr, self._table, 'loan_currency_mode'
        ):
            sql.create_column(self.env.cr, self._table, 'loan_currency_mode', 'varchar')
            self.env.cr.execute(
                "UPDATE %s SET loan_currency_mode = 'usd' WHERE loan_currency_mode IS NULL" % self._table
            )
        return super(LoanApplication, self)._auto_init()

    def _get_usd_rate(self):
        dollar = self.env['res.currency'].search([('name', '=', 'USD')], limit=1)
        return round(dollar.inverse_rate, 2) if dollar and dollar.inverse_rate else 6.96

    def _get_exchange_rate(self):
        self.ensure_one()
        if self.loan_currency_mode == 'bob':
            return 1.0
        if self.value_dolar:
            return self.value_dolar
        return self._get_usd_rate()

    @api.onchange('loan_currency_mode')
    def _onchange_loan_currency_mode(self):
        for rec in self:
            if rec.loan_currency_mode == 'bob':
                rec.value_dolar = 1.0
            else:
                rec.value_dolar = rec._get_usd_rate()
            if rec.amount_loan:
                rec.amount_loan_dollars = rec.amount_loan / rec._get_exchange_rate()
    @api.depends('accounting_entry_id')
    def _compute_nro_cheque(self):
        for rec in self:
            if rec.accounting_entry_id:
                rec.nro_cheque = rec.accounting_entry_id.nro_cheque
            else:
                rec.nro_cheque = False

    @api.depends('loan_payment_ids')
    def _compute_pending_payment(self):
        for rec in self:
            if rec.state == 'progress':
                rec.pending_payment = len(rec.loan_payment_ids.filtered(lambda x: x.state == 'draft'))
                if rec.pending_payment > 0:
                    rec.alert_pending_payment = True
                else:
                    rec.alert_pending_payment = False
            if len(rec.loan_payment_ids) > 0:
                rec.pending_payment = len(rec.loan_payment_ids.filtered(lambda x: x.state == 'draft'))
                if rec.pending_payment > 0:
                    rec.alert_pending_payment = True
                else:
                    rec.alert_pending_payment = False
            else:
                rec.pending_payment = 0
                rec.alert_pending_payment = False

    @api.onchange('date_approval', 'amount_loan', 'amount_loan_dollars', 'months_quantity', 'with_guarantor', 'loan_currency_mode')
    def _compute_surplus_days(self):
        for record in self:
            if record.date_approval and record.months_quantity and record.months_quantity > 0:
                last_day = calendar.monthrange(record.date_approval.year, record.date_approval.month)[1]
                point_day = last_day - record.date_approval.day
                record.surplus_days = point_day
                if record.with_guarantor in ('loan_guarantor', 'no_loan_guarantor'):
                    rate = (record.monthly_interest + record.contingency_fund) / 100.0
                elif record.with_guarantor == 'mortgage_especial':
                    rate = (record.monthly_interest_mortgage_especial + record.mortgage_especial_loan) / 100.0
                else:
                    rate = (record.monthly_interest_mortgage + record.mortgage_loan) / 100.0
                amount_base = record.amount_loan if record.loan_currency_mode == 'bob' else record.amount_loan_dollars
                calculte_interest = amount_base * rate
                record.interest_month_surpluy = (calculte_interest / last_day) * (
                        point_day / record.months_quantity)
            else:
                record.surplus_days = 0
                record.interest_month_surpluy = 0.0

    def _compute_min_def(self):
        self.amount_min_def = self.fixed_fee * round(
            float(self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.percentage_min_def')), 4)

    @api.onchange('amount_loan_dollars')
    def _onchange_amount_loan_dollars(self):
        self.fixed_fee = self.amount_loan_dollars * self.index_loan
        self.pay_slip_balance = self.fixed_fee_bs * (100 / 40)

    @api.onchange('amount_loan')
    def _onchange_amount_dollars(self):
        for record in self:
            rate = record._get_exchange_rate()
            record.amount_loan_dollars = record.amount_loan / rate
            if record.loan_currency_mode == 'bob':
                record.fixed_fee = record.amount_loan_dollars * record.index_loan
                record.fixed_fee_bs = record.fixed_fee
                record.pay_slip_balance = record.fixed_fee_bs * (100 / 40)

    def _compute_set_dollar(self):
        return 1.0

    def _default_interest_monthly(self):
        return float(self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.monthly_interest'))

    def _default_contingency_fund(self):
        return float(self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.contingency_fund'))

    @api.depends(
        'months_quantity', 'with_guarantor', 'amount_loan', 'amount_loan_dollars',
        'loan_currency_mode', 'monthly_interest', 'contingency_fund',
        'monthly_interest_mortgage', 'mortgage_loan',
        'monthly_interest_mortgage_especial', 'mortgage_especial_loan',
    )
    def _compute_index_loan_fixed_fee(self):
        for rec in self:
            try:
                if not rec.months_quantity or rec.months_quantity <= 0:
                    rec.index_loan = 0.0
                    rec.fixed_fee = 0.0
                    continue

                # CASO 1: Préstamos Regulares (Con o sin garantes)
                if rec.with_guarantor in ('loan_guarantor', 'no_loan_guarantor'):
                    interest = (rec.monthly_interest + rec.contingency_fund) / 100.0
                # CASO 2: Préstamo Hipotecario Especial (Nueva Opción)
                elif rec.with_guarantor == 'mortgage_especial':
                    interest = (rec.monthly_interest_mortgage_especial + rec.mortgage_especial_loan) / 100.0
                # CASO 3: Préstamo Hipotecario Regular ('mortgage')
                else:
                    interest = (rec.monthly_interest_mortgage + rec.mortgage_loan) / 100.0

                index_quantity = (1 - (1 + interest) ** (-rec.months_quantity))
                rec.index_loan = interest / index_quantity if index_quantity != 0 else 0.0

                # Cálculos globales comunes para todas las opciones
                amount_base = rec.amount_loan if rec.loan_currency_mode == 'bob' else rec.amount_loan_dollars
                rec.fixed_fee = amount_base * rec.index_loan
            except Exception:
                rec.index_loan = 0.0
                rec.fixed_fee = 0.0

    @api.depends(
        'months_quantity', 'with_guarantor', 'amount_loan', 'amount_loan_dollars',
        'loan_currency_mode', 'interest_month_surpluy', 'amount_min_def', 'fixed_fee',
    )
    def _compute_total_fixed_fee(self):
        for rec in self:
            try:
                if not rec.months_quantity or rec.months_quantity <= 0:
                    rec.total_fixed_fee = 0.0
                    continue
                rec.total_fixed_fee = (
                    round(rec.fixed_fee, 2)
                    + round(rec.interest_month_surpluy, 2)
                    + round((rec.amount_min_def * rec.fixed_fee), 2)
                )
            except Exception:
                rec.total_fixed_fee = 0.0

    @api.onchange('months_quantity', 'with_guarantor', 'amount_loan', 'amount_loan_dollars', 'loan_currency_mode', 'interest_month_surpluy')
    def _onchange_index_loan_fixed_fee(self):
        for rec in self:
            rec._compute_index_loan_fixed_fee()
            fixed_fee_bs = rec.fixed_fee * rec._get_exchange_rate()
            rec.pay_slip_balance = fixed_fee_bs * (100.0 / 40.0)
            rec._compute_total_fixed_fee()

    def button_value_dolar(self):
        for rec in self:
            if rec.loan_currency_mode == 'bob':
                rec.value_dolar = 1.0
            else:
                rec.value_dolar = rec._get_usd_rate()

    # Valores por default y constantes
    value_dolar = fields.Float(default=_compute_set_dollar)
    contingency_fund = fields.Float(string='Fondo de contingencia %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.contingency_fund')))
    monthly_interest = fields.Float(string='Indice de prestamo por mes %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.monthly_interest')))
    amount_min_def = fields.Float(string='Min. Defensa %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.percentage_min_def')), digits=(6, 3))
    commission_min_def = fields.Float(string='Comision Min. Defensa %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.percentage_commission_min_def')),
                                      digits=(6, 3))
    mortgage_loan = fields.Float(string='Prestamo hipotecario %', default=lambda self: float(
        self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.mortgage_loan')))
    monthly_interest_mortgage = fields.Float(string='Indice de prestamo hipotecario por mes %',
                                             default=lambda self: float(
                                                 self.env['ir.config_parameter'].sudo().get_param(
                                                     'rod_cooperativa.monthly_interest_mortgage')), digits=(6, 3))
    mortgage_especial_loan = fields.Float(
        string='Interés mensual hipotecario especial %',
        digits=(6, 3),
        default=lambda self: float(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.mortgage_especial_loan') or 0.0
        ),
    )

    monthly_interest_mortgage_especial = fields.Float(
        string='Fondo contingencia hipotecario especial %',
        default=lambda self: float(
            self.env['ir.config_parameter'].sudo().get_param('rod_cooperativa.monthly_interest_mortgage_especial',
                                                             default=0.0)),
        digits=(6, 3)
    )

    # Relacion a los pagos
    loan_payment_ids = fields.One2many('loan.payment', 'loan_application_ids', string='Pagos')

    value_partner_total_contribution = fields.Float(string='Total aportes', compute='compute_total_contribution')

    interest_day_rest = fields.Float(string='Interes dias restantes', digits=(6, 2))
    interest_day_rest_bs = fields.Float(string='Interes dias restantes Bs.', digits=(6, 2))

    ending_date_period = fields.Date(string='Fecha de finalizacion', compute='_compute_ending_date_period', store=True)
    last_payment_id = fields.Many2one('loan.payment', string='Ultimo pago', compute='_compute_last_payment_info')
    state_last_payment = fields.Char(string='Estado ultimo pago', compute='_compute_last_payment_info')
    last_capital_index_initial = fields.Monetary(string='Ultimo saldo capital', compute='_compute_last_payment_info')
    last_capital_index_initial_bolivianos = fields.Monetary(string='Ultimo saldo capital Bs.', compute='_compute_last_payment_info')
    last_interest_month_surpluy = fields.Float(string='Ultimo interes mensual', compute='_compute_last_payment_info')
    last_interest_month_surpluy_bolivianos = fields.Float(string='Ultimo interes mensual Bs.', compute='_compute_last_payment_info')
    # @api.onchange('state')
    # def _onchange_state(self):
    #     for rec in self:
    #         if rec.state == 'done':
    #             rec.last_payment = rec.loan_payment_ids.filtered(lambda x: x.state == 'transfer' or x.state == 'ministry_defense')
    #
    
    
    def compute_total_contribution(self):
        for record in self:
            value = record.env['partner.payroll'].search([('partner_id', '=', record.partner_id.id),('state','=','process')])
            record.value_partner_total_contribution = round(value.contribution_total, 2)

    # Conversion dolares a boliviamos
    @api.onchange('amount_loan_dollars')
    def _compute_change_dollars_bolivian(self):
        for rec in self:
            rec.amount_loan = rec.amount_loan_dollars * rec._get_exchange_rate()

    def approve_loan(self):
        self._check_not_only_loan_user(_("No tiene permisos para validar el préstamo ni generar el plan de pagos."))
        commission_obj = self.env['ir.config_parameter'].sudo()
        commission_min_def = float(commission_obj.get_param('rod_cooperativa.commission_min_def', default=0.0))

        for rec in self:
            # =================================================================
            # CRITICAL CANDADO: Control de duplicación del plan de pagos
            # =================================================================
            if rec.loan_payment_ids:
                raise ValidationError(
                    f"¡Acción Cancelada! Ya existe un plan de pagos registrado para la solicitud '{rec.name}'.\n\n"
                    f"Si desea volver a generar las cuotas desde cero, primero debe eliminar manualmente "
                    f"las cuotas actuales que se encuentran en la parte inferior."
                )

            # 1. Validaciones de Documentación Obligatoria
            if not rec.letter_of_request:
                raise ValidationError('Falta la carta de solicitud.')
            if not rec.contact_request:
                raise ValidationError('Falta la solicitud de préstamo.')
            if not rec.last_copy_paid_slip:
                raise ValidationError('Falta la última copia de la boleta de pago.')

            # 2. Gestión de Fechas de Aprobación
            if not rec.date_approval:
                rec.date_approval = fields.Date.today()

            if rec.date_approval < rec.date_application:
                raise ValidationError('La FECHA DE APROBACIÓN no puede ser anterior a la FECHA DE SOLICITUD.')

            # 3. Preparación de variables de cálculo de comisiones
            coa_commission = (1.25 / 100) * rec.fixed_fee
            percentage_amount_min_def = rec.fixed_fee * rec.amount_min_def

            # 4. Inicialización de la Fecha del Primer Pago
            date_payment = rec.date_approval

            if rec.special_case:
                if not (1 <= date_payment.day <= 15):
                    raise ValidationError(
                        'La solicitud de préstamo por caso especial está fuera del rango permitido (Días 1 al 15).')
            else:
                # Comportamiento estándar: El primer pago va al día 1 del mes siguiente de forma segura
                date_payment = (date_payment + relativedelta(months=+1)).replace(day=1)

            capital_init = rec.amount_loan_dollars

            # 5. Generación Lineal de Cuotas Predictivas
            for i in range(1, rec.months_quantity + 1):

                # Para la cuota 2 en adelante, calculamos el capital basado en la cuota generada previa
                if i > 1:
                    cuota_anterior = rec.loan_payment_ids.filtered(lambda p: p.name == f'Cuota {i - 1}')
                    if cuota_anterior:
                        capital_init = cuota_anterior[0].balance_capital

                    # Avanzar un mes exacto al día 1
                    date_payment = (date_payment + relativedelta(months=+1)).replace(day=1)

                # Creación del Registro de Pago en la base de datos
                self.env['loan.payment'].create({
                    'name': f'Cuota {i}',
                    'date': date_payment,
                    'capital_initial': capital_init,
                    'mount': rec.fixed_fee,
                    'loan_application_ids': rec.id,
                    'percentage_amount_min_def': percentage_amount_min_def,
                    'interest_month_surpluy': rec.interest_month_surpluy,
                    'coa_commission': coa_commission,
                    'state': 'draft',
                })

                # Forzar refresco de la relación en el bucle para que Odoo reconozca secuencialmente la cuota nueva
                rec.invalidate_cache(['loan_payment_ids'], [rec.id])

            # 6. Cambiar estado de la solicitud a progreso
            rec.progress()

    def create_activity(self, activity_type, summary, user_id, note, deadline):
        if activity_type:
            self.env['mail.activity'].sudo().create({
                'activity_type_id': activity_type,  # Tipo de actividad (llamada, correo, etc.)
                'res_id': self.id,  # ID del registro al que está asociada la actividad
                'res_model_id': self.env['ir.model']._get(self._name).id,  # Modelo relacionado
                'user_id': user_id,  # ID del usuario asignado a la actividad
                'summary': summary,  # Resumen de la actividad
                'note': note,  # Nota o descripción detallada de la actividad
                'date_deadline': deadline,  # Fecha límite para completar la actividad
            })

    def verification_pass(self):
        self._check_not_only_loan_user(_("No tiene permisos para pasar el préstamo a verificación."))
        for rec in self:
            if rec.with_guarantor == False:
                raise ValidationError('Falta asignar tipo de prestamo regular')
            if not rec.months_quantity > 0:
                raise ValidationError('La cantidad de meses no puede ser menor o igual a 0')
            if not rec.amount_loan_dollars > 0:
                raise ValidationError('El monto del prestamo no puede ser menor o igual a 0')
            base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')
            record_url = f"{base_url}/web#id={self.id}&model={self._name}&view_type=form"

            message = f"Se le asigno el siguiente prestamo para revision: " \
                      f"<a href='{record_url}'>{rec.name}</a>"
            group = self.env.ref('rod_cooperativa.group_rod_cooperativa_administrator').sudo()
            # group = self.env.ref('rod_cooperativa.group_rod_cooperativa_administrator')
            users = group.users
            self.message_subscribe(partner_ids=users.mapped('partner_id').ids)
            # if group:
            #     users = group.users
            #     partner_ids = [user.partner_id.id for user in users]
            #     if partner_ids:
            #         rec.message_post(body=message,
            #                          partner_ids=partner_ids)
            activity_type  = self.env['mail.activity.type'].search([('name', '=', 'Prestamo')], limit=1)
            activity_type_xml = self.env.ref('mail.mail_activity_data_todo')
            for record in users:
                rec.create_activity(
                    activity_type_xml.id,  # Tipo de actividad
                    'Revision de proceso',  # Resumen
                    record.id,  # ID del usuario asignado (puede ser cualquier usuario)
                    'Revisar el siguiente documento para continuar con el proceso.',  # Nota
                    fields.Date.today()  # Fecha límite en 3 días
                )
            rec.state = 'verificate'

    def progress(self):
        self._check_not_only_loan_user()
        self.state = 'progress'
        # self.date_approval = fields.Date.today()

    def return_application(self):
        self._check_not_only_loan_user()
        self.state = 'init'

    def _apply_accounting_config(self, overwrite=False):
        """Prellena diarios y cuentas contables desde loan.accounting.config sin afectar históricos."""
        Config = self.env['loan.accounting.config']
        for rec in self:
            if not rec.with_guarantor:
                continue
            config = Config.get_config_for_type(rec.with_guarantor, company_id=rec.company_id.id)
            if not config:
                continue
            for field_name, val in config.get_loan_accounting_vals().items():
                if val and (overwrite or not rec[field_name]):
                    rec[field_name] = val

    @api.model
    def create(self, vals):
        if self._is_only_loan_user():
            if vals.get('state') and vals.get('state') != 'init':
                raise AccessError(_("No tiene permisos para crear un préstamo en un estado distinto de Inicio."))
            if vals.get('loan_payment_ids'):
                raise AccessError(_("No tiene permisos para crear el plan de pagos."))
        name = self.env['ir.sequence'].next_by_code('loan.application')
        vals['name'] = name
        if vals.get('with_guarantor'):
            config = self.env['loan.accounting.config'].get_config_for_type(
                vals['with_guarantor'],
                company_id=vals.get('company_id'),
            )
            if config:
                for field_name, default_val in config.get_loan_accounting_vals().items():
                    if default_val and not vals.get(field_name):
                        vals[field_name] = default_val
        if vals.get('loan_currency_mode', 'bob') == 'bob':
            vals.setdefault('value_dolar', 1.0)
            if vals.get('amount_loan') and not vals.get('amount_loan_dollars'):
                vals['amount_loan_dollars'] = vals['amount_loan']
            elif vals.get('amount_loan_dollars') and not vals.get('amount_loan'):
                vals['amount_loan'] = vals['amount_loan_dollars']
        if vals.get('guarantor', False):
            for rec in vals.get('guarantor')[0][0]:
                name_guarantor = self.env['res.partner'].browse(rec).name
                self.message_post(body="Se agrego al garante " + name_guarantor)
        res = super(LoanApplication, self).create(vals)
        return res

    def write(self, vals):
        if self._is_only_loan_user():
            if 'state' in vals:
                raise AccessError(_("No tiene permisos para cambiar el estado de una solicitud de préstamo."))
            if 'loan_payment_ids' in vals:
                raise AccessError(_("No tiene permisos para crear o modificar el plan de pagos."))
        if vals.get('guarantor', False):
            message = '<ul>'
            for rec in vals.get('guarantor')[0][2]:
                name_guarantor = self.env['res.partner'].browse(rec).name
                message += f"<li>{name_guarantor}</li>"
            message += '</ul>'
            self.message_post(body="Garantes asignados: " + message)
        res = super(LoanApplication, self).write(vals)
        return res

    @api.onchange('type_loan')
    def _onchage_type_loan(self):
        if self.type_loan == 'emergency':
            # self.guarantor = False
            self.months_quantity = 0
            self.with_guarantor = ''
            self.guarantor_one = False
            self.guarantor_two = False

    # Asignar datos del socio, cantidad de meses
    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        for rec in self:
            cat = rec.partner_id.category_partner_id
            rec.months_quantity = cat.months if cat else 0
            if rec.loan_currency_mode == 'bob':
                amount_bs = cat.max_limit_amount if cat else 0
                rec.amount_loan = amount_bs
                rec.amount_loan_dollars = amount_bs
            else:
                rec.amount_loan_dollars = getattr(
                    cat, 'limit_amount_dollars', getattr(cat, 'max_limit_amount_dollars', 0)
                ) if cat else 0

    @api.depends('fixed_fee', 'total_fixed_fee', 'interest_month_surpluy', 'amount_min_def', 'loan_currency_mode', 'value_dolar')
    def _compute_index_loan_fixed_fee_bs(self):
        for rec in self:
            rate = rec._get_exchange_rate()
            rec.fixed_fee_bs = rec.fixed_fee * rate
            total_fee = rec.total_fixed_fee
            if not total_fee and rec.fixed_fee:
                total_fee = (
                    round(rec.fixed_fee, 2)
                    + round(rec.interest_month_surpluy, 2)
                    + round((rec.amount_min_def * rec.fixed_fee), 2)
                )
            rec.total_fixed_fee_bs = total_fee * rate

    def return_draft(self):
        self._check_not_only_loan_user()
        self.state = 'init'

    @api.onchange('with_guarantor')
    def _onchange_with_guarantor(self):
        for rec in self:
            if rec.with_guarantor == 'no_loan_guarantor':
                rec.signature_recognition = False
                rec.guarantor_one = False
                rec.guarantor_two = False
            has_active_move = rec.accounting_entry_id and rec.accounting_entry_id.state != 'cancel'
            if rec.with_guarantor and not has_active_move:
                rec._apply_accounting_config(overwrite=(rec.state == 'init'))

    def refinance(self):
        self._check_not_only_loan_user()
        self.ensure_one()
        self._compute_balance_capital()
        self._compute_balance_capital_bs()
        rate = self._get_exchange_rate()
        has_scheduled = bool(self.loan_payment_ids.filtered(lambda p: p.state == 'scheduled'))

        # Saldo real (sin considerar cuotas programadas)
        capital_rest_bs = round(self.balance_capital_bs or 0.0, 2)
        interest_rest_bs = round(self.balance_total_interest_month_bs or 0.0, 2)

        # Saldo considerando cuotas programadas (solo si existen cuotas en estado 'scheduled')
        if has_scheduled:
            capital_rest_scheduled_bs = round(self.balance_capital_scheduled_bs or 0.0, 2)
            interest_rest_scheduled_bs = round(self.balance_total_interest_month_scheduled_bs or 0.0, 2)
        else:
            capital_rest_scheduled_bs = 0.0
            interest_rest_scheduled_bs = 0.0

        # Si hay ajuste manual auxiliar, prevalece sobre el saldo calculado y evita que lo pise el programado
        if self.balance_capital_auxiliar > 0:
            capital_rest_bs = round(self.balance_capital_auxiliar * rate, 2)
            capital_rest_scheduled_bs = 0.0
        if self.balance_total_interest_month_auxiliar > 0:
            interest_rest_bs = round(self.balance_total_interest_month_auxiliar * rate, 2)
            interest_rest_scheduled_bs = 0.0

        return {
            'name': 'Formulario de refinanciamiento',
            'type': 'ir.actions.act_window',
            'res_model': 'form.refinance',
            'view_mode': 'form',
            'view_type': 'form',
            'target': 'new',
            'context': {
                'default_capital_initial': round(self.amount_loan or 0.0, 2),
                'default_data_loan_id': self.id,
                'default_capital_rest': capital_rest_bs,
                'default_capital_rest_scheduled': capital_rest_scheduled_bs,
                'default_interest_days_rest': interest_rest_bs,
                'default_interest_days_rest_scheduled': interest_rest_scheduled_bs,
                'default_quantity_month_initial': self.months_quantity,
            },
        }

    @api.depends('loan_payment_ids.state')
    def _compute_balance_capital(self):
        paid_states = (
            'transfer',
            'ministry_defense',
            'debt_settlement_deposit',
            'debt_settlement_mindef',
            'debt_settlement_contributions',
            'amortization',
            'payment_mora',
        )
        paid_and_scheduled_states = paid_states + ('scheduled', 'scheduled_mora')

        for rec in self:
            if rec.loan_payment_ids:
                payment_states = {p.state for p in rec.loan_payment_ids}
                # Solo hay borradores (o sea, no hay líneas confirmadas / programadas)
                if payment_states <= {'draft'}:
                    rec.balance_capital = rec.loan_payment_ids[0].capital_initial
                    rec.balance_capital_scheduled = 0.0
                    rec.balance_total_interest_month = rec.total_interest_month_surpluy
                    rec.balance_total_interest_month_scheduled = 0.0
                    continue
            payments = rec.loan_payment_ids.filtered(
                lambda x: x.state in paid_states
            )
            payments_with_scheduled = rec.loan_payment_ids.filtered(
                lambda x: x.state in paid_and_scheduled_states
            )
            scheduled_payments = rec.loan_payment_ids.filtered(
                lambda x: x.state == 'scheduled'
            )

            if payments:
                # Capital real (según últimos pagos efectivos)
                rec.balance_capital = payments[-1].balance_capital

                # Capital considerando programaciones (solo si existen cuotas en estado 'scheduled')
                if scheduled_payments:
                    rec.balance_capital_scheduled = payments_with_scheduled[-1].balance_capital
                else:
                    rec.balance_capital_scheduled = 0.0

                # Interés pendiente real
                rec.balance_total_interest_month = max(
                    0.0,
                    rec.total_interest_month_surpluy - sum(payments.mapped('interest_month_surpluy')),
                )

                # Interés pendiente considerando programaciones (solo si existen cuotas en estado 'scheduled')
                if scheduled_payments:
                    rec.balance_total_interest_month_scheduled = max(
                        0.0,
                        rec.total_interest_month_surpluy - sum(payments_with_scheduled.mapped('interest_month_surpluy')),
                    )
                else:
                    rec.balance_total_interest_month_scheduled = 0.0
            else:
                # Sin pagos efectivos todavía
                base_capital = (
                    rec.loan_payment_ids[0].capital_initial
                    if rec.loan_payment_ids
                    else rec.amount_loan_dollars
                )
                rec.balance_capital = base_capital
                rec.balance_total_interest_month = rec.total_interest_month_surpluy
                if scheduled_payments:
                    rec.balance_capital_scheduled = scheduled_payments[-1].balance_capital
                    rec.balance_total_interest_month_scheduled = max(
                        0.0,
                        rec.total_interest_month_surpluy - sum(scheduled_payments.mapped('interest_month_surpluy')),
                    )
                else:
                    rec.balance_capital_scheduled = 0.0
                    rec.balance_total_interest_month_scheduled = 0.0

    @api.depends('interest_month_surpluy', 'months_quantity')
    def _compute_total_interest_month_surpluy(self):
        for rec in self:
            rec.total_interest_month_surpluy = round(rec.interest_month_surpluy,2) * rec.months_quantity

    @api.onchange('guarantor_one', 'guarantor_two')
    def _onchange_guarantors(self):
        # 1. Validar que los garantes no sean iguales entre sí
        if self.guarantor_one and self.guarantor_two:
            if self.guarantor_one == self.guarantor_two:
                raise ValidationError('No puede seleccionar al mismo garante en ambos campos.')

        # 2. Validar cada garante individualmente usando un bucle
        # Esto evita repetir la lógica para el garante 1 y el 2
        for guarantor in [self.guarantor_one, self.guarantor_two]:
            if not guarantor:
                continue

            # El garante no puede ser el mismo socio solicitante
            if guarantor == self.partner_id:
                raise ValidationError(
                    f'El socio {guarantor.name} no puede ser su propio garante.'
                )

            # Validar el límite de préstamos como garante
            if guarantor.guarantor_count >= 4:
                raise ValidationError(
                    f'El garante {guarantor.name} ya alcanzó el límite máximo de 3 préstamos como garante.'
                )

    def reset_payroll(self):
        self._check_not_only_loan_user()
        for rec in self:
            non_draft_payments = rec.loan_payment_ids.filtered(lambda p: p.state != 'draft')
            if non_draft_payments:
                raise ValidationError(_(
                    "No se puede restablecer el préstamo '%s' porque tiene %s cuota(s) que no están en estado Borrador."
                ) % (rec.name or rec.id, len(non_draft_payments)))
            draft_payments = rec.loan_payment_ids.filtered(lambda p: p.state == 'draft')
            if draft_payments:
                draft_payments.unlink()
            rec.state = 'init'

    def return_approval(self):
        self._check_not_only_loan_user()
        for rec in self:
            rec.state = 'approval'

    def return_progress(self):
        self._check_not_only_loan_user()
        for rec in self:
            rec.state = 'progress'

    def import_loan(self):
        return {
            'name': 'Conciliar pagos de prestamos',
            'type': 'ir.actions.act_window',
            'res_model': 'reconcile.loan',
            'view_mode': 'form',
            'view_type': 'form',
            'target': 'new',
        }

    def massive_approve_loan(self):
        self._check_admin_role(_("Aprobación masiva"))
        for r in self:
            r._compute_index_loan_fixed_fee()
            r.approve_loan()

    def massive_verification_pass(self):
        self._check_admin_role(_("Verificación masiva"))
        init_loans = self.filtered(lambda r: r.state == 'init')
        if init_loans:
            init_loans.write({'state': 'verificate'})

    @api.depends('loan_payment_ids.state', 'loan_payment_ids.date')
    def _compute_missing_payments(self):
        confirmed_states = ('transfer', 'ministry_defense')
        today = fields.Date.context_today(self)

        for rec in self:
            payments = rec.loan_payment_ids

            due_payments = []
            confirmed_due = []

            for p in payments:
                if not p.date:
                    continue

                # vencimiento real: primer día del mes siguiente
                expiration_date = p.date + relativedelta(months=1, day=1)

                if expiration_date <= today:
                    due_payments.append(p)
                    if p.state in confirmed_states:
                        confirmed_due.append(p)

            rec.missing_payments = max(0, len(due_payments) - len(confirmed_due))
            rec.total_payments_confirm = len(confirmed_due)
            if (
                rec.report_missing_payments != rec.missing_payments
                and not rec._is_only_loan_user()
                and rec.check_access_rights('write', raise_exception=False)
            ):
                rec.report_missing_payments = rec.missing_payments

    @api.onchange('interest_day_rest')
    def _onchange_interest_day_rest(self):
        self.interest_day_rest_bs = self.interest_day_rest * self._get_exchange_rate()

    @api.onchange('amount_devolution')
    def _onchange_amount_devolution(self):
        self.amount_devolution_bs = self.amount_devolution * self._get_exchange_rate()
    def action_wizard_report_xlsx(self):
        return {
            'name': 'Generar reportes Excel',
            'type': 'ir.actions.act_window',
            'res_model': 'report.form.xlsx',
            'view_mode': 'form',
            'view_type': 'form',
            'target': 'new',
        }

    def approval_state(self):
        self._check_not_only_loan_user()
        for rec in self:
            group = rec.env.ref('rod_cooperativa.group_rod_cooperativa_operator').sudo()
            # group = self.env.ref('rod_cooperativa.group_rod_cooperativa_administrator')
            users = group.users
            activity_type_xml = rec.env.ref('mail.mail_activity_data_todo')
            for record in users:
                rec.create_activity(
                    activity_type_xml.id,  # Tipo de actividad
                    'Revision de proceso para aprobacion',  # Resumen
                    record.id,  # ID del usuario asignado (puede ser cualquier usuario)
                    'Revisar el siguiente documento para continuar con el proceso.',  # Nota
                    fields.Date.today()  # Fecha límite en 3 días
                )
            rec.state = 'approval'

    def approve_egreso(self):
        self._check_accounting_role()
        account_move_id = False

        for record in self:
            val = []
            # =================================================================
            # ALERTA DE ESTADO: Validar que la solicitud esté "En Proceso"
            # =================================================================
            if record.state != 'progress':
                raise ValidationError(_(
                    "No se puede generar el asiento de egreso. El préstamo "
                    "debe encontrarse estrictamente en estado 'En Proceso' "
                    "(actualmente está en '%s')."
                ) % dict(self._fields['state'].selection).get(record.state, record.state))

            # =================================================================
            # CANDADO DE DUPLICADOS: Si existe un asiento no cancelado, evita recrearlo
            # =================================================================
            if record.accounting_entry_id and record.accounting_entry_id.state != 'cancel':
                account_move_id = record.accounting_entry_id
                continue  # Salta la creación para este registro y evita duplicados

            if not record.date_approval:
                raise ValidationError(_("Debe registrar la Fecha de Aprobación antes de generar el asiento de egreso."))
            if not record.journal_id:
                raise ValidationError(_("Debe seleccionar un Diario de Egreso antes de generar el asiento."))
            if not record.account_loan_id:
                raise ValidationError(_("Debe seleccionar una Cuenta de Préstamo antes de generar el asiento."))

            amount_loan_bs = round(record.amount_loan or 0.0, 2)
            amount_devolution_bs = round(record.amount_devolution_bs or 0.0, 2)
            interest_day_rest_bs = round(record.interest_day_rest_bs or 0.0, 2)
            if amount_loan_bs <= 0:
                raise ValidationError(_(
                    "El monto del préstamo en Bolivianos debe ser mayor a 0 para generar el asiento de egreso."
                ))

            data = (0, 0, {'account_id': record.account_loan_id.id,
                           'debit': amount_loan_bs, 'credit': 0,
                           'partner_id': record.partner_id.id,
                           'amount_currency': 0
                           })
            val.append(data)

            if record.loan_historical_coaa > 0:
                loan_hist_coaa_bs = round(record.loan_historical_coaa, 2)
                if loan_hist_coaa_bs > amount_loan_bs:
                    raise ValidationError(_(
                        "El monto de préstamo histórico COAA (%.2f Bs.) no puede superar el monto del préstamo (%.2f Bs.)."
                    ) % (loan_hist_coaa_bs, amount_loan_bs))
                amount = round(amount_loan_bs - loan_hist_coaa_bs, 2)
                data = (0, 0, {'account_id': record.account_loan_id.id,
                               'debit': 0, 'credit': loan_hist_coaa_bs, 'partner_id': record.partner_id.id,
                               'name': 'COAA',
                               'amount_currency': 0
                               })
                val.append(data)
                if amount > 0:
                    data = (0, 0, {'account_id': record.account_loan_id.id,
                                   'debit': 0, 'credit': amount, 'partner_id': record.partner_id.id,
                                   'name': 'BENEFICIARIO',
                                   'amount_currency': 0
                                   })
                    val.append(data)
            else:
                if record.refinance_loan_id:
                    amount_amortizacion = round(amount_loan_bs - amount_devolution_bs - interest_day_rest_bs, 2)
                    amount_loan = round(amount_loan_bs - (amount_amortizacion + interest_day_rest_bs), 2)

                    if amount_amortizacion < 0 or amount_loan < 0:
                        raise ValidationError(_(
                            "Los montos de refinanciamiento (monto a entregar + días excedentes) superan el monto del préstamo."
                        ))

                    if amount_loan > 0:
                        if not record.account_egreso_id:
                            raise ValidationError(_("Debe seleccionar una Cuenta de Egreso antes de generar el asiento."))
                        data = (0, 0, {'account_id': record.account_egreso_id.id,
                                       'debit': 0, 'credit': amount_loan,
                                       'amount_currency': 0
                                       })
                        val.append(data)
                    if amount_amortizacion > 0:
                        if not record.account_monto_refinanciamiento:
                            raise ValidationError(_("Debe seleccionar la Cuenta de Saldo Anterior (refinanciamiento)."))
                        data = (0, 0, {'account_id': record.account_monto_refinanciamiento.id,
                                       'debit': 0, 'credit': amount_amortizacion,
                                       'amount_currency': 0
                                       })
                        val.append(data)
                    if interest_day_rest_bs > 0:
                        if not record.account_monto_meses_interes:
                            raise ValidationError(_("Debe seleccionar la Cuenta de Saldo Días Excedentes."))
                        data = (0, 0, {'account_id': record.account_monto_meses_interes.id,
                                       'debit': 0, 'credit': interest_day_rest_bs,
                                       'amount_currency': 0
                                       })
                        val.append(data)
                else:
                    if not record.account_egreso_id:
                        raise ValidationError(_("Debe seleccionar una Cuenta de Egreso antes de generar el asiento."))
                    data = (0, 0, {'account_id': record.account_egreso_id.id,
                                   'debit': 0, 'credit': amount_loan_bs,
                                   'amount_currency': 0
                                   })
                    val.append(data)

            total_debit = round(sum(line[2]['debit'] for line in val), 2)
            total_credit = round(sum(line[2]['credit'] for line in val), 2)
            if total_debit <= 0 or total_debit != total_credit:
                raise ValidationError(_(
                    "El asiento de egreso no cuadra (Debe: %.2f Bs. / Haber: %.2f Bs.). "
                    "Verifique los montos del préstamo antes de generar el asiento."
                ) % (total_debit, total_credit))

            # Glosa siempre con valores en Bolivianos (BS.)
            glosa_amount = amount_loan_bs
            glosa_fee = (
                round(record.loan_payment_ids[0].amount_total_bs, 2)
                if record.loan_payment_ids
                else round(record.fixed_fee_bs, 2)
            )
            partner_code_loan = record.partner_id.category_partner_id.code_loan or ''
            partner_name = record.partner_id.name or ''
            partner_code = record.partner_id.code_contact or ''
            glosa = ""

            if record.with_guarantor == 'loan_guarantor':
                g1_code = record.guarantor_one.category_partner_id.code_loan or ''
                g1_name = record.guarantor_one.name or ''
                g2_code = record.guarantor_two.category_partner_id.code_loan or ''
                g2_name = record.guarantor_two.name or ''
                glosa = (
                    "P/CONTAB. PREST. AMORT. " + partner_code_loan + " " + partner_name
                    + " COD: " + partner_code + " PREST BS. " + str(glosa_amount)
                    + " INT " + str(round(record.monthly_interest, 2)) + "% "
                    + "F.CONTIGENCIA: " + str(round(record.contingency_fund, 2)) + "% PLAZO: "
                    + str(record.months_quantity) + " MESES EXCED " + str(record.surplus_days)
                    + " DIAS CUOTA FIJA BS.: " + str(glosa_fee)
                    + " GARANTES " + g1_code + " " + g1_name + " " + g2_code + " " + g2_name
                )
            elif record.with_guarantor == 'no_loan_guarantor':
                glosa = (
                    "P/CONTAB. PREST. AMORT. " + partner_code_loan + " " + partner_name
                    + " COD: " + partner_code + " PREST BS. " + str(glosa_amount)
                    + " INT " + str(round(record.monthly_interest, 2)) + "% "
                    + "F.CONTIGENCIA: " + str(round(record.contingency_fund, 2)) + "% PLAZO: "
                    + str(record.months_quantity) + " MESES EXCED " + str(record.surplus_days)
                    + " DIAS CUOTA FIJA BS.: " + str(glosa_fee)
                )
            elif record.with_guarantor == 'mortgage_especial':
                glosa = (
                    "P/CONTAB. PREST. AMORT. " + partner_code_loan + " " + partner_name
                    + " COD: " + partner_code + " PREST BS. " + str(glosa_amount)
                    + " INT " + str(round(record.mortgage_especial_loan, 3)) + "% "
                    + "F.CONTIGENCIA: " + str(round(record.monthly_interest_mortgage_especial, 2)) + "% PLAZO: "
                    + str(record.months_quantity) + " MESES EXCED " + str(record.surplus_days)
                    + " DIAS CUOTA FIJA BS.: " + str(glosa_fee)
                )
            elif record.with_guarantor == 'mortgage':
                glosa = (
                    "P/CONTAB. PREST. AMORT. " + partner_code_loan + " " + partner_name
                    + " COD: " + partner_code + " PREST BS. " + str(glosa_amount)
                    + " INT " + str(round(record.monthly_interest_mortgage, 3)) + "% "
                    + "F.CONTIGENCIA: " + str(round(record.mortgage_loan, 2)) + "% PLAZO: "
                    + str(record.months_quantity) + " MESES EXCED " + str(record.surplus_days)
                    + " DIAS CUOTA FIJA BS.: " + str(glosa_fee)
                )

            move_vals = {
                "date": record.date_approval,
                "journal_id": record.journal_id.id,
                "ref": "PRESTAMOS ASIGNADO AL ASOCIADO " + partner_name + " EN LA FECHA " + str(
                    record.date_approval),
                "glosa": glosa,
                "state": "draft",
                "line_ids": val,
            }

            account_move_id = record.env['account.move'].create(move_vals)
            record.accounting_entry_id = account_move_id.id
            account_move_id.loan_application_id = record.id

        if account_move_id:
            return {
                'name': 'Asiento de Egreso de Préstamo',
                'type': 'ir.actions.act_window',
                'res_model': 'account.move',
                'view_mode': 'form',
                'res_id': account_move_id.id,
                'views': [(False, 'form')],
                'target': 'current',
            }
        else:
            raise UserError("No se pudo procesar el asiento debido a que no hay datos válidos de préstamo.")

    def update_loan(self):
        """Actualiza saldos, conversiones en Bs y fecha de finalización en lote (solo Administrador)."""
        self._check_admin_role(_("Actualizar préstamo"))
        ctx = dict(self.env.context, mail_notrack=True, tracking_disable=True)
        records = self.with_context(ctx)

        records._compute_balance_capital()
        for record in records:
            rate = record._get_exchange_rate()
            if record.loan_currency_mode == 'usd' and record.amount_loan_dollars:
                record.amount_loan = record.amount_loan_dollars * rate
            if record.interest_day_rest:
                record.interest_day_rest_bs = record.interest_day_rest * rate
            if record.amount_devolution:
                record.amount_devolution_bs = record.amount_devolution * rate
        records._compute_balance_capital_bs()
        records._compute_ending_date_period()

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Actualización completada"),
                'message': _("Se actualizaron saldos y fechas en %s préstamo(s).") % len(records),
                'sticky': False,
                'type': 'success',
            }
        }


    def finalized_loan(self):
        self._check_not_only_loan_user()
        self.ensure_one()
        if self.state != 'progress':
            raise ValidationError(_('No se puede liquidar este préstamo.'))
        self._compute_balance_capital()
        self._compute_balance_capital_bs()
        has_scheduled = bool(self.loan_payment_ids.filtered(lambda p: p.state == 'scheduled'))
        if has_scheduled and self.balance_capital_scheduled > 0:
            balance = self.balance_capital_scheduled
        else:
            balance = self.balance_capital
        if has_scheduled and self.balance_total_interest_month_scheduled > 0:
            balance_interest = self.balance_total_interest_month_scheduled
        else:
            balance_interest = self.balance_total_interest_month

        context = {
            'default_loan_application_id': self.id,
            'default_amount_loan_dollars_initial': self.amount_loan_dollars,
            'default_amount_loan_initial': self.amount_loan,
            'default_month_quantity_initial': self.months_quantity,
            'default_payment_count': self.total_payments_confirm,
            'default_date_application': self.date_application,
            'default_date_approval': self.date_approval,
            'default_balance_capital': balance if balance != 0 else self.balance_capital_auxiliar,
            'default_balance_total_interest_month': balance_interest if balance_interest != 0 else self.balance_total_interest_month_auxiliar,
        }
        return {
            'name': _('Liquidación de préstamo'),
            'type': 'ir.actions.act_window',
            'res_model': 'form.finalized.loan',
            'view_mode': 'form',
            'view_type': 'form',
            'context': context,
            'target': 'new',
        }

    @api.depends(
        'balance_capital', 'balance_total_interest_month',
        'balance_capital_scheduled', 'balance_total_interest_month_scheduled',
    )
    def _compute_balance_capital_bs(self):
        for rec in self:
            rate = rec._get_exchange_rate()
            rec.balance_capital_bs = rec.balance_capital * rate
            rec.balance_total_interest_month_bs = rec.balance_total_interest_month * rate
            rec.balance_capital_scheduled_bs = rec.balance_capital_scheduled * rate
            rec.balance_total_interest_month_scheduled_bs = rec.balance_total_interest_month_scheduled * rate

    def amortization(self):
        self._check_not_only_loan_user()
        self.ensure_one()
        if self.state != 'progress':
            raise ValidationError(_("Solo se puede amortizar un préstamo que esté en estado 'En Proceso'."))

        self._compute_balance_capital()
        self._compute_balance_capital_bs()
        has_scheduled = bool(self.loan_payment_ids.filtered(lambda p: p.state == 'scheduled'))

        # Inicializamos las variables con 0 por seguridad
        capital_rest = 0.0
        capital_rest_bs = 0.0
        interest_rest = 0.0
        interest_rest_bs = 0.0

        # === 1. NORMAL ===
        if self.balance_capital > 0:
            capital_rest = self.balance_capital
            capital_rest_bs = self.balance_capital_bs

        if self.balance_total_interest_month > 0:
            interest_rest = self.balance_total_interest_month
            interest_rest_bs = self.balance_total_interest_month_bs

        # === 2. SCHEDULED (tiene prioridad solo si realmente existen cuotas programadas) ===
        if has_scheduled:
            if self.balance_capital_scheduled > 0:
                capital_rest = self.balance_capital_scheduled
                capital_rest_bs = self.balance_capital_scheduled_bs
            if self.balance_total_interest_month_scheduled > 0:
                interest_rest = self.balance_total_interest_month_scheduled
                interest_rest_bs = self.balance_total_interest_month_scheduled_bs

        capital_initial = self.amount_loan if self.loan_currency_mode == 'bob' else self.amount_loan_dollars
        return {
            'name': 'Formulario de amortizacion',
            'type': 'ir.actions.act_window',
            'res_model': 'form.amortization',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_capital_initial': round(capital_initial or 0.0, 2),
                'default_data_loan_id': self.id,

                # USD / Moneda base del plan
                'default_capital_rest': round(capital_rest or 0.0, 2),
                'default_interest_days_rest': round(interest_rest or 0.0, 2),

                # BS
                'default_total_capital_rest': round(capital_rest_bs or 0.0, 2),
                'default_interest_days_rest_bs': round(interest_rest_bs or 0.0, 2),

                'default_quantity_month_initial': self.months_quantity,
                'default_fixed_fee': self.fixed_fee,
                'default_total_fixed_fee': self.total_fixed_fee,
                'default_quantity_month_payment': self.total_payments_confirm,

                # Flag único para pintar en rojo cuando existen cuotas programadas
                'default_scheduled': has_scheduled,
            },
        }

    def update_loan_refinance(self):
        self._check_admin_role(_("Actualizar refinanciamiento"))
        today = fields.Date.context_today(self)
        drafts_to_unlink = self.env['loan.payment']
        draft_to_show = self.env['loan.payment']

        for record in self:
            if record.state in ('refinanced', 'expansion'):
                drafts_to_unlink |= record.loan_payment_ids.filtered(lambda x: x.state == 'draft')
            elif record.state == 'progress':
                draft_to_show |= record.loan_payment_ids.filtered(
                    lambda x: x.state == 'draft' and x.date and x.date <= today
                )

        if drafts_to_unlink:
            drafts_to_unlink.unlink()

        if not draft_to_show:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Revisión completada"),
                    'message': _("No se encontraron pagos en borrador vencidos. Borradores depurados: %s.") % len(drafts_to_unlink),
                    'sticky': False,
                    'type': 'success',
                }
            }

        return {
            'name': _('Pagos en borrador'),
            'type': 'ir.actions.act_window',
            'res_model': 'loan.payment',
            'view_mode': 'tree,form',
            'domain': [('id', 'in', draft_to_show.ids)],
            'context': {},
            'target': 'current',
        }

    # @api.depends('fixed_fee')
    # def _compute_total_fixed_fee(self):
    #     for rec in self:
    #         percentage_min_def = rec.fixed_fee * rec.amount_min_def
    #         rec.total_fixed_fee = rec.fixed_fee + percentage_min_def
    @api.depends('loan_payment_ids', 'date_approval')
    def _compute_ending_date_period(self):
        for rec in self:
            if rec.loan_payment_ids:
                rec.ending_date_period = rec.loan_payment_ids[-1].date
            else:
                rec.ending_date_period = False

    @api.depends('loan_payment_ids', 'date_approval')
    def _compute_last_payment_info(self):
        for rec in self:
            if rec.loan_payment_ids:
                last_payment = rec.loan_payment_ids[-1]
                rec.last_payment_id = last_payment
                state_value = last_payment.state
                selection = rec.loan_payment_ids._fields['state'].selection
                rec.state_last_payment = dict(selection).get(state_value, '')
                rec.last_capital_index_initial = last_payment.capital_index_initial or 0.0
                rec.last_capital_index_initial_bolivianos = last_payment.capital_index_initial_bolivianos or 0.0
                rec.last_interest_month_surpluy = last_payment.interest_month_surpluy or 0.0
                rec.last_interest_month_surpluy_bolivianos = last_payment.interest_month_surpluy_bolivianos or 0.0
            else:
                rec.last_payment_id = False
                rec.state_last_payment = False
                rec.last_capital_index_initial = 0.0
                rec.last_capital_index_initial_bolivianos = 0.0
                rec.last_interest_month_surpluy = 0.0
                rec.last_interest_month_surpluy_bolivianos = 0.0

    def done_loan(self):
        self._check_not_only_loan_user()
        for rec in self:
            if rec.state != 'liquidation_process':
                pending_payments = rec.loan_payment_ids.filtered(
                    lambda x: x.state in ('draft', 'scheduled', 'scheduled_mora')
                )
                if pending_payments:
                    raise ValidationError(_(
                        'No se puede finalizar el préstamo porque existen %s cuotas pendientes '
                        '(en borrador o programadas). Debe procesar todos los pagos antes de concluir.'
                    ) % len(pending_payments))

            rec.state = 'done'
            rec.message_post(
                body=_("El préstamo ha sido finalizado correctamente tras verificar que no existen pagos pendientes."))

    def recalculate_historical(self):
        """
        Recálculo optimizado en lote de intereses y conversiones en Bs (solo Administrador).
        Protege cuotas que ya tienen asiento contable publicado.
        """
        self._check_admin_role(_("Actualizar intereses"))
        ctx = dict(self.env.context, mail_notrack=True, tracking_disable=True)
        records_to_process = self.with_context(ctx)

        eligible_states = ('draft', 'scheduled', 'ministry_defense', 'ministry_defense_warrantor', 'payment_mora')
        payments = records_to_process.mapped('loan_payment_ids').filtered(
            lambda x: x.state in eligible_states
            and not (x.account_move_id and x.account_move_id.state == 'posted')
        )

        _logger.info(
            "Recálculo masivo optimizado: %s préstamo(s), %s cuota(s) elegible(s) sin asiento publicado.",
            len(records_to_process),
            len(payments),
        )
        if payments:
            payments._compute_interest()

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Recálculo Finalizado"),
                'message': _("Se recalcularon %s cuota(s) en %s préstamo(s) (omitiendo cuotas con asiento publicado).") % (
                    len(payments), len(records_to_process)
                ),
                'sticky': False,
                'type': 'success',
            }
        }

    def loan_observed(self):
        self._check_not_only_loan_user()
        for record in self:
            record.state = 'observed'
            record.message_post(body=_("El préstamo ha sido marcado como observado. Se requiere revisión adicional."))

    def loan_change_dollar(self):
        """Actualiza montos equivalentes en Bs de las cuotas en lote (solo Administrador)."""
        self._check_admin_role(_("Actualizar tipo de cambio"))
        ctx = dict(self.env.context, mail_notrack=True, tracking_disable=True)
        payments = self.with_context(ctx).mapped('loan_payment_ids')
        if payments:
            payments.action_change_dollar()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Tipo de cambio actualizado"),
                'message': _("Se actualizaron %s cuota(s) en %s préstamo(s).") % (len(payments), len(self)),
                'sticky': False,
                'type': 'success',
            }
        }