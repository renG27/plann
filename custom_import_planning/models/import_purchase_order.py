from odoo import models, fields, api, _
from odoo.exceptions import UserError

class ImportPurchaseOrder(models.Model):
    _name = 'import.purchase.order'
    _description = 'Import Purchase Order'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    # === HEADER ===
    # Manual Input sesuai request
    name = fields.Char('PO Number', required=True, copy=False, tracking=True, 
                       help="Nomor Manual sesuai Referensi Internal (misal: WD.026/...)")
    date = fields.Date('Date', required=True, default=fields.Date.context_today, tracking=True)
    
    source_invoice_id = fields.Many2one('master.invoice', string='Source Invoice', readonly=True)

    # === PARTIES ===
    # Buyer = Kita (Importir), Supplier = Vendor Luar
    buyer_id = fields.Many2one('import.partner', string='Buyer', 
                               domain=[('type', '=', 'importir')], required=True, tracking=True)
    buyer_address = fields.Text('Buyer Address')
    
    supplier_id = fields.Many2one('import.partner', string='Supplier', 
                                  domain=[('type', '=', 'supplier')], required=True, tracking=True)
    supplier_address = fields.Text('Supplier Address')

    # === LINES ===
    line_ids = fields.One2many('import.purchase.order.line', 'order_id', string='Specification')
    valuta_id = fields.Many2one('import.reference', string='Currency', 
                                domain=[('category', '=', 'valuta')], required=True)

    # === VALUATION ===
    amount_fob = fields.Float('FOB Total', compute='_compute_totals', store=True)
    
    freight = fields.Float('Freight', tracking=True)
    insurance = fields.Float('Insurance', tracking=True)
    
    # Toggle Logic: Apakah Asuransi dihitung di Total?
    include_insurance = fields.Boolean('Include Insurance', default=True, 
                                       help="Jika dicentang, Total = CIF. Jika tidak, Total = CNF (Cost+Freight)")

    amount_total = fields.Float('Total Value', compute='_compute_totals', store=True)

    # === INSTRUCTION (TOLERANCE & DELIVERY) ===
    tolerance_qty = fields.Float('Quantity Tolerance (%)', default=5.0)
    tolerance_weight = fields.Float('Weight Tolerance (%)', default=5.0)
    delivery_instruction = fields.Char('Delivery', help="Contoh: DEC, 04 2025")
    
    special_instruction = fields.Text('Special Instruction')

    state = fields.Selection([
        ('draft', 'Draft'),
        ('sent', 'Sent'),
        ('done', 'Locked'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', tracking=True)

    report_format_id = fields.Many2one('import.report.template', string='Format Cetak',
                                       help="Template PDF yang akan digunakan")

    # --- LOGIC PINDAH KE BUYER (IMPORTIR) ---
    @api.onchange('buyer_id')
    def _onchange_buyer(self):
        if self.buyer_id:
            self.buyer_address = self.buyer_id.address or self.buyer_id.name
            
            # OTOMATISASI: Tarik format PO default dari Buyer (Kita)
            if self.buyer_id.default_po_format_id:
                self.report_format_id = self.buyer_id.default_po_format_id
            else:
                self.report_format_id = False

    # Logic Supplier hanya ambil alamat saja (Format dihapus dari sini)
    @api.onchange('supplier_id')
    def _onchange_supplier(self):
        if self.supplier_id:
            self.supplier_address = self.supplier_id.address or self.supplier_id.name

    # ROUTER PRINTING (Action Button)
    def action_print_dynamic(self):
        self.ensure_one()
        
        # Validasi
        if not self.report_format_id:
            raise UserError(_(
                "Format Cetak PO belum dipilih!\n\n"
                "Solusi:\n"
                "1. Cek Master Buyer (Importir), set 'Default PO Format'.\n"
                "2. Atau pilih manual formatnya di form ini."
            ))

        if not self.report_format_id.report_action_id:
            raise UserError(_("Format '%s' tidak valid (Report ID kosong).") % self.report_format_id.name)
            
        # Eksekusi Print
        return self.report_format_id.report_action_id.report_action(self)
    # --- LOGIC ---
    @api.depends('line_ids.amount', 'freight', 'insurance', 'include_insurance')
    def _compute_totals(self):
        for rec in self:
            fob = sum(rec.line_ids.mapped('amount'))
            rec.amount_fob = fob
            
            total = fob + rec.freight
            if rec.include_insurance:
                total += rec.insurance
            
            rec.amount_total = total

    @api.onchange('buyer_id')
    def _onchange_buyer(self):
        if self.buyer_id:
            self.buyer_address = self.buyer_id.address or self.buyer_id.name

    @api.onchange('supplier_id')
    def _onchange_supplier(self):
        if self.supplier_id:
            self.supplier_address = self.supplier_id.address or self.supplier_id.name

    def action_confirm(self):
        self.state = 'done'


class ImportPurchaseOrderLine(models.Model):
    _name = 'import.purchase.order.line'
    _description = 'PO Line Specification'

    order_id = fields.Many2one('import.purchase.order', string='Order Reference', ondelete='cascade')

    product_id = fields.Many2one('import.product', string='Product', required=True)
    description_detail = fields.Text('Specification', required=True)
    
    qty = fields.Float('Qty', required=True)
    uom_id = fields.Many2one('import.reference', string='Unit', domain=[('category', '=', 'uom')])
    
    price_unit = fields.Float('Unit Price', digits=(12, 4), required=True)
    amount = fields.Float('Amount', compute='_compute_amount', store=True)

    @api.depends('qty', 'price_unit')
    def _compute_amount(self):
        for line in self:
            line.amount = line.qty * line.price_unit