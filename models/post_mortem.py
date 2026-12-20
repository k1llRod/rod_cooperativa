from odoo import api, fields, models, tools, _
from odoo.exceptions import AccessError, UserError, ValidationError

class PostMortem(models.Model):
    _name = 'post.mortem'
    _description = 'Post Mortem'

    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(string='Codigo')
    family_ids = fields.Many2many('family',
                                  string='Beneficiarios/as',
                                  domain="[('partner_id', '=', partner_id)]")
    partner_id = fields.Many2one('res.partner', string='Socio')
    type_discount_post_mortem = fields.Selection([('traspaso_cossmil', 'Traspaso COSSMIL'), ('devolucion_aporte', 'Devolucion de aportes')], string='Tipo de retorno post mortem')
    type_payment = fields.Selection([('post_mortem', 'Post mortem'),
                                     ('longevity', 'Longevidad'),
                                     ('annual_discount', 'Por descuento anual')],
                                    string='Tipo de pago')
    # partner_payroll_id = fields.Many2one('partner.payroll', string='Aportes del socio')
    # since = fields.Date(string='Desde', related='partner_payroll_id.since_payment', store=True)
    # until = fields.Date(string='Hasta', related='partner_payroll_id.until_payment', store=True)
    return_amount = fields.Float(string='Monto devuelto')
    return_amount_beneficiary = fields.Float(string='M. devuelto post mortem beneficiario')
    return_logevity_amount = fields.Float(string='M. devuelto longevidad socio')
    payment_date = fields.Date(string='Fecha de pago')
    observation = fields.Text(string='Observación')
    journal_id = fields.Many2one('account.journal', string='Diario de registro')
    account_move_id = fields.Many2one('account.move', string='Asiento contable')

    account_pm_debe_id = fields.Many2one('account.account', string='Cuenta salida Post-Mortem (Debe)', store=True)
    amount_pm_debe = fields.Float(string='Monto salida Post-Mortem (Debe)')
    account_pm_post_mortem_id = fields.Many2one('account.account', string='Cuenta Post-Mortem (Haber)',  store=True)
    amount_pm_post_mortem = fields.Float(string='Monto Post-Mortem (Haber)')
    account_pm_regulation_cup_id = fields.Many2one('account.account', string='Cuenta tasa de regulacion (Haber)',  store=True)
    amount_pm_regulation_cup = fields.Float(string='Monto tasa de regulacion (Haber)')
    account_pm_inscription_id = fields.Many2one('account.account', string='Cuenta desvincualcion Post-Mortem (Haber)',  store=True)
    amount_pm_inscription = fields.Float(string='Monto desvincualcion Post-Mortem (Haber)')

    state = fields.Selection([('draft', 'Borrador'),
                              ('verification', 'Verificacion'),
                              ('paid', 'Pagado')],
                             string='Estado', default='draft')

    @api.model
    def _get_param_int(self, key):
        raw_val = self.env['ir.config_parameter'].sudo().get_param(key, default=False)
        raw_str = str(raw_val).strip() if raw_val else ''
        return int(raw_str) if raw_str.isdigit() and raw_str != '0' else False

    @api.model
    def create(self, vals):
        # Secuencia
        if not vals.get('name') or vals.get('name') == '/':
            vals['name'] = self.env['ir.sequence'].next_by_code('post.mortem') or '/'

        # Cargar cuentas desde Ajustes solo si no fueron indicadas explícitamente
        param_map = {
            'account_pm_debe_id': 'rod_cooperativa.account_pm_debe_id',
            'account_pm_post_mortem_id': 'rod_cooperativa.account_pm_post_mortem_id',
            'account_pm_regulation_cup_id': 'rod_cooperativa.account_pm_regulation_cup_id',
            'account_pm_inscription_id': 'rod_cooperativa.account_pm_inscription_id',
        }
        for field_name, param_key in param_map.items():
            if not vals.get(field_name):
                vals[field_name] = self._get_param_int(param_key)

        return super(PostMortem, self).create(vals)

    @api.onchange('amount_pm_debe', 'amount_pm_regulation_cup', 'amount_pm_inscription')
    def _onchange_amounts_balance(self):
        """
        Lógica de equilibrio:
        Debe (Gasto) = Haber (Neto + Cup + Inscripción)
        """
        for record in self:
            debe = record.amount_pm_debe or 0.0
            cup = record.amount_pm_regulation_cup or 0.0
            ins = record.amount_pm_inscription or 0.0

            # Calculamos el neto (Lo que sobra del debe tras deducciones)
            neto_post_mortem = debe - (cup + ins)

            # Asignamos los valores
            record.amount_pm_post_mortem = neto_post_mortem
            record.return_amount = neto_post_mortem

            if neto_post_mortem < 0:
                return {
                    'warning': {
                        'title': _("Cuidado"),
                        'message': _("Las deducciones son mayores al monto del Debe. El neto es negativo.")
                    }
                }

    def action_verification(self):
        self.state = 'verification'

    def action_draft(self):
        for record in self:
            if record.account_move_id and record.account_move_id.state == 'posted':
                raise UserError(_(
                    "No se puede volver a borrador porque el asiento contable '%s' ya está publicado. "
                    "Primero debe cancelarlo o pasarlo a borrador en Contabilidad."
                ) % (record.account_move_id.name or record.account_move_id.id))
            record.state = 'draft'

    def action_paid(self):
        if not self.env.su and not (
            self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_operator')
            or self.env.user.has_group('rod_cooperativa.group_rod_cooperativa_administrator')
        ):
            raise AccessError(_(
                "Solo los roles Operador o Administrador pueden generar el asiento contable de Post-Mortem."
            ))

        last_move = False
        for record in self:
            # Candado anti-duplicados: si ya tiene asiento activo, no crear otro
            if record.account_move_id and record.account_move_id.state != 'cancel':
                if record.state != 'paid':
                    record.state = 'paid'
                last_move = record.account_move_id
                continue

            debe = round(record.amount_pm_debe or 0.0, 2)
            neto = round(record.amount_pm_post_mortem or 0.0, 2)
            cup = round(record.amount_pm_regulation_cup or 0.0, 2)
            ins = round(record.amount_pm_inscription or 0.0, 2)

            if debe <= 0:
                raise UserError(_("El monto de salida Post-Mortem (Debe) debe ser mayor a 0."))
            if neto < 0 or cup < 0 or ins < 0:
                raise UserError(_("Los montos del Haber en Post-Mortem no pueden ser negativos."))

            # 1. Validar equilibrio contable
            total_haber = round(neto + cup + ins, 2)
            if debe != total_haber:
                raise UserError(_(
                    "El asiento contable no está en equilibrio (Debe: %.2f != Haber: %.2f)."
                ) % (debe, total_haber))

            # 2. Validar cuentas obligatorias según montos > 0
            if not record.account_pm_debe_id:
                raise UserError(_("Debe configurar la Cuenta salida Post-Mortem (Debe)."))
            if neto > 0 and not record.account_pm_post_mortem_id:
                raise UserError(_("Debe configurar la Cuenta Post-Mortem (Haber)."))
            if cup > 0 and not record.account_pm_regulation_cup_id:
                raise UserError(_("Debe configurar la Cuenta tasa de regulación CUP (Haber)."))
            if ins > 0 and not record.account_pm_inscription_id:
                raise UserError(_("Debe configurar la Cuenta desvinculación Post-Mortem (Haber)."))

            journal = record.journal_id or self.env['account.journal'].search([('type', '=', 'general')], limit=1)
            if not journal:
                raise UserError(_("Debe seleccionar un Diario de registro antes de generar el asiento contable."))

            # 3. Preparar las líneas del asiento (Account Move Lines)
            line_ids = [(0, 0, {
                'name': '',
                'account_id': record.account_pm_debe_id.id,
                'debit': debe,
                'credit': 0.0,
                'partner_id': record.partner_id.id,
            })]

            if neto > 0:
                line_ids.append((0, 0, {
                    'name': '',
                    'account_id': record.account_pm_post_mortem_id.id,
                    'debit': 0.0,
                    'credit': neto,
                    'partner_id': record.partner_id.id,
                }))

            if cup > 0:
                line_ids.append((0, 0, {
                    'name': '',
                    'account_id': record.account_pm_regulation_cup_id.id,
                    'debit': 0.0,
                    'credit': cup,
                    'partner_id': record.partner_id.id,
                }))

            if ins > 0:
                line_ids.append((0, 0, {
                    'name': '',
                    'account_id': record.account_pm_inscription_id.id,
                    'debit': 0.0,
                    'credit': ins,
                    'partner_id': record.partner_id.id,
                }))

            # 4. Crear el Asiento Contable (Account Move)
            move_vals = {
                'date': record.payment_date or fields.Date.context_today(self),
                'journal_id': journal.id,
                'ref': record.name,
                'move_type': 'entry',
                'line_ids': line_ids,
            }

            move = self.env['account.move'].create(move_vals)

            # 5. Guardar referencia del asiento y cambiar estado
            record.write({
                'account_move_id': move.id,
                'state': 'paid',
            })
            last_move = move

        if len(self) == 1 and last_move:
            return {
                'name': _('Asiento contable - %s') % self.name,
                'type': 'ir.actions.act_window',
                'res_model': 'account.move',
                'res_id': last_move.id,
                'view_mode': 'form',
                'target': 'current',
            }
