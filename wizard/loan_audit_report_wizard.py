# -*- coding: utf-8 -*-
import io
import base64
import calendar
from datetime import date
import xlsxwriter
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class LoanAuditReportWizard(models.TransientModel):
    _name = 'loan.audit.report.wizard'
    _description = 'Asistente de Auditoría Mensual de Préstamos y Contabilidad'

    month = fields.Selection([
        ('01', 'Enero'), ('02', 'Febrero'), ('03', 'Marzo'),
        ('04', 'Abril'), ('05', 'Mayo'), ('06', 'Junio'),
        ('07', 'Julio'), ('08', 'Agosto'), ('09', 'Septiembre'),
        ('10', 'Octubre'), ('11', 'Noviembre'), ('12', 'Diciembre'),
    ], string='Mes', required=True, default=lambda self: fields.Date.today().strftime('%m'))

    year = fields.Integer(
        string='Gestión (Año)',
        required=True,
        default=lambda self: fields.Date.today().year
    )
    period = fields.Char(string='Periodo (MM/YYYY)', compute='_compute_period', store=True)
    only_observations = fields.Boolean(
        string='Mostrar solo observaciones / descuadres',
        default=False,
        help='Filtra en el detalle únicamente registros sin asiento, en borrador o con diferencias de monto.'
    )

    # Campos para descarga directa de Excel
    excel_file = fields.Binary(string='Archivo Excel', readonly=True)
    excel_filename = fields.Char(string='Nombre de archivo', readonly=True)

    @api.depends('month', 'year')
    def _compute_period(self):
        for rec in self:
            if rec.month and rec.year:
                rec.period = f"{rec.month}/{rec.year}"
            else:
                rec.period = ''

    def _get_period_bounds(self):
        self.ensure_one()
        m = int(self.month)
        y = int(self.year)
        last_day = calendar.monthrange(y, m)[1]
        return date(y, m, 1), date(y, m, last_day)

    def _get_audit_data(self):
        """
        Motor central de auditoría: extrae y cruza Egresos, Planillas MINDEF
        e Ingresos Individuales del mes seleccionado.
        """
        self.ensure_one()
        date_start, date_end = self._get_period_bounds()
        period_str = self.period

        # =====================================================================
        # BLOQUE 1: EGRESOS (loan.application por fecha de aprobación en el mes)
        # =====================================================================
        active_loan_states = ('progress', 'liquidation_process', 'done', 'refinanced', 'expansion')
        loans = self.env['loan.application'].search([
            ('date_approval', '>=', date_start),
            ('date_approval', '<=', date_end),
        ], order='date_approval asc, name asc')

        egresos_rows = []
        tot_egreso_op = 0.0
        tot_egreso_cont = 0.0
        obs_egresos_count = 0

        state_loan_labels = dict(self.env['loan.application']._fields['state'].selection)
        type_guarantor_labels = dict(self.env['loan.application']._fields['with_guarantor'].selection)
        move_state_labels = {'draft': 'Borrador', 'posted': 'Contabilizado', 'cancel': 'Cancelado'}

        for loan in loans:
            move = loan.accounting_entry_id
            monto_op = round(loan.amount_loan or 0.0, 2)
            # En el asiento de egreso (approve_egreso), el débito a account_loan_id es amount_loan
            monto_cont = 0.0
            if move and move.state != 'cancel':
                monto_cont = round(sum(move.line_ids.mapped('debit')), 2)

            diff = round(monto_op - monto_cont, 2)
            es_activo = loan.state in active_loan_states

            # Evaluación de auditoría
            if es_activo and not move:
                dictamen = 'CRÍTICO: Sin asiento de egreso'
                is_obs = True
            elif not es_activo and move and move.state == 'posted':
                dictamen = 'ALERTA: Estado no activo con asiento contabilizado'
                is_obs = True
            elif move and move.state == 'draft':
                dictamen = 'OBSERVADO: Asiento en borrador'
                is_obs = True
            elif move and move.state == 'cancel':
                dictamen = 'OBSERVADO: Asiento cancelado'
                is_obs = True
            elif es_activo and abs(diff) >= 0.05:
                dictamen = f'DESCUADRE: Dif. Bs {diff:,.2f}'
                is_obs = True
            elif not es_activo and not move:
                dictamen = 'OK (Trámite sin desembolso)'
                is_obs = False
            else:
                dictamen = 'OK - Cuadrado'
                is_obs = False

            if es_activo:
                tot_egreso_op += monto_op
                if move and move.state == 'posted':
                    tot_egreso_cont += monto_cont

            if is_obs:
                obs_egresos_count += 1

            if self.only_observations and not is_obs:
                continue

            egresos_rows.append({
                'code': loan.name or f'ID-{loan.id}',
                'date_approval': loan.date_approval.strftime('%d/%m/%Y') if loan.date_approval else '',
                'code_contact': loan.code_contact or '',
                'partner': loan.partner_id.name or '',
                'modality': type_guarantor_labels.get(loan.with_guarantor, loan.type_loan or ''),
                'state_label': state_loan_labels.get(loan.state, loan.state),
                'amount_op': monto_op,
                'refinance_coaa': round((loan.loan_historical_coaa or 0.0) + (loan.interest_day_rest_bs or 0.0), 2),
                'move_name': move.name if move else 'SIN ASIENTO',
                'move_state': move_state_labels.get(move.state, 'N/A') if move else 'Sin Asiento',
                'amount_cont': monto_cont,
                'diff': diff,
                'dictamen': dictamen,
                'is_obs': is_obs,
            })

        # =====================================================================
        # BLOQUE 2: INGRESOS POR PLANILLA MINISTERIO DE DEFENSA (wizard.loan)
        # =====================================================================
        mindef_states = ('ministry_defense', 'ministry_defense_warrantor', 'debt_settlement_mindef')
        mindef_payments = self.env['loan.payment'].search([
            ('period', '=', period_str),
            ('state', 'in', mindef_states),
        ])
        not_discounted_payments = self.env['loan.payment'].search([
            ('period', '=', period_str),
            ('state', '=', 'not_discounted'),
        ])

        # Agrupar pagos MINDEF por asiento contable vinculado (account_move_id)
        mindef_moves = mindef_payments.mapped('account_move_id')
        orphan_mindef = mindef_payments.filtered(lambda p: not p.account_move_id)

        planilla_summary = []
        tot_mindef_op = round(sum(mindef_payments.mapped('amount_returned_coa')), 2)
        tot_mindef_cont = 0.0
        obs_mindef_count = 0

        # Desglose teórico acumulado de todas las cuotas MINDEF del periodo
        reg_pay = mindef_payments.filtered(lambda x: x.with_guarantor in ('loan_guarantor', 'no_loan_guarantor'))
        hip_pay = mindef_payments.filtered(lambda x: x.with_guarantor == 'mortgage')
        hip_esp_pay = mindef_payments.filtered(lambda x: x.with_guarantor == 'mortgage_especial')

        distribucion_mindef = {
            'total_returned_coa': tot_mindef_op,
            'cap_regular_bs': round(sum(reg_pay.mapped('capital_index_initial_bolivianos')), 2),
            'cap_hipotecario_bs': round(sum(hip_pay.mapped('capital_index_initial_bolivianos')), 2),
            'cap_hip_especial_bs': round(sum(hip_esp_pay.mapped('capital_index_initial_bolivianos')), 2),
            'interes_regular_bs': round(sum(reg_pay.mapped('interest_base_bolivianos')), 2),
            'interes_hipotecario_bs': round(sum((hip_pay | hip_esp_pay).mapped('interest_base_mortgage_bs')), 2),
            'fondo_cont_bs': round(sum(reg_pay.mapped('res_social_bolivianos')), 2),
            'fondo_hip_bs': round(sum((hip_pay | hip_esp_pay).mapped('res_mortgage_bolivianos')), 2),
            'dias_excedentes_bs': round(sum(mindef_payments.mapped('interest_month_surpluy_bolivianos')), 2),
            'comision_coa_bs': round(sum(mindef_payments.mapped('coa_commission_bs')), 2),
            'not_discounted_count': len(not_discounted_payments),
            'not_discounted_bs': round(sum(not_discounted_payments.mapped('amount_total_bs')), 2),
        }
        suma_rubros = (
            distribucion_mindef['cap_regular_bs']
            + distribucion_mindef['cap_hipotecario_bs']
            + distribucion_mindef['cap_hip_especial_bs']
            + distribucion_mindef['interes_regular_bs']
            + distribucion_mindef['interes_hipotecario_bs']
            + distribucion_mindef['fondo_cont_bs']
            + distribucion_mindef['fondo_hip_bs']
            + distribucion_mindef['dias_excedentes_bs']
            + distribucion_mindef['comision_coa_bs']
        )
        distribucion_mindef['diferencia_ajuste_bs'] = round(tot_mindef_op - suma_rubros, 2)

        for mv in mindef_moves:
            linked_pays = mindef_payments.filtered(lambda p: p.account_move_id.id == mv.id)
            op_sum = round(sum(linked_pays.mapped('amount_returned_coa')), 2)
            cont_sum = round(sum(mv.line_ids.mapped('debit')), 2) if mv.state != 'cancel' else 0.0
            diff_mv = round(op_sum - cont_sum, 2)

            if mv.state == 'posted':
                tot_mindef_cont += cont_sum

            if mv.state == 'draft':
                dict_mv = 'OBSERVADO: Asiento de planilla en borrador'
                is_obs = True
            elif mv.state == 'cancel':
                dict_mv = 'CRÍTICO: Asiento de planilla cancelado'
                is_obs = True
            elif abs(diff_mv) >= 0.05:
                dict_mv = f'DESCUADRE: Cuotas vs Asiento (Dif Bs {diff_mv:,.2f})'
                is_obs = True
            else:
                dict_mv = 'OK - Planilla Contabilizada y Cuadrada'
                is_obs = False

            if is_obs:
                obs_mindef_count += 1

            planilla_summary.append({
                'move_name': mv.name,
                'move_date': mv.date.strftime('%d/%m/%Y') if mv.date else '',
                'ref': mv.ref or '',
                'move_state': move_state_labels.get(mv.state, mv.state),
                'payments_count': len(linked_pays),
                'amount_op': op_sum,
                'amount_cont': cont_sum,
                'diff': diff_mv,
                'dictamen': dict_mv,
                'is_obs': is_obs,
            })

        if orphan_mindef:
            obs_mindef_count += 1
            orphan_op = round(sum(orphan_mindef.mapped('amount_returned_coa')), 2)
            planilla_summary.append({
                'move_name': 'SIN ASIENTO (HUÉRFANOS)',
                'move_date': '-',
                'ref': f'{len(orphan_mindef)} cuotas conciliadas sin asiento vinculado',
                'move_state': 'Sin Asiento',
                'payments_count': len(orphan_mindef),
                'amount_op': orphan_op,
                'amount_cont': 0.0,
                'diff': orphan_op,
                'dictamen': 'CRÍTICO: Cuotas de planilla sin asiento contable',
                'is_obs': True,
            })

        # =====================================================================
        # BLOQUE 3: INGRESOS INDIVIDUALES (Transferencias, Amortizaciones, etc.)
        # =====================================================================
        indiv_states = (
            'transfer',
            'amortization',
            'debt_settlement_deposit',
            'debt_settlement_contributions',
            'payment_mora',
        )
        indiv_payments = self.env['loan.payment'].search([
            ('period', '=', period_str),
            ('state', 'in', indiv_states),
        ], order='date_payment asc, id asc')

        indiv_rows = []
        tot_indiv_op = 0.0
        tot_indiv_cont = 0.0
        obs_indiv_count = 0
        pay_state_labels = dict(self.env['loan.payment']._fields['state'].selection)

        for pay in indiv_payments:
            mv = pay.account_move_id
            monto_op = round(pay.amount_payment if pay.amount_payment > 0 else (pay.amount_total_bs or 0.0), 2)
            monto_cont = round(sum(mv.line_ids.mapped('debit')), 2) if (mv and mv.state != 'cancel') else 0.0
            diff = round(monto_op - monto_cont, 2)

            tot_indiv_op += monto_op
            if mv and mv.state == 'posted':
                tot_indiv_cont += monto_cont

            if not mv:
                dictamen = 'CRÍTICO: Sin asiento individual'
                is_obs = True
            elif mv.state == 'draft':
                dictamen = 'OBSERVADO: Asiento en borrador'
                is_obs = True
            elif mv.state == 'cancel':
                dictamen = 'OBSERVADO: Asiento cancelado'
                is_obs = True
            elif abs(diff) >= 0.05:
                dictamen = f'DESCUADRE: Dif. Bs {diff:,.2f}'
                is_obs = True
            else:
                dictamen = 'OK - Cuadrado'
                is_obs = False

            if is_obs:
                obs_indiv_count += 1

            if self.only_observations and not is_obs:
                continue

            indiv_rows.append({
                'period': pay.period,
                'date_payment': pay.date_payment.strftime('%d/%m/%Y') if pay.date_payment else (
                    pay.date.strftime('%d/%m/%Y') if pay.date else ''
                ),
                'loan_code': pay.loan_application_ids.name or '',
                'cuota': pay.name or '',
                'code_contact': pay.code_contact or '',
                'partner': pay.partner_id.name or '',
                'state_label': pay_state_labels.get(pay.state, pay.state),
                'amount_plan_bs': round(pay.amount_total_bs or 0.0, 2),
                'amount_op': monto_op,
                'move_name': mv.name if mv else 'SIN ASIENTO',
                'move_state': move_state_labels.get(mv.state, 'N/A') if mv else 'Sin Asiento',
                'amount_cont': monto_cont,
                'diff': diff,
                'dictamen': dictamen,
                'is_obs': is_obs,
            })

        return {
            'period': period_str,
            'month_label': dict(self._fields['month'].selection).get(self.month),
            'year': self.year,
            'generated_at': fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%d/%m/%Y %H:%M'),
            'user_name': self.env.user.name,
            'kpis': {
                'egreso_op': round(tot_egreso_op, 2),
                'egreso_cont': round(tot_egreso_cont, 2),
                'egreso_diff': round(tot_egreso_op - tot_egreso_cont, 2),
                'egreso_obs': obs_egresos_count,
                'egreso_total_count': len(loans),

                'mindef_op': round(tot_mindef_op, 2),
                'mindef_cont': round(tot_mindef_cont, 2),
                'mindef_diff': round(tot_mindef_op - tot_mindef_cont, 2),
                'mindef_obs': obs_mindef_count,
                'mindef_total_count': len(mindef_payments),

                'indiv_op': round(tot_indiv_op, 2),
                'indiv_cont': round(tot_indiv_cont, 2),
                'indiv_diff': round(tot_indiv_op - tot_indiv_cont, 2),
                'indiv_obs': obs_indiv_count,
                'indiv_total_count': len(indiv_payments),

                'total_ingresos_op': round(tot_mindef_op + tot_indiv_op, 2),
                'total_ingresos_cont': round(tot_mindef_cont + tot_indiv_cont, 2),
                'flujo_neto_contable': round((tot_mindef_cont + tot_indiv_cont) - tot_egreso_cont, 2),
            },
            'egresos': egresos_rows,
            'planilla_summary': planilla_summary,
            'distribucion_mindef': distribucion_mindef,
            'individuales': indiv_rows,
        }

    # =========================================================================
    # ACCIÓN 1: GENERAR REPORTE PDF (QWEB)
    # =========================================================================
    def action_print_pdf(self):
        self.ensure_one()
        return self.env.ref('rod_cooperativa.action_report_loan_audit_pdf').report_action(self)

    # =========================================================================
    # ACCIÓN 2: GENERAR REPORTE EXCEL (.XLSX)
    # =========================================================================
    def action_print_excel(self):
        self.ensure_one()
        data = self._get_audit_data()
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})

        # Estilos Corporativos
        fmt_title = workbook.add_format({
            'bold': True, 'font_size': 13, 'font_color': '#FFFFFF',
            'bg_color': '#0F2537', 'align': 'left', 'valign': 'vcenter'
        })
        fmt_sub = workbook.add_format({
            'italic': True, 'font_size': 10, 'font_color': '#E2E8F0',
            'bg_color': '#1B365D', 'align': 'left', 'valign': 'vcenter'
        })
        fmt_header = workbook.add_format({
            'bold': True, 'font_size': 10, 'font_color': '#FFFFFF',
            'bg_color': '#1B365D', 'border': 1, 'align': 'center',
            'valign': 'vcenter', 'text_wrap': True
        })
        fmt_sec = workbook.add_format({
            'bold': True, 'font_size': 11, 'font_color': '#0F2537',
            'bg_color': '#D9E2EC', 'border': 1, 'align': 'left', 'valign': 'vcenter'
        })
        fmt_text = workbook.add_format({'font_size': 10, 'border': 1, 'valign': 'vcenter'})
        fmt_center = workbook.add_format({'font_size': 10, 'border': 1, 'align': 'center', 'valign': 'vcenter'})
        fmt_num = workbook.add_format({'font_size': 10, 'border': 1, 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        fmt_num_bold = workbook.add_format({'bold': True, 'font_size': 10, 'border': 1, 'bg_color': '#EDF2F7', 'num_format': '#,##0.00', 'align': 'right', 'valign': 'vcenter'})
        fmt_ok = workbook.add_format({'bold': True, 'font_size': 10, 'border': 1, 'bg_color': '#C6F6D5', 'font_color': '#22543D', 'align': 'center', 'valign': 'vcenter'})
        fmt_obs = workbook.add_format({'bold': True, 'font_size': 10, 'border': 1, 'bg_color': '#FED7D7', 'font_color': '#742A2A', 'align': 'center', 'valign': 'vcenter'})

        # ---------------------------------------------------------------------
        # PESTAÑA 1: RESUMEN EJECUTIVO MENSUAL
        # ---------------------------------------------------------------------
        ws1 = workbook.add_worksheet('1_Resumen_Mensual')
        ws1.merge_range('A1:G1', f"AUDITORÍA MENSUAL DE PRÉSTAMOS Y CONTABILIDAD - PERIODO {data['period']}", fmt_title)
        ws1.merge_range('A2:G2', f"Cooperativa COA - 4 de Diciembre R.L. | Generado: {data['generated_at']} por {data['user_name']}", fmt_sub)
        ws1.set_row(0, 26)
        ws1.set_row(1, 20)

        headers_1 = [
            'Concepto / Bloque Auditado', 'Registros', 'Monto Operativo (Bs)',
            'Monto Contabilizado (Bs)', 'Diferencia (Bs)', 'Observaciones', 'Estado General'
        ]
        ws1.set_row(3, 24)
        for col, h in enumerate(headers_1):
            ws1.write(3, col, h, fmt_header)

        k = data['kpis']
        resumen_rows = [
            ('1. Egresos por Desembolso de Préstamos', k['egreso_total_count'], k['egreso_op'], k['egreso_cont'], k['egreso_diff'], k['egreso_obs']),
            ('2. Ingresos Planilla Ministerio de Defensa', k['mindef_total_count'], k['mindef_op'], k['mindef_cont'], k['mindef_diff'], k['mindef_obs']),
            ('3. Ingresos Individuales (Transf. / Amort.)', k['indiv_total_count'], k['indiv_op'], k['indiv_cont'], k['indiv_diff'], k['indiv_obs']),
        ]
        for idx, r in enumerate(resumen_rows, start=4):
            ws1.set_row(idx, 20)
            ws1.write(idx, 0, r[0], fmt_text)
            ws1.write(idx, 1, r[1], fmt_center)
            ws1.write(idx, 2, r[2], fmt_num)
            ws1.write(idx, 3, r[3], fmt_num)
            ws1.write(idx, 4, r[4], fmt_num)
            ws1.write(idx, 5, r[5], fmt_center)
            is_clean = (abs(r[4]) < 0.05 and r[5] == 0)
            ws1.write(idx, 6, 'CUADRADO' if is_clean else 'CON OBSERVACIONES', fmt_ok if is_clean else fmt_obs)

        # Totales de Ingresos
        ws1.set_row(7, 22)
        ws1.write(7, 0, 'TOTAL INGRESOS DEL PERIODO (2 + 3)', fmt_sec)
        ws1.write(7, 1, k['mindef_total_count'] + k['indiv_total_count'], fmt_sec)
        ws1.write(7, 2, k['total_ingresos_op'], fmt_num_bold)
        ws1.write(7, 3, k['total_ingresos_cont'], fmt_num_bold)
        ws1.write(7, 4, round(k['total_ingresos_op'] - k['total_ingresos_cont'], 2), fmt_num_bold)
        ws1.write(7, 5, k['mindef_obs'] + k['indiv_obs'], fmt_sec)
        ws1.write(7, 6, '', fmt_sec)

        # Cuadro de Distribución Contable Planilla MINDEF
        ws1.merge_range('A10:D10', f"DISTRIBUCIÓN TEÓRICA VS PLANILLA MINDEF ({data['period']})", fmt_sec)
        ws1.write(11, 0, 'Rubro Contable', fmt_header)
        ws1.write(11, 1, 'Monto Operativo (Bs)', fmt_header)
        ws1.write(11, 2, 'Nota de Auditoría', fmt_header)

        d = data['distribucion_mindef']
        dist_items = [
            ('Total Ingreso Planilla (amount_returned_coa)', d['total_returned_coa'], 'Base conciliada de planilla MINDEF'),
            ('(-) Capital Préstamos Regulares', d['cap_regular_bs'], 'Cuenta Capital Regular'),
            ('(-) Capital Préstamos Hipotecarios', d['cap_hipotecario_bs'], 'Cuenta Capital Hipotecario'),
            ('(-) Capital Hipotecarios Especiales', d['cap_hip_especial_bs'], 'Verificar cuenta asignada en wizard_loan'),
            ('(-) Interés Base Regular (0.7%)', d['interes_regular_bs'], 'Cuenta Interés 0.7%'),
            ('(-) Interés Préstamos Hipotecarios', d['interes_hipotecario_bs'], 'Verificar cuenta interés hipotecario'),
            ('(-) Fondo Contingencia Regular (0.04%)', d['fondo_cont_bs'], 'Cuenta Fondo Contingencia'),
            ('(-) Fondo Préstamos Hipotecarios', d['fondo_hip_bs'], 'Verificar cuenta fondo hipotecario'),
            ('(-) Interés Días Excedentes (D/E)', d['dias_excedentes_bs'], 'Cuenta Días Excedentes'),
            ('(-) Comisión COA / MINDEF', d['comision_coa_bs'], 'Comisión calculada en cuotas'),
            ('(=) Remanente / Ajuste Diferencia MINDEF', d['diferencia_ajuste_bs'], 'Monto enviado a Ajuste/Diferencia MINDEF'),
            (f"Cuotas No Descontadas en Periodo ({d['not_discounted_count']})", d['not_discounted_bs'], 'Informativo: pasaron a gestión de mora'),
        ]
        for idx, item in enumerate(dist_items, start=12):
            ws1.write(idx, 0, item[0], fmt_text)
            ws1.write(idx, 1, item[1], fmt_num_bold if idx in (12, 22) else fmt_num)
            ws1.write(idx, 2, item[2], fmt_text)

        ws1.set_column('A:A', 42)
        ws1.set_column('B:E', 22)
        ws1.set_column('F:G', 22)

        # ---------------------------------------------------------------------
        # PESTAÑA 2: EGRESOS (SOLICITUDES DE PRÉSTAMO)
        # ---------------------------------------------------------------------
        ws2 = workbook.add_worksheet('2_Egresos_Solicitudes')
        ws2.merge_range('A1:M1', f"AUDITORÍA DE EGRESOS POR SOLICITUD DE PRÉSTAMO - {data['period']}", fmt_title)
        headers_2 = [
            'Solicitud', 'Fecha Aprob.', 'Cód. Socio', 'Socio', 'Modalidad',
            'Estado Solicitud', 'Monto Préstamo (Bs)', 'Refinanc./COAA (Bs)',
            'Asiento Egreso', 'Estado Asiento', 'Monto Contable (Bs)', 'Diferencia (Bs)', 'Dictamen'
        ]
        for col, h in enumerate(headers_2):
            ws2.write(2, col, h, fmt_header)

        for r_idx, row in enumerate(data['egresos'], start=3):
            ws2.write(r_idx, 0, row['code'], fmt_center)
            ws2.write(r_idx, 1, row['date_approval'], fmt_center)
            ws2.write(r_idx, 2, row['code_contact'], fmt_center)
            ws2.write(r_idx, 3, row['partner'], fmt_text)
            ws2.write(r_idx, 4, row['modality'], fmt_text)
            ws2.write(r_idx, 5, row['state_label'], fmt_center)
            ws2.write(r_idx, 6, row['amount_op'], fmt_num)
            ws2.write(r_idx, 7, row['refinance_coaa'], fmt_num)
            ws2.write(r_idx, 8, row['move_name'], fmt_center)
            ws2.write(r_idx, 9, row['move_state'], fmt_center)
            ws2.write(r_idx, 10, row['amount_cont'], fmt_num)
            ws2.write(r_idx, 11, row['diff'], fmt_num)
            ws2.write(r_idx, 12, row['dictamen'], fmt_obs if row['is_obs'] else fmt_ok)

        ws2.set_column('A:C', 15)
        ws2.set_column('D:E', 28)
        ws2.set_column('F:L', 18)
        ws2.set_column('M:M', 34)

        # ---------------------------------------------------------------------
        # PESTAÑA 3: PLANILLA MINDEF (ASIENTOS CONSOLIDADOS)
        # ---------------------------------------------------------------------
        ws3 = workbook.add_worksheet('3_Ingresos_Planilla_MINDEF')
        ws3.merge_range('A1:I1', f"AUDITORÍA DE ASIENTOS DE PLANILLA MINDEF - {data['period']}", fmt_title)
        headers_3 = [
            'Asiento Contable', 'Fecha Asiento', 'Referencia', 'Estado Asiento',
            'Cant. Cuotas', 'Total Planilla Operativo (Bs)', 'Total Asiento Contable (Bs)',
            'Diferencia (Bs)', 'Dictamen'
        ]
        for col, h in enumerate(headers_3):
            ws3.write(2, col, h, fmt_header)

        for r_idx, row in enumerate(data['planilla_summary'], start=3):
            ws3.write(r_idx, 0, row['move_name'], fmt_center)
            ws3.write(r_idx, 1, row['move_date'], fmt_center)
            ws3.write(r_idx, 2, row['ref'], fmt_text)
            ws3.write(r_idx, 3, row['move_state'], fmt_center)
            ws3.write(r_idx, 4, row['payments_count'], fmt_center)
            ws3.write(r_idx, 5, row['amount_op'], fmt_num)
            ws3.write(r_idx, 6, row['amount_cont'], fmt_num)
            ws3.write(r_idx, 7, row['diff'], fmt_num)
            ws3.write(r_idx, 8, row['dictamen'], fmt_obs if row['is_obs'] else fmt_ok)

        ws3.set_column('A:B', 22)
        ws3.set_column('C:C', 36)
        ws3.set_column('D:H', 18)
        ws3.set_column('I:I', 38)

        # ---------------------------------------------------------------------
        # PESTAÑA 4: INGRESOS INDIVIDUALES (TRANSFERENCIAS / AMORTIZACIONES)
        # ---------------------------------------------------------------------
        ws4 = workbook.add_worksheet('4_Ingresos_Individuales')
        ws4.merge_range('A1:M1', f"AUDITORÍA DE INGRESOS INDIVIDUALES (TRANSF. / AMORT.) - {data['period']}", fmt_title)
        headers_4 = [
            'Fecha Pago', 'Solicitud', 'Cuota', 'Cód. Socio', 'Socio',
            'Modalidad (Estado)', 'Cuota Plan (Bs)', 'Monto Pagado (Bs)',
            'Asiento Contable', 'Estado Asiento', 'Monto Contable (Bs)', 'Diferencia (Bs)', 'Dictamen'
        ]
        for col, h in enumerate(headers_4):
            ws4.write(2, col, h, fmt_header)

        for r_idx, row in enumerate(data['individuales'], start=3):
            ws4.write(r_idx, 0, row['date_payment'], fmt_center)
            ws4.write(r_idx, 1, row['loan_code'], fmt_center)
            ws4.write(r_idx, 2, row['cuota'], fmt_center)
            ws4.write(r_idx, 3, row['code_contact'], fmt_center)
            ws4.write(r_idx, 4, row['partner'], fmt_text)
            ws4.write(r_idx, 5, row['state_label'], fmt_text)
            ws4.write(r_idx, 6, row['amount_plan_bs'], fmt_num)
            ws4.write(r_idx, 7, row['amount_op'], fmt_num)
            ws4.write(r_idx, 8, row['move_name'], fmt_center)
            ws4.write(r_idx, 9, row['move_state'], fmt_center)
            ws4.write(r_idx, 10, row['amount_cont'], fmt_num)
            ws4.write(r_idx, 11, row['diff'], fmt_num)
            ws4.write(r_idx, 12, row['dictamen'], fmt_obs if row['is_obs'] else fmt_ok)

        ws4.set_column('A:D', 15)
        ws4.set_column('E:F', 28)
        ws4.set_column('G:L', 17)
        ws4.set_column('M:M', 34)

        workbook.close()
        output.seek(0)

        filename = f"Auditoria_Prestamos_{self.month}_{self.year}.xlsx"
        self.write({
            'excel_file': base64.b64encode(output.read()),
            'excel_filename': filename,
        })

        return {
            'type': 'ir.actions.act_url',
            'url': f"/web/content/?model={self._name}&id={self.id}&field=excel_file&filename_field=excel_filename&download=true",
            'target': 'self',
        }