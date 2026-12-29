from odoo import api, fields, models


class LoanAccountingConfig(models.Model):
    _name = 'loan.accounting.config'
    _description = 'Configuración contable por tipo de préstamo'
    _rec_name = 'with_guarantor'
    _order = 'id asc'

    company_id = fields.Many2one(
        'res.company',
        string='Compañía',
        required=True,
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(string='Activo', default=True)
    with_guarantor = fields.Selection(
        selection=[
            ('loan_guarantor', 'Prestamo regular con garantes'),
            ('no_loan_guarantor', 'Prestamo regular sin garantes'),
            ('mortgage', 'Prestamo hipotecario'),
            ('mortgage_especial', 'Prestamo especial'),
        ],
        string='Tipo de préstamo',
        required=True,
    )

    # Contabilidad Egresos (loan.application -> approve_egreso)
    journal_id = fields.Many2one('account.journal', string='Diario Egreso')
    account_loan_id = fields.Many2one(
        'account.account',
        string='Cuenta de préstamo (Debe)',
        domain=[('deprecated', '=', False)],
    )
    account_egreso_id = fields.Many2one(
        'account.account',
        string='Cuenta de egreso / Banco (Haber)',
        domain=[('deprecated', '=', False)],
    )
    account_monto_refinanciamiento = fields.Many2one(
        'account.account',
        string='Cuenta Saldo anterior (Refinanciamiento)',
        domain=[('deprecated', '=', False)],
    )
    account_monto_meses_interes = fields.Many2one(
        'account.account',
        string='Cuenta Saldo días excedentes (Refinanciamiento)',
        domain=[('deprecated', '=', False)],
    )

    # Contabilidad Ingresos (loan.application / loan.payment -> create_account_move)
    journal_income_id = fields.Many2one('account.journal', string='Diario Ingreso')
    account_income = fields.Many2one(
        'account.account',
        string='Cuenta de ingreso / Banco (Debe)',
        domain=[('deprecated', '=', False)],
    )
    account_capital_index_id = fields.Many2one(
        'account.account',
        string='Cuenta de capital (Haber)',
        domain=[('deprecated', '=', False)],
    )
    account_interest_base = fields.Many2one(
        'account.account',
        string='Cuenta de interés (Haber)',
        domain=[('deprecated', '=', False)],
    )
    account_interest_surplus = fields.Many2one(
        'account.account',
        string='Cuenta Fondo por Contingencia (Haber)',
        domain=[('deprecated', '=', False)],
    )
    account_res_mortgage = fields.Many2one(
        'account.account',
        string='Cuenta Fondo por Contingencia Hipotecario (Haber)',
        domain=[('deprecated', '=', False)],
    )
    account_percentage_mindef = fields.Many2one(
        'account.account',
        string='Cuenta Porcentaje Min. Defensa (Haber)',
        domain=[('deprecated', '=', False)],
    )
    account_surpluy_days = fields.Many2one(
        'account.account',
        string='Cuenta Días Excedentes / Excedente (Haber)',
        domain=[('deprecated', '=', False)],
    )

    # Contabilidad Liquidación (finalized.loan -> action_confirm)
    finalized_journal_id = fields.Many2one('account.journal', string='Diario Liquidación')
    finalized_account_loan_id = fields.Many2one(
        'account.account',
        string='Cuenta Ingreso / Banco Liquidación (Debe)',
        domain=[('deprecated', '=', False)],
    )
    finalized_account_amortization_id = fields.Many2one(
        'account.account',
        string='Cuenta Amortización Préstamo (Haber)',
        domain=[('deprecated', '=', False)],
    )
    finalized_account_other_income_id = fields.Many2one(
        'account.account',
        string='Cuenta Otros Ingresos / Días Excedentes (Haber)',
        domain=[('deprecated', '=', False)],
    )

    _sql_constraints = [
        (
            'unique_with_guarantor_company',
            'unique(with_guarantor, company_id)',
            'Ya existe una configuración contable para este tipo de préstamo en esta compañía.',
        ),
    ]

    @api.model
    def get_config_for_type(self, with_guarantor, company_id=None):
        if not with_guarantor:
            return self.browse()
        company_id = company_id or self.env.company.id
        return self.sudo().search([
            ('with_guarantor', '=', with_guarantor),
            ('company_id', '=', company_id),
            ('active', '=', True),
        ], limit=1)

    def get_loan_accounting_vals(self):
        """Retorna el diccionario de diarios/cuentas por defecto para loan.application."""
        self.ensure_one()
        return {
            'journal_id': self.journal_id.id or False,
            'account_loan_id': self.account_loan_id.id or False,
            'account_egreso_id': self.account_egreso_id.id or False,
            'account_monto_refinanciamiento': self.account_monto_refinanciamiento.id or False,
            'account_monto_meses_interes': self.account_monto_meses_interes.id or False,
            'journal_income_id': self.journal_income_id.id or False,
            'account_income': self.account_income.id or False,
            'account_capital_index_id': self.account_capital_index_id.id or False,
            'account_interest_base': self.account_interest_base.id or False,
            'account_interest_surplus': (
                (self.account_res_mortgage or self.account_interest_surplus).id
                if self.with_guarantor in ('mortgage', 'mortgage_especial')
                else self.account_interest_surplus.id
            ) or False,
            'account_percentage_mindef': self.account_percentage_mindef.id or False,
            'account_surpluy_days': self.account_surpluy_days.id or False,
        }

    def get_finalized_accounting_vals(self):
        """Retorna el diccionario de diario/cuentas por defecto para finalized.loan."""
        self.ensure_one()
        return {
            'journal_id': (self.finalized_journal_id or self.journal_income_id).id or False,
            'account_loan_id': (self.finalized_account_loan_id or self.account_income).id or False,
            'account_regular_loan_amortization': (
                self.finalized_account_amortization_id or self.account_capital_index_id
            ).id or False,
            'account_other_income': (
                self.finalized_account_other_income_id or self.account_surpluy_days
            ).id or False,
        }
