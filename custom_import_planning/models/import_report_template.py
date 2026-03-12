from odoo import models, fields

class ImportReportTemplate(models.Model):
    _name = 'import.report.template'
    _description = 'Master Template Packing List'

    name = fields.Char('Nama Format', required=True, help="Contoh: Format Jepang, Format China")
    
    # Ini kuncinya: Kita pilih Action Report asli dari Odoo
    
    report_action_id = fields.Many2one('ir.actions.report', string='System Report ID', 
                                       required=True,
                                       domain=[('model', 'in', [
                                           'import.packing.list', 
                                           'import.summary.invoice',
                                           'import.purchase.order',
                                           'import.sales.contract'
                                       ])])
    
    description = fields.Text('Keterangan')

