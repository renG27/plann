from odoo import models, fields, api, _
from odoo.exceptions import UserError

class ImportSalesContract(models.Model):
    _name = 'import.sales.contract'
    _description = 'Sales Contract (Import)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'contract_date desc, id desc'

    # === A. HEADER ===
    name = fields.Char('Contract No', required=True, copy=False, default='New', tracking=True)
    contract_date = fields.Date('Date', required=True, default=fields.Date.context_today, tracking=True)
    
    source_invoice_id = fields.Many2one('master.invoice', string='Source Invoice', readonly=True)
    customer_order_ref = fields.Char('Your Order No', help="Nomor PO dari Customer/Buyer")

    # === B. PARA PIHAK ===
    # SELLER = Supplier Luar
    seller_id = fields.Many2one('import.partner', string='The Seller', 
                                domain=[('type', '=', 'supplier')], required=True, tracking=True)
    seller_address = fields.Text('Seller Address')
    seller_signer = fields.Char('Seller Signatory')

    # BUYER = Kita (Importir)
    buyer_id = fields.Many2one('import.partner', string='The Buyer', 
                               domain=[('type', '=', 'importir')], required=True, tracking=True)
    buyer_address = fields.Text('Buyer Address')
    buyer_signer = fields.Char('Buyer Signatory')

    # === C. COMMODITY ===
    line_ids = fields.One2many('import.sales.contract.line', 'contract_id', string='Commodity')
    
    valuta_id = fields.Many2one('import.reference', string='Currency', 
                                domain=[('category', '=', 'valuta')], required=True)

    # Totals
    amount_fob = fields.Float('FOB Value', compute='_compute_totals', store=True)
    freight = fields.Float('Freight')
    amount_total = fields.Float('Total (CNF)', compute='_compute_totals', store=True)
    amount_text = fields.Char('Amount in Words')

    # === D. CONDITIONS ===
    tolerance_percentage = fields.Float('Tolerance (+/- %)', default=5.0)
    
    # PERBAIKAN: Gunakan Start/End Date agar cocok dengan XML View
    delivery_start_date = fields.Date('Delivery Start')
    delivery_end_date = fields.Date('Delivery End')
    
    # Computed Field untuk cetakan (Menggabungkan tanggal jadi text)
    delivery_text = fields.Char('Delivery Text', compute='_compute_delivery_text')

    partial_shipment = fields.Selection([
        ('allowed', 'Allowed'),
        ('not_allowed', 'Not Allowed')
    ], string='Partial Shipment', default='not_allowed')

    payment_terms = fields.Char('Terms of Payment', default='90 DAYS AFTER SHIPMENT DATE')
    bank_details = fields.Text('Bank Information')

    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', tracking=True)

    # === PRINTING LOGIC ===
    report_format_id = fields.Many2one('import.report.template', string='Format Cetak')

    @api.depends('line_ids.amount', 'freight')
    def _compute_totals(self):
        for rec in self:
            fob = sum(rec.line_ids.mapped('amount'))
            rec.amount_fob = fob
            rec.amount_total = fob + rec.freight
            
    @api.depends('delivery_start_date', 'delivery_end_date')
    def _compute_delivery_text(self):
        for rec in self:
            if rec.delivery_start_date and rec.delivery_end_date:
                d1 = rec.delivery_start_date.strftime('%b, %d %Y').upper()
                d2 = rec.delivery_end_date.strftime('%b, %d %Y').upper()
                rec.delivery_text = f"{d1} - {d2}"
            else:
                rec.delivery_text = ""

    @api.onchange('seller_id')
    def _onchange_seller(self):
        if self.seller_id:
            self.seller_address = self.seller_id.address or self.seller_id.name
            if self.seller_id.default_sc_format_id:
                self.report_format_id = self.seller_id.default_sc_format_id

    @api.onchange('buyer_id')
    def _onchange_buyer(self):
        if self.buyer_id:
            self.buyer_address = self.buyer_id.address or self.buyer_id.name

    def action_confirm(self):
        if self.name == 'New':
            self.name = self.env['ir.sequence'].next_by_code('import.sales.contract') or 'SC/0001'
        self.state = 'confirmed'

    def action_print_dynamic(self):
        self.ensure_one()
        if not self.report_format_id:
            raise UserError(_("Format Cetak belum dipilih! Cek Master Supplier."))
        return self.report_format_id.report_action_id.report_action(self)


class ImportSalesContractLine(models.Model):
    _name = 'import.sales.contract.line'
    _description = 'Sales Contract Commodity'

    contract_id = fields.Many2one('import.sales.contract', string='Contract', ondelete='cascade')

    product_id = fields.Many2one('import.product', string='Description', required=True)
    description_detail = fields.Text('Detail Spec', required=True)
    
    qty = fields.Float('Quantity', required=True)
    uom_id = fields.Many2one('import.reference', string='Unit', domain=[('category', '=', 'uom')])
    
    # === PERBAIKAN: Field ini WAJIB ADA karena dipanggil di XML ===
    pkg_qty = fields.Integer('Pkgs')
    pkg_type_id = fields.Many2one('import.reference', string='Pkg Type', 
                                  domain=[('category', '=', 'packaging')])
    # ==============================================================
    
    price_unit = fields.Float('Unit Price', digits=(12, 4), required=True)
    amount = fields.Float('Amount', compute='_compute_amount', store=True)

    @api.depends('qty', 'price_unit')
    def _compute_amount(self):
        for line in self:
            line.amount = line.qty * line.price_unit