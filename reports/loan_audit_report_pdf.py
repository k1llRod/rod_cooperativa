# -*- coding: utf-8 -*-
from odoo import models, api


class ReportLoanAuditPdf(models.AbstractModel):
    _name = 'report.rod_cooperativa.report_loan_audit_document'
    _description = 'Reporte PDF de Auditoría Mensual de Préstamos'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizards = self.env['loan.audit.report.wizard'].browse(docids)
        docs_data = []
        for wiz in wizards:
            docs_data.append({
                'wizard': wiz,
                'audit': wiz._get_audit_data(),
            })
        return {
            'doc_ids': docids,
            'doc_model': 'loan.audit.report.wizard',
            'docs': wizards,
            'docs_data': docs_data,
        }