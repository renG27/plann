from odoo import models, fields, api, _
from odoo.exceptions import UserError

class ImportSummaryInvoice(models.Model):
    _name = 'import.summary.invoice'
    _description = 'Import Summary Invoice (Final)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    # === HEADER ===
    name = fields.Char('Invoice No', required=True, copy=False, tracking=True,
                        help="Nomor Invoice dari Supplier (misal: MG0169)")
    date = fields.Date('Date', required=True, default=fields.Date.context_today, tracking=True)
    
    source_invoice_id = fields.Many2one('master.invoice', string='Source Invoice', readonly=True)

    # === PARTIES ===
    seller_id = fields.Many2one('import.partner', string='From (Seller)', 
                                domain=[('type', '=', 'supplier')], required=True, tracking=True)
    seller_address = fields.Text('Seller Address')
    
    buyer_id = fields.Many2one('import.partner', string='To (Buyer)', 
                               domain=[('type', '=', 'importir')], required=True, tracking=True)
    buyer_address = fields.Text('Buyer Address')
    
    # === LOGISTICS ===
    loading_port_id = fields.Many2one('import.port', string='From (Port)')
    discharge_port_id = fields.Many2one('import.port', string='To (Port)')

    # === LINES ===
    line_ids = fields.One2many('import.summary.invoice.line', 'summary_id', string='Goods Detail')
    valuta_id = fields.Many2one('import.reference', string='Currency', 
                                domain=[('category', '=', 'valuta')], required=True)

    # === TOTALS ===
    amount_fob = fields.Float('FOB Value', compute='_compute_totals', store=True)
    freight = fields.Float('Sea Freight', tracking=True)
    insurance = fields.Float('Insurance', tracking=True)
    
    include_insurance = fields.Boolean('Include Insurance', default=False, 
                                     help="Uncheck untuk mode CNF, Check untuk CIF")

    amount_total = fields.Float('Total Amount', compute='_compute_totals', store=True)

    state = fields.Selection([
        ('draft', 'Draft'),
        ('done', 'Done'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', tracking=True)

    # === PRINTING LOGIC (NEW) ===
    report_format_id = fields.Many2one('import.report.template', string='Format Cetak',
                                       help="Template PDF yang akan digunakan")

    @api.depends('line_ids.amount', 'freight', 'insurance', 'include_insurance')
    def _compute_totals(self):
        for rec in self:
            fob = sum(rec.line_ids.mapped('amount'))
            rec.amount_fob = fob
            
            total = fob + rec.freight
            if rec.include_insurance:
                total += rec.insurance
            
            rec.amount_total = total

    @api.onchange('seller_id')
    def _onchange_seller(self):
        if self.seller_id:
            self.seller_address = self.seller_id.address or self.seller_id.name
            
            # OTOMATISASI: Tarik format invoice default dari Supplier
            if self.seller_id.default_invoice_format_id:
                self.report_format_id = self.seller_id.default_invoice_format_id
            else:
                self.report_format_id = False

    @api.onchange('buyer_id')
    def _onchange_buyer(self):
        if self.buyer_id:
            self.buyer_address = self.buyer_id.address or self.buyer_id.name

    def action_confirm(self):
        self.state = 'done'

    # ROUTER PRINTING (Action Button)
    def action_print_dynamic(self):
        self.ensure_one()
        
        # Validasi
        if not self.report_format_id:
            raise UserError(_(
                "Format Cetak Invoice belum dipilih!\n\n"
                "Solusi:\n"
                "1. Cek Master Supplier, pastikan 'Default Invoice Format' sudah diset.\n"
                "2. Atau pilih manual formatnya di kolom 'Format Cetak' pada dokumen ini."
            ))

        if not self.report_format_id.report_action_id:
            raise UserError(_("Format '%s' tidak valid (Report ID kosong).") % self.report_format_id.name)
            
        # Eksekusi Print
        return self.report_format_id.report_action_id.report_action(self)


class ImportSummaryInvoiceLine(models.Model):
    _name = 'import.summary.invoice.line'
    _description = 'Summary Invoice Detail'

    summary_id = fields.Many2one('import.summary.invoice', string='Summary Invoice', ondelete='cascade')

    # === COLUMNS SESUAI CONTOH ===
    shipping_marks = fields.Char('Shipping Marks', default='N/M')
    
    product_id = fields.Many2one('import.product', string='Product', required=True)
    description_detail = fields.Text('Description of Goods', required=True, 
                                     help="Gabungan Nama Barang + HS Code")
    
    qty = fields.Float('Quantity', required=True)
    uom_id = fields.Many2one('import.reference', string='Unit', domain=[('category', '=', 'uom')])
    
    price_unit = fields.Float('Unit Price', digits=(12, 4), required=True)
    amount = fields.Float('Amount', compute='_compute_amount', store=True)

    @api.depends('qty', 'price_unit')
    def _compute_amount(self):
        for line in self:
            line.amount = line.qty * line.price_unit