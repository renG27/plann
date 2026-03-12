from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError

class ImportPackingList(models.Model):
    _name = 'import.packing.list'
    _description = 'Import Packing List'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    # === HEADER ===
    name = fields.Char('Invoice No', required=True, copy=False, tracking=True, 
                       help="Biasanya sama dengan Nomor Invoice (misal: MG0169)")
    date = fields.Date('Date', required=True, default=fields.Date.context_today, tracking=True)
    
    source_invoice_id = fields.Many2one('master.invoice', string='Source Invoice', readonly=True)

    # === PARTIES ===
    seller_id = fields.Many2one('import.partner', string='From (Seller)', 
                                domain=[('type', '=', 'supplier')], required=True, tracking=True)
    seller_address = fields.Text('Seller Address')
    
    buyer_id = fields.Many2one('import.partner', string='To (Buyer)', 
                               domain=[('type', '=', 'importir')], required=True, tracking=True)
    buyer_address = fields.Text('Buyer Address')
    
    # === LOGISTICS INFO ===
    loading_port_id = fields.Many2one('import.port', string='From (Port of Loading)')
    discharge_port_id = fields.Many2one('import.port', string='To (Place of Delivery)')
    
    # === LINES ===
    line_ids = fields.One2many('import.packing.list.line', 'packing_id', string='Goods Detail')

    # === TOTALS (PHYSICAL) ===
    total_qty = fields.Float('Total Qty', compute='_compute_totals', store=True)
    total_pkgs = fields.Integer('Total Pkgs', compute='_compute_totals', store=True)
    total_gw = fields.Float('Total G.W. (KGM)', compute='_compute_totals', store=True)
    total_nw = fields.Float('Total N.W. (KGM)', compute='_compute_totals', store=True)
    total_meas = fields.Float('Total MEAS (CBM)', compute='_compute_totals', store=True)

    state = fields.Selection([
        ('draft', 'Draft'),
        ('done', 'Done'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', tracking=True)

    report_format_id = fields.Many2one('import.report.template', string='Format Cetak',
                                       help="Template PDF yang akan digunakan")

    @api.onchange('seller_id')
    def _onchange_seller_format(self):
        # Otomatis isi format sesuai settingan Supplier
        if self.seller_id and self.seller_id.default_packing_format_id:
            self.report_format_id = self.seller_id.default_packing_format_id
        else:
            # Jika supplier tidak punya default, kosongkan saja
            self.report_format_id = False

    def action_print_dynamic(self):
        self.ensure_one()
        
        # 1. Validasi: Apakah Format sudah dipilih?
        if not self.report_format_id:
            raise UserError(_(
                "Format Cetak belum dipilih!\n"
                "Sistem tidak bisa mencetak karena tidak ada format yang ditentukan.\n\n"
                "Solusi:\n"
                "1. Cek Master Supplier, pastikan 'Default Packing Format' sudah diset.\n"
                "2. Atau pilih manual formatnya di kolom 'Format Cetak' pada dokumen ini."
            ))

        # 2. Validasi: Apakah Template di Master Format valid?
        if not self.report_format_id.report_action_id:
            raise UserError(_(
                "Format '%s' belum dikonfigurasi dengan benar (Report Action ID kosong)."
            ) % self.report_format_id.name)
            
        # 3. EKSEKUSI PRINT
        # Langsung panggil report sesuai pilihan (Tanpa opsi fallback ke standard)
        return self.report_format_id.report_action_id.report_action(self)     
       
    @api.depends('line_ids.qty', 'line_ids.pkg_qty', 'line_ids.gw', 'line_ids.nw', 'line_ids.meas')
    def _compute_totals(self):
        for rec in self:
            rec.total_qty = sum(rec.line_ids.mapped('qty'))
            rec.total_pkgs = sum(rec.line_ids.mapped('pkg_qty'))
            rec.total_gw = sum(rec.line_ids.mapped('gw'))
            rec.total_nw = sum(rec.line_ids.mapped('nw'))
            rec.total_meas = sum(rec.line_ids.mapped('meas'))

    @api.onchange('seller_id')
    def _onchange_seller(self):
        if self.seller_id:
            self.seller_address = self.seller_id.address or self.seller_id.name

    @api.onchange('buyer_id')
    def _onchange_buyer(self):
        if self.buyer_id:
            self.buyer_address = self.buyer_id.address or self.buyer_id.name

    def action_confirm(self):
        self.state = 'done'


class ImportPackingListLine(models.Model):
    _name = 'import.packing.list.line'
    _description = 'Packing List Details'

    packing_id = fields.Many2one('import.packing.list', string='Packing List', ondelete='cascade')

    # === COLUMNS ===
    shipping_marks = fields.Char('Shipping Marks', default='N/M')
    
    product_id = fields.Many2one('import.product', string='Product', required=True)
    description_detail = fields.Text('Description of Goods', required=True, 
                                     help="Gabungan Nama Barang + HS Code")
    
    qty = fields.Float('Quantity', required=True)
    uom_id = fields.Many2one('import.reference', string='Unit', domain=[('category', '=', 'uom')])
    
    # === PHYSICAL SPECS ===
    pkg_qty = fields.Integer('Pkgs', help="Jumlah Kemasan")
    pkg_type_id = fields.Many2one('import.reference', string='Pkg Type', domain=[('category', '=', 'packaging')])
    
    gw = fields.Float('G.W. (KGM)', digits=(12, 2))
    nw = fields.Float('N.W. (KGM)', digits=(12, 2))
    meas = fields.Float('MEAS (CBM)', digits=(12, 3))