import math # [NEW] Wajib untuk fungsi ceil dan floor
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError
import logging
_logger = logging.getLogger(__name__)

class ImportRequestLS(models.Model):
    _name = 'import.request.ls'
    _description = 'Realisasi LS & Logistik Shipment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    # === HEADER LS ===
    name = fields.Char('Ref Internal', default='New', copy=False, readonly=True)
    
    # [AUTO-SYNC] Field ini akan otomatis terisi jika user mengetik di Tabel Dokumen
    ls_number = fields.Char('Nomor LS', tracking=True)
    ls_date = fields.Date('Tanggal LS', tracking=True)
    
    # Trigger onchange saat field ini diisi
    request_id = fields.Many2one('import.request', string='Ref VO', required=True, ondelete='cascade')
    
    master_invoice_id = fields.Many2one(related='request_id.master_invoice_id', string='Master Invoice', store=True, readonly=True)
    
    # [NEW] LOGIKA PARTIAL INVOICE
    invoice_scope = fields.Selection(related='master_invoice_id.invoice_scope', string='Scope Invoice', readonly=True)
    partial_invoice_id = fields.Many2one('master.invoice', string='Realisasi / Partial',
         domain="[('parent_id', '=', master_invoice_id), ('invoice_scope', 'in', ['partial', 'realization']), ('state', '=', 'posted')]",
         help="Pilih Invoice Parsial atau Realisasi yang akan dikirim.")

    partner_id = fields.Many2one(related='request_id.partner_id', string='Importir', store=True)
    supplier_id = fields.Many2one(related='request_id.supplier_id', string='Supplier', store=True)
    
    customer_id = fields.Many2one('import.partner', string='Pembeli (Customer)', 
                                  domain=[('type', '=', 'buyer')],
                                  help="Pihak pembeli lokal jika berbeda dengan Importir.")

    # === [NEW] DOKUMEN PENGANGKUTAN (B/L) ===
    bl_number = fields.Char('No. B/L', help="Nomor Bill of Lading")
    bl_date = fields.Date('Tanggal B/L')

    # === [NEW] DOKUMEN PABEAN (BC) ===
    no_aju = fields.Char('No. Aju', compute='_compute_job_info', help="Nomor Pengajuan PEB/PIB (26 digit)")
    
    nopen = fields.Char('NOPEN', compute='_compute_job_info', help="Nomor Pendaftaran (No. Pib)")
    nopen_date = fields.Date('Tanggal NOPEN', compute='_compute_job_info')

    sppb_number = fields.Char('No. SPPB', compute='_compute_job_info', help="Surat Persetujuan Pengeluaran Barang")
    sppb_date = fields.Date('Tanggal SPPB', compute='_compute_job_info')
    vo_no = fields.Char(related='request_id.vo_no', string='Nomor VO', store=True, readonly=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('in_progress', 'In Progress'),
        ('checked', 'Checked'),
        ('submission', 'Submission Surveyor'),
        ('approved', 'LS Approved'),
        ('rejected', 'Rejected'),
        ('revision', 'Revisi'),
        ('done', 'PIB Created'),
    ], string='Status LS', default='draft', tracking=True)
    
    is_extra = fields.Boolean('Status Susulan', default=False, readonly=True, copy=False)
    is_last_ls = fields.Boolean('Ini LS Terakhir?', default=False, 
                                help="Jika dicentang & Approved, sisa saldo VO akan ditutup.")

    # === PIHAK EKSEKUSI ===
    ppjk_id = fields.Many2one('import.partner', string='PPJK', domain=[('type','=','ppjk')])
    plb_owner_id = fields.Many2one('import.partner', string='Pengusaha PLB', domain=[('type','=','plb')])
    owner_id = fields.Many2one('import.partner', string='Pemilik Barang', domain=[('type','=','importir')])
    office_id = fields.Many2one('import.office', string='KPPBC Pengawas')
    
    doc_type = fields.Selection([
        ('20', 'BC 2.0 - Impor Umum'),
        ('16', 'BC 1.6 - Masuk PLB'),
        ('28', 'BC 2.8 - Keluar PLB Lokal'),
        ('33', 'BC 3.3 - Keluar PLB Ekspor'),
        ('331', 'P3BET - Konsolidasi')
    ], string='Tipe Dokumen BC', default='20')

    # === LOGISTIK (PER SHIPMENT) ===
    loading_port_id = fields.Many2one('import.port', string='Pelabuhan Muat')
    discharge_port_id = fields.Many2one('import.port', string='Pelabuhan Bongkar')
    transport_mode_id = fields.Many2one('import.reference', string='Cara Angkut', domain=[('category','=','transport')])
    vessel_name = fields.Char('Nama Sarana (Kapal/Flight)')
    voyage_no = fields.Char('No. Voyage / Flight')
    arrival_date_eta = fields.Date('Perkiraan Tiba (ETA)')

    container_qty_total = fields.Integer('Total Jumlah Kontainer (BL)', tracking=True,
                                         help="Angka ini menjadi pagar pembatas input di tab Kontainer.")
    
    # === KEUANGAN (PER SHIPMENT) ===
    valuta_id = fields.Many2one(related='request_id.valuta_id', string='Mata Uang', readonly=True)
    ndpbm = fields.Float('NDPBM (Kurs Pajak)', digits=(12, 4))
    
    fob = fields.Float( string='Total FOB', compute='_compute_totals', store=True, readonly=True, tracking=True, digits=(12, 2), help="Total Harga Barang (Sum of Subtotal)" )
    freight = fields.Float( string='Total Freight', compute='_compute_totals', store=True, readonly=True, tracking=True, digits=(12, 2), help="Total Ongkir dari semua baris barang" )
    insurance = fields.Float( string='Total Asuransi', compute='_compute_totals', store=True, readonly=True, tracking=True, digits=(12, 2), help="Total Asuransi dari semua baris barang" )
    cif = fields.Float( string='Total CIF', compute='_compute_totals', store=True, readonly=True, tracking=True, digits=(12, 2), help="FOB + Freight + Insurance" )
    # === DATA FISIK (PER SHIPMENT) ===
    package_qty = fields.Integer('Jml Kemasan (Total)')
    package_type_id = fields.Many2one('import.reference', string='Jenis Kemasan', domain=[('category','=','packaging')])

    total_netto = fields.Float('Total Netto (Kg)', compute='_compute_totals', store=True)
    total_bruto = fields.Float('Total Bruto (Kg)', compute='_compute_totals', store=True)
    total_volume = fields.Float('Total Volume (m3)', compute='_compute_totals', store=True)
    
    # === RELASI DETIL ===
    line_ids = fields.One2many('import.request.ls.line', 'ls_id', string='Barang Shipment')
    container_ids = fields.One2many('import.request.container', 'ls_id', string='Kontainer')
    ceisa_doc_ids = fields.One2many('import.request.document', 'ls_id', string='Dokumen Pelengkap')
    
    job_count = fields.Integer(compute='_compute_job_count', string='Job Count')

    commercial_invoice_no = fields.Char(string='Commercial Invoice No', readonly=True, store=True)
    commercial_invoice_date = fields.Date(string='Commercial Date', readonly=True, store=True)
    
    # === [UPDATED] REKAPITULASI PAJAK (HEADER) ===
    # Menggunakan Logic Total Sum dari Lines (Sama seperti Invoice)
    
    nilai_pabean_idr = fields.Float('Total Pabean (IDR)', compute='_compute_import_taxes_total', store=True)

    total_bm = fields.Float('Total BM', compute='_compute_import_taxes_total', store=True)
    total_bmt = fields.Float('Total BMT', compute='_compute_import_taxes_total', store=True)
    total_ppn = fields.Float('Total PPN', compute='_compute_import_taxes_total', store=True)
    total_ppnbm = fields.Float('Total PPNBM', compute='_compute_import_taxes_total', store=True)
    total_pph = fields.Float('Total PPh', compute='_compute_import_taxes_total', store=True)
    
    total_pajak = fields.Float('Total Pungutan', compute='_compute_import_taxes_total', store=True)

    @api.depends('cif', 'ndpbm', 'line_ids.nilai_bm', 'line_ids.nilai_bmt', 'line_ids.nilai_ppn', 
                 'line_ids.nilai_ppnbm', 'line_ids.nilai_pph')
    def _compute_import_taxes_total(self):
        """
        [FIX] Menyamakan Logic Header dengan Master Invoice.
        1. Sum dulu nilai murni dari semua line.
        2. Baru lakukan CEILING (Pembulatan Ribuan) pada Total Akhir BM & BMT.
        """
        for rec in self:
            # 1. Hitung Total Pabean Header
            base_cif = rec.cif or (rec.fob + rec.freight + rec.insurance)
            rec.nilai_pabean_idr = base_cif * rec.ndpbm

            # 2. Ambil Total Mentah (Exact) dari Lines
            raw_total_bm = sum(rec.line_ids.mapped('nilai_bm'))
            raw_total_bmt = sum(rec.line_ids.mapped('nilai_bmt'))

            # 3. Terapkan Rumus Ceiling di Header (Total / 1000 -> Ceil -> * 1000)
            rec.total_bm = math.ceil(raw_total_bm / 1000.0) * 1000.0
            rec.total_bmt = math.ceil(raw_total_bmt / 1000.0) * 1000.0

            # 4. Sum Pajak Lainnya (Biasanya Floor, sudah dilakukan di Line)
            rec.total_ppn = sum(rec.line_ids.mapped('nilai_ppn'))
            rec.total_ppnbm = sum(rec.line_ids.mapped('nilai_ppnbm'))
            rec.total_pph = sum(rec.line_ids.mapped('nilai_pph'))
            
            # 5. Grand Total Pungutan
            rec.total_pajak = (
                rec.total_bm + rec.total_bmt + 
                rec.total_ppn + rec.total_ppnbm + rec.total_pph
            )

    def _compute_job_info(self):
        for rec in self:
            # 1. Cari Job yang LS-nya adalah record ini
            # Ambil job yang aktif (tidak cancel) dan terbaru
            job = self.env['import.job'].search([
                ('ls_id', '=', rec.id), 
                ('state', '!=', 'cancel')
            ], limit=1, order='id desc')

            if job:
                # 2. Jika ketemu, ambil datanya
                rec.no_aju = job.aju_number
                rec.nopen = job.nopen
                rec.nopen_date = job.nopen_date
                rec.sppb_number = job.sppb_no  # Mapping: sppb_no -> sppb_number
                rec.sppb_date = job.sppb_date
            else:
                # 3. Jika belum ada Job, kosongkan
                rec.no_aju = False
                rec.nopen = False
                rec.nopen_date = False
                rec.sppb_number = False
                rec.sppb_date = False

    # Pastikan decorator @api.depends memantau SEMUA field yang relevan
    @api.depends('line_ids.price_subtotal','line_ids.freight_amount','line_ids.insurance_amount', 'line_ids.netto', 'line_ids.bruto', 'line_ids.volume')
    def _compute_totals(self):
        for rec in self:
            # FOB = Total Harga Barang (Subtotal)
            rec.fob = sum(rec.line_ids.mapped('price_subtotal'))
            
            # Freight = Total Freight semua barang
            rec.freight = sum(rec.line_ids.mapped('freight_amount'))
            
            # Insurance = Total Asuransi semua barang
            rec.insurance = sum(rec.line_ids.mapped('insurance_amount'))
            
            # CIF = FOB + Freight + Insurance (Rumus Mutlak)
            rec.cif = rec.fob + rec.freight + rec.insurance
            
            # 2. Hitung Fisik (Netto, Bruto, Volume)
            rec.total_netto = sum(rec.line_ids.mapped('netto'))
            rec.total_bruto = sum(rec.line_ids.mapped('bruto'))
            rec.total_volume = sum(rec.line_ids.mapped('volume'))

    def _update_document_line(self, keyword, doc_no, doc_date):
        for doc in self.ceisa_doc_ids:
            if doc.type_id and keyword in doc.type_id.name.upper():
                # Hanya update jika kosong (agar tidak menimpa manual user)
                # atau paksa update (tergantung preferensi Anda)
                doc.doc_no = doc_no
                doc.doc_date = doc_date

    # [NEW] VALIDASI 1: MENCEGAH LEBIH (OVER INPUT)
    @api.constrains('container_qty_total', 'container_ids')
    def _check_container_limit(self):
        for rec in self:
            if rec.container_qty_total > 0:
                current_count = len(rec.container_ids)
                if current_count > rec.container_qty_total:
                    raise ValidationError(f"OVER LIMIT!\n"
                                          f"Total di Header diset: {rec.container_qty_total} Kontainer.\n"
                                          f"Data yang Anda input: {current_count} baris.\n\n"
                                          "Mohon hapus kelebihan baris atau revisi angka di Header.")
                
    # =========================================================
    #  [NEW] AUTO-SYNC DOKUMEN -> HEADER (REALTIME)
    # =========================================================
    @api.onchange('ceisa_doc_ids')
    def _onchange_ceisa_doc_ids(self):
        """
        Logika Cerdas: 
        Saat user mengetik No/Tgl Dokumen di baris 'Laporan Surveyor',
        sistem langsung mencopy data tersebut ke Header LS.
        """
        ls_found = False
        bl_found = False

        for doc in self.ceisa_doc_ids:
            if doc.type_id and doc.type_id.name:
                name = doc.type_id.name.upper()
                
                # 1. Cek Dokumen LS (Jika belum ketemu sebelumnya)
                if not ls_found and ('LS' in name or 'SURVEYOR' in name or 'LAPORAN' in name):
                    if doc.doc_no:
                        self.ls_number = doc.doc_no
                    if doc.doc_date:
                        self.ls_date = doc.doc_date
                    ls_found = True # Tandai sudah ketemu

                # 2. Cek Dokumen B/L (Jika belum ketemu sebelumnya)
                # Keyword: BILL OF LADING, B/L, atau BL
                if not bl_found and ('BILL OF LADING' in name or 'B/L' in name or 'BL' in name):
                    if doc.doc_no:
                        self.bl_number = doc.doc_no
                    if doc.doc_date:
                        self.bl_date = doc.doc_date
                    bl_found = True # Tandai sudah ketemu
            
            # Jika keduanya sudah ketemu, hentikan loop agar hemat resource
            if ls_found and bl_found:
                break

    # =========================================================
    #  HELPER FUNCTION: TARIK DATA DARI VO (Reusable)
    #  [UPDATED] Support Partial Invoice Selection & Copy Tariff
    # =========================================================
    def _get_data_from_vo(self, vo, specific_invoice=False):
        vals = {}
        if not vo:
            return vals

        # -------------------------------------------------------------
        # A. TENTUKAN SUMBER DATA (INVOICE)
        # -------------------------------------------------------------
        # Prioritas: Invoice Spesifik (Partial/Realisasi) -> Master Invoice
        inv = specific_invoice or vo.master_invoice_id
        if not inv:
            return vals

        # -------------------------------------------------------------
        # B. HEADER COPY (LOGISTIK & KEUANGAN)
        # -------------------------------------------------------------
        vals['owner_id'] = inv.owner_id.id
        vals['customer_id'] = inv.customer_id.id
        vals['office_id'] = inv.office_id.id
        
        # [COPY] Pelabuhan & Kurs
        vals['loading_port_id'] = inv.loading_port_id.id
        vals['discharge_port_id'] = inv.discharge_port_id.id
        vals['valuta_id'] = inv.valuta_id.id
        vals['ndpbm'] = inv.ndpbm # Copy Kurs Pajak persis dari Invoice
        
        # [COPY] Fisik Global
        vals['package_qty'] = inv.package_qty
        vals['package_type_id'] = inv.package_type_id.id

        # [NEW] COPY JUMLAH KONTAINER (WAJIB SAMA PERSIS)
        # Mapping: Invoice(container_qty) -> LS(container_qty_total)
        vals['container_qty_total'] = inv.container_qty 

        # [NEW] LOGIKA 'LAST LS' OTOMATIS
        # Jika Invoice tipe 'Realisasi' (Full) -> Maka ini LS Terakhir
        if inv.invoice_scope == 'realization':
            vals['is_last_ls'] = True
        # Jika Invoice tipe 'Partial' -> Default False (User centang manual jika sisa habis)
        elif inv.invoice_scope == 'partial':
            vals['is_last_ls'] = False
        # Fallback (Legacy Logic)
        elif vo.shipment_type == 'full':
            vals['is_last_ls'] = True
        else:
            vals['is_last_ls'] = False

        # -------------------------------------------------------------
        # C. DOKUMEN (DIGITAL PHOTOCOPY)
        # -------------------------------------------------------------
        doc_lines = []
        existing_type_ids = [] 
        
        # Loop semua dokumen di VO
        for doc in vo.doc_ids:
            # Hanya copy jika ada filenya (Attachment)
            if doc.file_upload: 
                doc_lines.append((0, 0, {
                    'type_id': doc.type_id.id,
                    'doc_no': doc.doc_no,
                    'doc_date': doc.doc_date,
                    
                    # [CRUCIAL] COPY BINARY FILE
                    'file_upload': doc.file_upload,
                    'file_name': doc.file_name,
                    
                    'send_to_pib': True # Default kirim ke PIB
                }))
                existing_type_ids.append(doc.type_id.id)
        
        # Tambahkan Template Wajib LS (jika belum ada dari VO)
        ls_template_docs = self.env['import.reference'].search([
            ('category', '=', 'doc_type'),
            ('required_stage', 'in', ['submit_ls', 'confirm_ls']) 
        ])
        for ldoc in ls_template_docs:
            if ldoc.id not in existing_type_ids:
                doc_lines.append((0, 0, {
                    'type_id': ldoc.id,
                    'send_to_pib': ldoc.is_pib_default 
                }))
        
        vals['ceisa_doc_ids'] = doc_lines

        # -------------------------------------------------------------
        # D. BARANG & TARIF (LINE MIRRORING)
        # -------------------------------------------------------------
        lines = []

        # Loop barang dari Invoice yang dipilih (Partial/Realisasi)
        for inv_line in inv.line_ids:
            # Cari pasangan baris di VO (untuk ambil konversi)
            # Note: Kita match by Product ID
            matching_vo_lines = vo.line_ids.filtered(lambda l: l.product_id.id == inv_line.product_id.id)
            
            # Jika barang invoice tidak ada di VO (aneh), skip
            conversion_val = 1.0
            vo_line_id = False
            
            if matching_vo_lines:
                vo_line_ref = matching_vo_lines[0]
                conversion_val = vo_line_ref.conversion_value or 1.0
                vo_line_id = vo_line_ref.id
            
            # Hitung Qty Ceisa (LS) berdasarkan Qty Invoice * Faktor Konversi VO
            qty_ceisa = inv_line.qty_invoice * conversion_val
            
            lines.append((0, 0, {
                'request_line_id': vo_line_id, 
                
                # Identitas
                'qty_invoice': inv_line.qty_invoice,
                'qty_realization': qty_ceisa, 
                
                'origin_country_id': inv_line.country_code_id.id,
                'brand': inv_line.brand,
                'type_detail': inv_line.type_detail,
                'size_detail': inv_line.size_detail,
                'condition': inv_line.condition,
                'spec_other': inv_line.spec_other,
                
                # Keuangan (Copy dari Invoice)
                'price_unit': inv_line.price_unit,
                'freight_amount': inv_line.freight_amount, 
                'insurance_amount': inv_line.insurance_amount,
                'cif_amount': inv_line.cif_amount,
                
                # [NEW] COPY TARIF PAJAK PER BARIS
                'tarif_bm': inv_line.tarif_bm,
                'tarif_bmt': inv_line.tarif_bmt,
                'tarif_ppn': inv_line.tarif_ppn,
                'tarif_ppnbm': inv_line.tarif_ppnbm,
                'tarif_pph': inv_line.tarif_pph,
                
                # Fisik
                'netto': inv_line.netto,
                'bruto': inv_line.bruto,
                'volume': inv_line.volume,
                'package_qty': inv_line.package_qty,
                'package_id': inv_line.package_type_id.id
            }))
        
        vals['line_ids'] = lines
        return vals
    # =========================================================
    #  A. LOGIC SAAT MEMBUKA FORM (DEFAULT GET)
    # =========================================================
    @api.model
    def default_get(self, fields_list):
        res = super(ImportRequestLS, self).default_get(fields_list)
        request_id = self.env.context.get('default_request_id')
        if request_id:
            vo = self.env['import.request'].browse(request_id)
            # Default awal: Ambil dari Master.
            # Jika user nanti pilih Partial, data akan direplace via onchange.
            data = self._get_data_from_vo(vo)
            for k, v in data.items():
                if k in fields_list or k in ['line_ids', 'ceisa_doc_ids']: 
                    res[k] = v
        return res

    # =========================================================
    #  B. LOGIC SAAT USER GANTI VO DI FORM (ONCHANGE)
    # =========================================================
    @api.onchange('request_id')
    def _onchange_request_id(self):
        if not self.request_id:
            return
        
        # Reset Partial Invoice jika ganti VO
        self.partial_invoice_id = False
        self.commercial_invoice_no = False
        self.commercial_invoice_date = False
        
        # [UPDATED START] LOGIC AUTO-SELECT REALIASASI INVOICE
        # Jika Master Invoice tipe 'One-Time', otomatis cari anak tunggalnya (Realisasi)
        master_inv = self.request_id.master_invoice_id
        if master_inv and master_inv.invoice_scope == 'one_time':
            # Cari anak (Realisasi/Partial) yang parent-nya adalah Master Invoice ini
            child = self.env['master.invoice'].search([
                ('parent_id', '=', master_inv.id),
                ('invoice_scope', 'in', ['partial', 'realization']), # Updated: Support scope baru
                ('state', '=', 'posted') # Hanya ambil yang sudah Posted agar aman
            ], limit=1, order='id desc') 
            
            if child:
                # 1. Set Partial Invoice ID secara otomatis
                self.partial_invoice_id = child.id
                
                # 2. Trigger Logic Tarik Data Anak
                # Kita panggil method onchange partial invoice agar data barang ketarik dari anak
                self._onchange_partial_invoice_id()
                
                # Return disini agar tidak tertimpa logic standard/default di bawah
                return
            else:
                # Jika belum ada Realisasi, ambil dari Master (Fallback)
                # Karena One-Time, Master = Commercial (biasanya)
                self.commercial_invoice_no = master_inv.name
                self.commercial_invoice_date = master_inv.doc_date
                self.customer_id = data.get('customer_id')
        # [UPDATED END]

        # Tarik data default (Master) - Fallback jika bukan One-Time / Belum ada Realisasi
        data = self._get_data_from_vo(self.request_id)
        
        self._apply_data_from_vo(data)
        
    # [NEW] ONCHANGE PARTIAL INVOICE
    @api.onchange('partial_invoice_id')
    def _onchange_partial_invoice_id(self):
        if not self.request_id:
            return
        
        if self.partial_invoice_id:
            # 1. Tarik Data dari Partial Invoice
            data = self._get_data_from_vo(self.request_id, specific_invoice=self.partial_invoice_id)
            
            # 2. [NEW] Isi Nomor Commercial Invoice DULU
            self.commercial_invoice_no = self.partial_invoice_id.name
            self.commercial_invoice_date = self.partial_invoice_id.doc_date
            self.customer_id = data.get('customer_id')
            # 3. [CORRECTED] Baru update baris dokumen setelah data di atas terisi
            self._update_document_line('COMMERCIAL', self.commercial_invoice_no, self.commercial_invoice_date)

            # 4. Replace Line Items
            if 'line_ids' in data:
                self.line_ids = [(5, 0, 0)] + data['line_ids']
            
            # 5. Update Header lainnya
            self.freight = data.get('freight', 0)
            self.insurance = data.get('insurance', 0)
            self.cif = data.get('cif', 0)
            self.valuta_id = data.get('valuta_id')
            self.ndpbm = data.get('ndpbm', 1.0)
            self.package_qty = data.get('package_qty', 0)
            self.package_type_id = data.get('package_type_id', False)

            self.container_qty_total = data.get('container_qty_total', 0)
            self.is_last_ls = data.get('is_last_ls', False)

        else:
            # Jika dihapus, kosongkan
            self.commercial_invoice_no = False
            self.commercial_invoice_date = False
            self.container_qty_total = 0
            
            # Reset Baris Dokumen juga (opsional, biar bersih)
            self._update_document_line('COMMERCIAL', False, False)

            # Balikkan ke data Master (Default Sisa VO)
            if self.invoice_scope == 'master':
                data = self._get_data_from_vo(self.request_id)
                if 'line_ids' in data:
                     self.line_ids = [(5, 0, 0)] + data['line_ids']

    def _apply_data_from_vo(self, data):
        """ Helper untuk assign data ke field self """
        self.owner_id = data.get('owner_id')
        self.customer_id = data.get('customer_id')
        self.office_id = data.get('office_id')
        self.loading_port_id = data.get('loading_port_id')
        self.discharge_port_id = data.get('discharge_port_id')
        self.freight = data.get('freight')
        self.insurance = data.get('insurance')
        self.cif = data.get('cif')
        self.ndpbm = data.get('ndpbm')
        self.package_qty = data.get('package_qty')
        self.package_type_id = data.get('package_type_id')
        self.is_last_ls = data.get('is_last_ls')
        self.container_qty_total = data.get('container_qty_total')
        if 'ceisa_doc_ids' in data:
            self.ceisa_doc_ids = [(5, 0, 0)] + data['ceisa_doc_ids']
        if 'line_ids' in data:
            self.line_ids = [(5, 0, 0)] + data['line_ids']

    # =========================================================
    #  C. LOGIC SAAT SIMPAN (CREATE)
    # =========================================================
    @api.model
    def create(self, vals):
        request_id = vals.get('request_id') or self.env.context.get('default_request_id')
        
        # [NEW] Handle Partial Invoice selection in Create
        partial_inv_id = vals.get('partial_invoice_id')
        specific_invoice = False
        if partial_inv_id:
            specific_invoice = self.env['master.invoice'].browse(partial_inv_id)

        needs_repair = False
        if 'line_ids' in vals and request_id:
            for cmd in vals['line_ids']:
                if len(cmd) == 3 and cmd[0] == 0:
                    line_data = cmd[2]
                    if not line_data.get('request_line_id'):
                        needs_repair = True
                        break
        
        if (request_id and ('line_ids' not in vals or needs_repair)):
            vo = self.env['import.request'].browse(request_id)
            data = self._get_data_from_vo(vo, specific_invoice=specific_invoice)
            
            vals['line_ids'] = data.get('line_ids', [])
            
            header_fields = ['owner_id','customer_id', 'office_id', 'loading_port_id', 'discharge_port_id',
                             'freight', 'insurance', 'cif', 'ndpbm', 'package_qty', 'package_type_id', 'is_last_ls']
            for field in header_fields:
                if field not in vals and field in data:
                    vals[field] = data[field]
            
            if 'ceisa_doc_ids' not in vals:
                vals['ceisa_doc_ids'] = data.get('ceisa_doc_ids', [])

        if vals.get('name', 'New') == 'New':
            if request_id:
                vo = self.env['import.request'].browse(request_id)
                last_ls = self.search([
                    ('request_id', '=', request_id),
                    ('name', 'like', f"{vo.name}-%") 
                ], order='name desc', limit=1)
                
                if last_ls:
                    try:
                        last_number = int(last_ls.name.split('-')[-1])
                        seq_number = last_number + 1
                    except ValueError:
                        seq_number = 1
                else:
                    seq_number = 1
                vals['name'] = f"{vo.name}-{seq_number:02d}"
            else:
                vals['name'] = self.env['ir.sequence'].next_by_code('import.request.ls') or 'New'

        res = super(ImportRequestLS, self).create(vals)
        res._generate_mandatory_documents()
        return res

    # =========================================================
    #  SMART BUTTONS ACTIONS
    # =========================================================
    def _compute_job_count(self):
        for rec in self:
            rec.job_count = self.env['import.job'].search_count([('ls_id', '=', rec.id)])

    def action_view_job(self):
        self.ensure_one()
        return {
            'name': 'Job Orders',
            'type': 'ir.actions.act_window',
            'res_model': 'import.job',
            'view_mode': 'tree,form',
            'domain': [('ls_id', '=', self.id)],
            'context': {'default_ls_id': self.id},
        }

    def action_view_vo(self):
        self.ensure_one()
        return {
            'name': 'Import Request (VO)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request',
            'view_mode': 'form',
            'res_id': self.request_id.id,
        }

    def action_view_invoice(self):
        self.ensure_one()
        if not self.master_invoice_id:
            return
        
        # [UPDATED] Redirect ke Partial Invoice jika ada, kalau tidak ke Master
        target_id = self.partial_invoice_id.id if self.partial_invoice_id else self.master_invoice_id.id
        
        return {
            'name': 'Commercial Invoice',
            'type': 'ir.actions.act_window',
            'res_model': 'master.invoice',
            'view_mode': 'form',
            'res_id': target_id,
        }
    

            
    def _generate_mandatory_documents(self):
        doc_types = self.env['import.reference'].search([
            ('category', '=', 'doc_type'),
            ('required_stage', 'in', ['submit_ls', 'confirm_ls']) 
        ])
        for doc_type in doc_types:
            existing = self.ceisa_doc_ids.filtered(lambda d: d.type_id == doc_type)
            if not existing:
                self.env['import.request.document'].create({
                    'ls_id': self.id,
                    'type_id': doc_type.id,
                    'send_to_pib': doc_type.is_pib_default
                })

    def check_document_completeness(self, target_stage):
        missing_docs = []
        for doc in self.ceisa_doc_ids:
            if doc.type_id.required_stage == target_stage and not doc.file_upload:
                missing_docs.append(doc.type_id.name)
        if missing_docs:
            raise ValidationError(f"Dokumen berikut WAJIB diupload untuk tahap ini:\n- " + "\n- ".join(missing_docs))
    
    def action_submit(self):
        if self.container_qty_total > 0:
            current_count = len(self.container_ids)
            if current_count < self.container_qty_total:
                raise UserError(f"DATA KONTAINER BELUM LENGKAP!\n"
                                f"Target Header: {self.container_qty_total}\n"
                                f"Terisi: {current_count}\n"
                                f"Kurang: {self.container_qty_total - current_count}")
        if not self.line_ids:
            raise ValidationError("Mohon isi detail barang terlebih dahulu.")
        
        # [NEW] Validasi Wajib Pilih Partial Invoice
        if self.invoice_scope == 'master' and not self.partial_invoice_id:
             raise UserError("Master Invoice ini menggunakan mode 'Partial'.\nAnda WAJIB memilih dokumen 'Partial Invoice' sebelum melakukan Submit.")

        self.check_document_completeness('submit_ls')
        self.state = 'submitted'
    
    def action_start_review(self):
        self.state = 'in_progress'

    def action_ask_revision(self):
        self.state = 'revision'

    def action_validate_internal(self):
        self.state = 'checked'

    def action_submit_surveyor(self):
        self.state = 'submission'

    def action_approve(self):
        # 1. Cek Kelengkapan Dokumen Wajib
        self.check_document_completeness('confirm_ls')
        
        # 2. [UPDATED] Validasi Wajib Pilih Partial/Realisasi Invoice
        # Berlaku untuk 'Master' (Partial biasa) DAN 'One-Time' (Realisasi)
        if self.invoice_scope in ['master', 'one_time'] and not self.partial_invoice_id:
             msg = "Dokumen ini mewajibkan 'Partial/Realisasi Invoice'.\n"
             if self.invoice_scope == 'one_time':
                 msg += "Untuk tipe One-Time, mohon buat 'Realisasi Invoice' dulu di menu Commercial Invoice, lalu pilih di sini."
             else:
                 msg += "Mohon pilih Partial Invoice sebelum Approve."
             raise UserError(msg)

        # 3. Cari Nomor LS dari Dokumen yang Diupload
        candidates = self.ceisa_doc_ids.filtered(lambda d: d.doc_no and d.type_id.required_stage == 'confirm_ls')
        target_doc = False
        for doc in candidates:
            doc_name = doc.type_id.name.upper()
            if 'LS' in doc_name or 'SURVEYOR' in doc_name:
                target_doc = doc
                break
        
        if not target_doc and candidates:
            target_doc = candidates[0]
            
        if target_doc:
            self.ls_number = target_doc.doc_no
            self.ls_date = target_doc.doc_date or fields.Date.today()
            
        if not self.ls_number:
             raise ValidationError("Gagal Approve! Mohon isi 'Nomor Dokumen' pada tabel dokumen pendukung.")
        
        # 4. Ubah Status Jadi Approved
        self.state = 'approved'
        
        # 5. Generate Dokumen Persiapan Job Order (Post-LS)
        job_docs = self.env['import.reference'].search([
            ('category', '=', 'doc_type'), 
            ('required_stage', '=', 'generate_job')
        ])
        existing_ids = self.ceisa_doc_ids.mapped('type_id.id')
        for jdoc in job_docs:
            if jdoc.id not in existing_ids:
                self.env['import.request.document'].create({
                    'ls_id': self.id,
                    'type_id': jdoc.id,
                    'doc_no': False,
                    'doc_date': False,
                    'send_to_pib': jdoc.is_pib_default 
                })

        # 6. [NEW] Auto-Close VO jika ini LS Terakhir
        if self.is_last_ls and self.request_id:
            # Cek status VO saat ini, jika belum Done, kita paksa Done
            if self.request_id.state != 'done':
                self.request_id.write({'state': 'done'})
                
                # Catat di Log History VO
                self.request_id._log_history(
                    'close', 
                    f"VO Ditutup Otomatis (Auto-Close) karena LS Final '{self.name}' telah disetujui."
                )

    def action_reject(self):
        self.state = 'rejected'
    
    def action_resetapp(self):
        self.state = 'approved'

    def action_reset_draft(self):
        if self.state in ['approved', 'done']:
            raise UserError("Tidak bisa Reset to Draft karena dokumen sudah Final/Selesai.")
        if self.job_count > 0:
            raise UserError(f"Gagal Reset! Sudah ada {self.job_count} Job Order terkait. Mohon batalkan dulu.")
        self.state = 'draft'

    def action_generate_job(self):
        self.ensure_one()
        self.check_document_completeness('generate_job')
        
        # 1. Validasi Keras Sebelum Transfer
        errors = []
        total_netto_ls = sum(self.line_ids.mapped('netto'))
        
        if total_netto_ls <= 0: 
            errors.append("- Total Netto (Kg) belum terisi.")
        if not self.office_id: 
            errors.append("- KPPBC Pengawas wajib dipilih.")
            
        # [NEW] Validasi Legalitas Wajib (PIB)
        if not self.bl_number:
            errors.append("- Nomor B/L (Bill of Lading) wajib diisi untuk pembuatan Job Order.")
            
        if errors: 
            raise ValidationError("DATA BELUM LENGKAP!\n" + "\n".join(errors))

        # 2. Mapping Header (Lengkap: Legalitas + Fisik + Relasi)
        job_vals = {
            'state': 'draft', 
            
            # --- Relasi (Traceability) ---
            'ls_id': self.id, 
            'commercial_invoice_id': self.partial_invoice_id.id if self.partial_invoice_id else self.master_invoice_id.id,
            
            # --- Parties ---
            'importir_id': self.partner_id.id, 
            'supplier_id': self.supplier_id.id,
            'ppjk_id': self.ppjk_id.id, 
            'plb_owner_id': self.plb_owner_id.id, 
            'owner_id': self.owner_id.id,
            'customer_id' : self.customer_id.id,         
            
            # --- Customs & Office ---
            'doc_type': self.doc_type, 
            'office_id': self.office_id.id,
            
            # --- Logistics (Lengkap dengan B/L) ---
            'loading_port_id': self.loading_port_id.id, 
            'discharge_port_id': self.discharge_port_id.id,
            'transport_mode_id': self.transport_mode_id.id, 
            'vessel_name': self.vessel_name,
            'voyage_no': self.voyage_no, 
            'arrival_date_eta': self.arrival_date_eta,
            
            # [FIX] Transfer Data B/L ke Header Job
            'bl_number': self.bl_number,
            'bl_date': self.bl_date,
            'container_qty_total': len(self.container_ids),
            
            # [FIX] Transfer Snapshot Invoice
            'commercial_invoice_number': self.commercial_invoice_no,
            'commercial_invoice_date': self.commercial_invoice_date,
            
            # --- Valuation ---
            'valuta_id': self.valuta_id.id, 
            'ndpbm': self.ndpbm,
            'cif': self.cif, 
            'freight': self.freight, 
            'insurance': self.insurance,

            # --- Totals ---
            'package_qty': self.package_qty, 
            'package_type_id': self.package_type_id.id,
            'bruto_total': self.total_bruto, 
            'netto_total': total_netto_ls,
            'volume_total': self.total_volume, # [FIX] Transfer Total Volume
        }
        
        new_job = self.env['import.job'].create(job_vals)
        
        # 3. Mapping Lines (Detail Spesifikasi Lengkap)
        for line in self.line_ids:
            line_vals = {
                'job_id': new_job.id, 
                
                # --- Identification ---
                'product_id': line.product_id.id,
                'description': line.description, 
                'hs_code': line.hs_code, 
                
                # --- [FIX] DETAIL SPESIFIKASI (Wajib untuk Bea Cukai) ---
                'brand': line.brand,
                'condition': line.condition,     # Baru/Bekas
                'type_detail': line.type_detail, # Tipe
                'size_detail': line.size_detail, # Ukuran
                'spec_other': line.spec_other,   # Spek Lain
                'country_of_origin': line.origin_country_id.id, # Negara Asal
                
                # --- Quantities & Conversion ---
                'conversion_id': line.conversion_id.id, # Rumus Konversi
                
                'qty': line.qty_realization, # Qty Fisik (Gudang/BC)
                'uom_id': line.uom_id.id, 
                
                'qty_invoice': line.qty_invoice, # Qty Beli
                'uom_invoice_id': line.uom_invoice_id.id, 
                
                # --- Value & Physical ---
                'price_unit' : line.price_unit,
                
                # [NEW] MAPPING KEUANGAN (PENTING!)
                # Agar nilai Freight & Insurance mengalir ke Job
                'freight_amount': line.freight_amount,
                'insurance_amount': line.insurance_amount,
                
                # [UPDATED] COPY TARIF DARI LS KE JOB (CRUCIAL!)
                'tarif_bm': line.tarif_bm,
                'tarif_bmt': line.tarif_bmt,
                'tarif_ppn': line.tarif_ppn,
                'tarif_ppnbm': line.tarif_ppnbm,
                'tarif_pph': line.tarif_pph,
                
                'netto': line.netto, 
                'bruto': line.bruto, 
                'volume': line.volume,
                
                # --- Packaging ---
                'packaging_qty': line.package_qty, 
                'packaging_id': line.package_id.id,
                
                # --- Link Back (Traceability per Baris) ---
                'ls_line_id': line.id, 
            }
            self.env['import.job.line'].create(line_vals)

        # 4. Mapping Container (Updated)
        for cont in self.container_ids:
            self.env['import.job.container'].create({
                'job_id': new_job.id, 
                
                # [NEW] PENTING: Copy urutan agar konsisten dengan dokumen asal
                'sequence': cont.sequence,
                
                'container_no': cont.container_no, 
                'seal_no': cont.seal_no,
                'size_id': cont.size_id.id, 
                
                # Tipe FCL/LCL
                'type_id': cont.type_id.id,
                
                # [NEW] Jenis Fisik (General/Reefer/Open Top)
                'kind_id': cont.kind_id.id, 
            })

        # 5. Mapping Document (File Attachment)
        for doc in self.ceisa_doc_ids.filtered(lambda x: x.send_to_pib and x.file_upload):
            self.env['import.job.document'].create({
                'job_id': new_job.id, 
                'type_id': doc.type_id.id, 
                'doc_no': doc.doc_no,
                'doc_date': doc.doc_date, 
                'file_upload': doc.file_upload, 
                'file_name': doc.file_name,
            })
            
        # 6. Finalisasi
        self.write({'state': 'done'})
        
        return {
            'name': 'Job Order (PIB)', 
            'type': 'ir.actions.act_window', 
            'res_model': 'import.job', 
            'view_mode': 'form', 
            'res_id': new_job.id, 
            'target': 'current',
        }
    
    # 1. JALUR OTOMATIS
    def action_kurs_auto(self):
        self.ensure_one()
        if not self.valuta_id:
            raise UserError("Pilih Mata Uang (Valuta) terlebih dahulu.")
        
        # Panggil Helper di Model Sebelah
        result = self.env['import.kurs.kemenkeu'].get_or_create_automatic(
            target_date=fields.Date.context_today(self), # Pakai tanggal hari ini/aju
            valuta_id=self.valuta_id.id
        )

        if result['status'] == 'error':
            raise UserError(f"GAGAL OTOMATIS!\n{result['msg']}\n\nSilakan gunakan tombol 'Input Manual'.")
        
        # Sukses: Update & Notif
        self.ndpbm = result['rate']
        
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'SUKSES (Auto-Fetch)',
                'message': f"Kurs {self.valuta_id.name}: {result['rate']:,.2f}\nSumber: {result['source']}",
                'type': 'success',
                'sticky': False, # Bisa auto-close karena sukses standar
                'next': {'type': 'ir.actions.client', 'tag': 'reload'}
            }
        }

    # 2. JALUR MANUAL (WIZARD)
    def action_kurs_manual(self):
        self.ensure_one()
        if not self.valuta_id:
            raise UserError("Pilih Mata Uang dulu.")
            
        return {
            'name': 'Input Kurs Manual / Simulasi',
            'type': 'ir.actions.act_window',
            'res_model': 'import.kurs.manual.wizard',
            'view_mode': 'form',
            'target': 'new', # Pop-up
            'context': {
                'active_model': self._name,
                'active_id': self.id,
                'default_valuta_id': self.valuta_id.id,
                'default_rate_date': fields.Date.context_today(self),
            }
        }
    
class ImportRequestLSLine(models.Model):
    _name = 'import.request.ls.line'
    _description = 'Detail Barang LS'
    # [PENTING 1] Inherit Mixin agar punya field sequence & logika 1,2,3
    _inherit = ['import.sequence.mixin'] 
    
    # [PENTING 2] Urutkan data berdasarkan sequence saat diambil dari DB
    _order = 'sequence, id'
    

    ls_id = fields.Many2one('import.request.ls', string='LS Ref', required=True, ondelete='cascade')
    request_line_id = fields.Many2one('import.request.line', string='Ref Barang VO', required=True)

    # === IDENTITAS ===
    product_id = fields.Many2one(related='request_line_id.product_id', store=True)
    product_display_name = fields.Char(
        related='product_id.display_name', 
        string='Nama Produk (Display)', 
        readonly=True
    )
    hs_code = fields.Char(related='request_line_id.hs_code', string='HS Code', readonly=True)
    description = fields.Char(related='request_line_id.description', string='Uraian', readonly=True)
    
    # [FIX] Spesifikasi Barang (Wajib sama dengan Invoice)
    brand = fields.Char(string='Merk')
    type_detail = fields.Char(string='Tipe')
    size_detail = fields.Char(string='Ukuran')
    condition = fields.Selection([
        ('baru', 'Baru'),
        ('bukan_baru', 'Bukan Baru/Bekas')
    ], string='Kondisi', default='baru')
    
    spec_other = fields.Char('Spek Lain')

    origin_country_id = fields.Many2one('import.reference', string='Negara Asal', domain=[('category', '=', 'country_code')], 
                                      help="ID untuk Indonesia, CN untuk China, dll.")

    conversion_id = fields.Many2one(related='request_line_id.conversion_id', string='Standar Konversi', store=True, readonly=True)
    conversion_value = fields.Float(related='request_line_id.conversion_value', string='Faktor', readonly=True)
    
    # === KUANTITAS ===
    qty_invoice = fields.Float('Qty Inv (Parsial)', required=True)
    uom_invoice_id = fields.Many2one(related='request_line_id.uom_invoice_id', string='Sat. Inv', readonly=True)
    
    qty_realization = fields.Float('Qty Ceisa (LS)', required=True)
    uom_id = fields.Many2one(related='request_line_id.uom_ceisa_id', string='Sat. Ceisa', readonly=True)

    # === [NEW] KEUANGAN PER BARIS (Data Mirroring Invoice) ===
    price_unit = fields.Float('Harga Satuan')
    
    freight_amount = fields.Float('Freight (Line)', digits=(12, 3), help="Nilai Freight per item dari Invoice")
    insurance_amount = fields.Float('Insurance (Line)', digits=(12, 3), help="Nilai Asuransi per item dari Invoice")
    
    # Total CIF = (Qty * Harga) + Freight + Insurance
    cif_amount = fields.Float('Total CIF (Line)', digits=(12, 3), compute='_compute_cif_line', store=True)

    # === FISIK (Copy Murni dari Invoice - NO AUTO CALC) ===
    package_qty = fields.Integer('Jml Kemasan')
    package_id = fields.Many2one('import.reference', string='Jenis Kemasan', domain=[('category','=','packaging')])

    netto = fields.Float('Netto (Kg)')
    bruto = fields.Float('Bruto (Kg)')
    volume = fields.Float('Volume (m3)')

    # === LOGIC ===
    price_subtotal = fields.Float('Subtotal (FOB)', compute='_compute_subtotal', store=True, digits=(12, 3))

    # =========================================================
    # [NEW] HITUNGAN PAJAK PER BARIS (STRICT MODE - COPY INVOICE)
    # =========================================================
    
    # 1. Bea Masuk (BM) - Ceiling 1000
    tarif_bm = fields.Selection([
        ('0.0', '0%'), ('2.5', '2.5%'), ('5.0', '5%'), ('7.5', '7.5%'), 
        ('10.0', '10%'), ('12.5', '12.5%'), ('15.0', '15%'), ('17.5', '17.5%'), ('20.0', '20%')
    ], string='Tarif BM', required=True)
    nilai_bm = fields.Float('Nilai BM', compute='_compute_import_taxes_line', store=True)

    # 2. Bea Masuk Tambahan (BMT) - Ceiling 1000
    tarif_bmt = fields.Selection([
        ('0.0', '0%'), ('2.5', '2.5%'), ('5.0', '5%'), ('7.5', '7.5%'), 
        ('10.0', '10%'), ('12.5', '12.5%'), ('15.0', '15%'), ('17.5', '17.5%'), ('20.0', '20%')
    ], string='Tarif BMT', required=True)
    nilai_bmt = fields.Float('Nilai BMT', compute='_compute_import_taxes_line', store=True)

    # 3. PPN - Floor Satuan
    tarif_ppn = fields.Float('Tarif PPN (%)', required=True)
    nilai_ppn = fields.Float('Nilai PPN', compute='_compute_import_taxes_line', store=True)

    # 4. PPNBM - Floor Satuan
    tarif_ppnbm = fields.Float('Tarif PPNBM (%)', required=True, default=0.0)
    nilai_ppnbm = fields.Float('Nilai PPNBM', compute='_compute_import_taxes_line', store=True)

    # 5. PPh (Pasal 22) - Floor DPP 1000
    tarif_pph = fields.Selection([
        ('2.5', '2.5% (API)'), 
        ('7.5', '7.5% (Non-API)'), 
        ('15.0', '15% (Tanpa NPWP)'),
        ('0.5', '0.5% (Khusus)'),
        ('0.0', '0% (Bebas)')
    ], string='Tarif PPh', required=True)
    nilai_pph = fields.Float('Nilai PPh', compute='_compute_import_taxes_line', store=True)

    @api.depends('cif_amount', 'ls_id.ndpbm', 'tarif_bm', 'tarif_bmt', 'tarif_ppn', 'tarif_ppnbm', 'tarif_pph')
    def _compute_import_taxes_line(self):
        """
        [FIX] Logic Perhitungan Pajak DISAMAKAN dengan Master Invoice.
        Menggunakan Nilai Murni (Tanpa Ceiling) untuk BM/BMT agar PPN match.
        """
        for line in self:
            # 1. Nilai Pabean (CIF x NDPBM)
            ndpbm = line.ls_id.ndpbm or 1.0
            nilai_pabean = line.cif_amount * ndpbm

            # Konversi tarif dari String ke Float
            f_tarif_bm = float(line.tarif_bm) if line.tarif_bm else 0.0
            f_tarif_bmt = float(line.tarif_bmt) if line.tarif_bmt else 0.0
            f_tarif_pph = float(line.tarif_pph) if line.tarif_pph else 0.0

            # -------------------------------------------------------------
            # PERBAIKAN: GUNAKAN NILAI MURNI (EXACT) SEPERTI INVOICE
            # -------------------------------------------------------------
            
            # 2. Hitung BM (Tanpa Ceiling / Pembulatan)
            # Langsung dikali persentase (Sama seperti Invoice)
            line.nilai_bm = nilai_pabean * (f_tarif_bm / 100.0)

            # 3. Hitung BMT (Tanpa Ceiling / Pembulatan)
            line.nilai_bmt = nilai_pabean * (f_tarif_bmt / 100.0)

            # 4. Tentukan Nilai Impor (DPP)
            nilai_impor = nilai_pabean + line.nilai_bm + line.nilai_bmt

            # -------------------------------------------------------------
            # PPN & PPh TETAP MENGGUNAKAN FLOOR (PEMBULATAN KE BAWAH)
            # Sesuai standar Faktur Pajak & Invoice Anda
            # -------------------------------------------------------------

            # 5. Hitung PPN (Floor Satuan)
            # Rumus: FLOOR( Nilai Impor * Tarif )
            raw_ppn = nilai_impor * (line.tarif_ppn / 100.0)
            line.nilai_ppn = math.floor(raw_ppn)

            # 6. Hitung PPNBM (Floor Satuan)
            raw_ppnbm = nilai_impor * (line.tarif_ppnbm / 100.0)
            line.nilai_ppnbm = math.floor(raw_ppnbm)

            # 7. Hitung PPh (Floor DPP Ribuan dulu, baru kali tarif)
            # Standar PPh Pasal 22
            dpp_pph = math.floor(nilai_impor / 1000.0) * 1000.0
            line.nilai_pph = dpp_pph * (f_tarif_pph / 100.0)

    @api.depends('qty_invoice', 'price_unit')
    def _compute_subtotal(self):
        for rec in self:
            rec.price_subtotal = rec.qty_invoice * rec.price_unit

    @api.depends('price_subtotal', 'freight_amount', 'insurance_amount')
    def _compute_cif_line(self):
        for rec in self:
            # Rumus Bersih: FOB + Freight + Insurance
            rec.cif_amount = rec.price_subtotal + rec.freight_amount + rec.insurance_amount
            
    @api.onchange('qty_invoice')
    def _onchange_qty_invoice(self):
        # Hanya hitung konversi Qty Unit (Inv -> Stok).
        # JANGAN sentuh Netto/Bruto (Biarkan user isi manual atau hasil copy invoice).
        if self.qty_invoice and self.conversion_value:
            self.qty_realization = self.qty_invoice * self.conversion_value

class ImportRequestContainer(models.Model):
    _name = 'import.request.container'
    _description = 'Detail Kontainer LS'
    # [PENTING 1] Inherit Mixin agar punya field sequence & logika 1,2,3
    _inherit = ['import.sequence.mixin'] 
    
    # [PENTING 2] Urutkan data berdasarkan sequence saat diambil dari DB
    _order = 'sequence, id'
    
    # Relasi ke Header LS
    ls_id = fields.Many2one('import.request.ls', string='LS Ref', ondelete='cascade')
    
    # 1. Identitas Kontainer
    container_no = fields.Char('Nomor Kontainer', required=True)
    seal_no = fields.Char('Nomor Seal')
    
    # 2. Ukuran (20 Feet, 40 Feet, dll)
    size_id = fields.Many2one('import.reference', string='Ukuran', 
                              domain=[('category','=','container')], 
                              required=True)
    
    # 3. Status Muatan (FCL, LCL) -> Sesuai request Anda per baris
    type_id = fields.Many2one('import.reference', string='Tipe (FCL/LCL)', 
                              domain=[('category','=','container_type')])
    
    # 4. Jenis Fisik (General, Reefer, Open Top) -> Biar Surveyor bisa pilih jenisnya
    kind_id = fields.Many2one('import.reference', string='Jenis (General/Reefer)', 
                              domain=[('category','=','container_kind')])
    
    display_name = fields.Char(compute='_compute_display_name')
    

    @api.depends('container_no', 'size_id', 'type_id')
    def _compute_display_name(self):
        for rec in self:
            # Tampilan jadi: CONT123456 (40 Feet - FCL)
            details = []
            if rec.size_id: details.append(rec.size_id.name)
            if rec.type_id: details.append(rec.type_id.name)
            
            detail_str = f" ({' - '.join(details)})" if details else ""
            rec.display_name = f"{rec.container_no}{detail_str}"