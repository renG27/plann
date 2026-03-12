import math # [NEW] Wajib untuk fungsi ceil dan floor
from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError

class MasterInvoice(models.Model):
    _name = 'master.invoice'
    _description = 'Master Commercial Invoice (Impor)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _rec_name = 'name'
    _order = 'doc_date desc, id desc'

    # === 1. IDENTITAS DOKUMEN ===
    name = fields.Char(string='Nomor Invoice', required=True, copy=False, tracking=True)
    doc_date = fields.Date(string='Tanggal Invoice', required=True, default=fields.Date.context_today, tracking=True)
    
    doc_type_id = fields.Many2one('import.reference', string='Tipe Dokumen',
                                  domain=[('category', '=', 'doc_type')],
                                  help="Misal: Commercial Invoice, Proforma Invoice")

    # =========================================================
    #  [NEW] LOGIKA UX: 2 PILIHAN USER vs 3 LOGIKA SISTEM
    # =========================================================
    
    # 1. FIELD UI (YANG DILIHAT USER) - Cuma 2 Opsi
    
    invoice_mode_ui = fields.Selection([
        ('one_time', 'Non-Partial'),
        ('master', 'Partial')
    ], string='Metode Pengiriman', compute='_compute_invoice_mode_ui', inverse='_inverse_invoice_mode_ui', store=False)

    # 2. FIELD SYSTEM (LOGIC MESIN) - 3 Opsi (One-Time, Master, Partial)
    invoice_scope = fields.Selection([
        ('one_time', 'Proforma Invoice Non Partial'),
        ('master', 'Proforma Invoice Partial'),
        ('partial', 'Commercial Invoice'),
        ('realization', 'Commercial Invoice')
    ], string='Mode Invoice (System)', default='one_time', required=True, tracking=True)

    # --- TRIGGER REALTIME UPDATE ---
    @api.onchange('line_ids')
    def _onchange_line_ids_trigger(self):
        """ 
        Memaksa recompute Totals (FOB, CIF, Bruto) secara realtime 
        saat user mengedit baris, tanpa perlu klik Save dulu. 
        """
        self._compute_totals()

    # --- LOGIC SINKRONISASI UI <-> SYSTEM ---
    @api.depends('invoice_scope')
    def _compute_invoice_mode_ui(self):
        for rec in self:
            if rec.invoice_scope in ['one_time', 'master']:
                rec.invoice_mode_ui = rec.invoice_scope
            else:
                rec.invoice_mode_ui = 'one_time'

    def _inverse_invoice_mode_ui(self):
        for rec in self:
            if rec.invoice_scope != 'partial' and rec.invoice_mode_ui:
                rec.invoice_scope = rec.invoice_mode_ui

    # =========================================================

    parent_id = fields.Many2one('master.invoice', string='Master Reference', 
                                domain="[('invoice_scope', '=', 'master')]",
                                readonly=True, index=True)
    
    child_ids = fields.One2many('master.invoice', 'parent_id', string='Daftar Partial Invoice')
    
    # [NEW] Hitung Anak Aktif untuk Smart Button
    child_count = fields.Integer(compute='_compute_child_count', string='Jml Partial')

    def _compute_child_count(self):
        for rec in self:
            rec.child_count = self.search_count([
                ('parent_id', '=', rec.id),
                ('state', '!=', 'cancel')
            ])

    # === 2. PIHAK TERKAIT (ENTITIES) ===
    partner_id = fields.Many2one('import.partner', string='Importir (Consignee)', 
                                 domain=[('type', '=', 'importir')], 
                                 tracking=True)
    
    supplier_id = fields.Many2one('import.partner', string='Supplier (Shipper)', 
                                  domain=[('type', '=', 'supplier')], 
                                  required=True, tracking=True)
    
    owner_id = fields.Many2one('import.partner', string='Pemilik Barang', 
                               domain=[('type', '=', 'importir')],
                               help="Diisi jika Importir berbeda dengan Pemilik Barang (PLB)")

    partner_address = fields.Text('Alamat Importir (Snapshot)')
    supplier_address = fields.Text('Alamat Supplier (Snapshot)')

    # === 3. LOGISTIK & PELABUHAN ===
    loading_port_id = fields.Many2one('import.port', string='Pelabuhan Muat')
    transit_port_id = fields.Many2one('import.port', string='Pelabuhan Transit')
    discharge_port_id = fields.Many2one('import.port', string='Pelabuhan Bongkar')
    
    office_id = fields.Many2one('import.office', string='KPPBC Pemasukan')

    # === 4. KEUANGAN (VALUTA & INCOTERMS) ===
    valuta_id = fields.Many2one('import.reference', string='Mata Uang', 
                                domain=[('category', '=', 'valuta')],
                                required=True)
    
    ndpbm = fields.Float('NDPBM (Kurs Pajak)', digits=(12, 4), default=1.0,
                          help="Kurs pajak mingguan untuk perhitungan Bea Masuk")

    incoterm_id = fields.Many2one('import.reference', string='Incoterm', 
                                  domain=[('category', '=', 'incoterm')]) 
    customer_id = fields.Many2one('import.partner', string='Pembeli (Customer)', 
                                  domain=[('type', '=', 'buyer')],
                                  help="Pihak pembeli lokal (Buyer) jika berbeda dengan Importir.")
    # Nilai Transaksi
    fob = fields.Float('Total FOB', compute='_compute_totals', store=True, readonly=False, tracking=True)
    freight = fields.Float('Freight', tracking=True)
    insurance = fields.Float('Insurance',default=0.0, tracking=True)
    other_charges = fields.Float('Biaya Lain (L/C, Bank)')
    
    cif = fields.Float('Total CIF', compute='_compute_totals', store=True, 
                        help="CIF = FOB + Freight + Insurance + Other Charges")

    # === 5. FISIK & KEMASAN ===
    total_bruto = fields.Float('Total Bruto (Kg)', compute='_compute_totals', store=True, readonly=False, tracking=True)
    total_netto = fields.Float('Total Netto (Kg)', compute='_compute_totals', store=True, readonly=False)
    total_volume = fields.Float('Total Volume (m3)', compute='_compute_totals', store=True, readonly=False)
    
    package_qty = fields.Integer('Jumlah Kemasan', compute='_compute_totals', store=True, readonly=False, tracking=True)
    package_type_id = fields.Many2one('import.reference', string='Jenis Kemasan', 
                                      domain=[('category', '=', 'packaging')],
                                      compute='_compute_totals', store=True, readonly=False)

    # === DETAIL BARANG ===
    line_ids = fields.One2many('master.invoice.line', 'invoice_id', string='Detail Barang')
    
    # === RELASI HILIR (VO & LS) ===
    request_id = fields.Many2one('import.request', string='Digunakan di VO', 
                                 readonly=True, copy=False,
                                 help="Link otomatis ke dokumen VO/Planning saat invoice ini dipilih.")

    # [NEW] Relasi ke LS (Cucu)
    ls_ids = fields.One2many('import.request.ls', 'master_invoice_id', string='Laporan Surveyor')
    ls_count = fields.Integer(compute='_compute_ls_count', string='Jumlah LS')

    # === STATUS ===
    state = fields.Selection([
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', tracking=True)

    # --- LOGIC METHODS ---
    # === [NEW] LOGISTIK TAMBAHAN ===
    container_qty = fields.Integer(string='Jumlah Kontainer (Unit)', 
                                   help="Total jumlah kontainer (20ft/40ft/LCL)")

    # === [UPDATED] REKAP PAJAK (PDRI) ===
    # Field ini adalah SUM dari seluruh Line
    nilai_pabean_idr = fields.Float('Total Pabean (IDR)', compute='_compute_import_taxes', store=True, 
                                     help="Total CIF x NDPBM")
    
    # 1. Bea Masuk
    total_bm = fields.Float('Total BM (IDR)', compute='_compute_import_taxes', store=True)
    
    # 2. Bea Masuk Tambahan (BMT)
    total_bmt = fields.Float('Total BMT (IDR)', compute='_compute_import_taxes', store=True)
    
    # 3. PPN
    total_ppn = fields.Float('Total PPN (IDR)', compute='_compute_import_taxes', store=True)

    # 4. PPNBM
    total_ppnbm = fields.Float('Total PPNBM (IDR)', compute='_compute_import_taxes', store=True)

    # 5. PPh
    total_pph = fields.Float('Total PPh (IDR)', compute='_compute_import_taxes', store=True)

    # 6. Total Pungutan
    total_pungutan = fields.Float('Total Pungutan (Est.)', compute='_compute_import_taxes', store=True)

    # === FIELD KHUSUS TREE VIEW (INFO LINKED DOCS) ===
    vo_no_ref = fields.Char(string='No. VO', compute='_compute_linked_docs', store=True)
    ls_info = fields.Char(string='No. LS', compute='_compute_linked_docs', store=True)

    contract_ids = fields.One2many('import.sales.contract', 'source_invoice_id', string='Sales Contracts')
    contract_count = fields.Integer(compute='_compute_contract_count', string='Contract Count')

    purchase_order_ids = fields.One2many('import.purchase.order', 'source_invoice_id', string='Purchase Orders')
    purchase_order_count = fields.Integer(compute='_compute_purchase_order_count', string='PO Count')

    packing_list_ids = fields.One2many('import.packing.list', 'source_invoice_id', string='Packing Lists')
    packing_list_count = fields.Integer(compute='_compute_packing_list_count', string='PL Count')

    summary_invoice_ids = fields.One2many('import.summary.invoice', 'source_invoice_id', string='Summary Invoices')
    summary_invoice_count = fields.Integer(compute='_compute_summary_invoice_count', string='Inv Count')

    @api.depends('request_id', 'request_id.vo_no', 'request_id.ls_ids', 'request_id.ls_ids.ls_number')
    def _compute_linked_docs(self):
        for rec in self:
            # 1. Ambil Nomor VO
            rec.vo_no_ref = rec.request_id.vo_no if rec.request_id and rec.request_id.vo_no else '-'
            
            # 2. Ambil Nomor LS (Bisa banyak jika Partial)
            if rec.request_id and rec.request_id.ls_ids:
                # Ambil LS yang sudah ada Nomornya
                ls_list = rec.request_id.ls_ids.filtered(lambda x: x.ls_number).mapped('ls_number')
                rec.ls_info = ", ".join(ls_list) if ls_list else "-"
            else:
                rec.ls_info = "-"
                
    @api.depends('cif', 'ndpbm', 'line_ids.nilai_bm', 'line_ids.nilai_bmt', 'line_ids.nilai_ppn', 
                 'line_ids.nilai_ppnbm', 'line_ids.nilai_pph')
    def _compute_import_taxes(self):
        for rec in self:
            # 1. Hitung Total Pabean Header
            rec.nilai_pabean_idr = rec.cif * rec.ndpbm

            # 2. Hitung Total BM & BMT (Dengan Ceiling di Akhir)
            # Ambil total mentah dari semua baris
            raw_total_bm = sum(rec.line_ids.mapped('nilai_bm'))
            raw_total_bmt = sum(rec.line_ids.mapped('nilai_bmt'))

            # Terapkan Rumus Ceiling: (Total / 1000) dibulatkan ke atas, lalu dikali 1000
            rec.total_bm = math.ceil(raw_total_bm / 1000.0) * 1000.0
            rec.total_bmt = math.ceil(raw_total_bmt / 1000.0) * 1000.0

            # 3. Sum Pajak Lainnya (Biasanya Floor/Tetap)
            rec.total_ppn = sum(rec.line_ids.mapped('nilai_ppn'))
            rec.total_ppnbm = sum(rec.line_ids.mapped('nilai_ppnbm'))
            rec.total_pph = sum(rec.line_ids.mapped('nilai_pph'))
            
            # 4. Total Pungutan
            rec.total_pungutan = (
                rec.total_bm + rec.total_bmt + 
                rec.total_ppn + rec.total_ppnbm + rec.total_pph
            )

    @api.onchange('partner_id')
    def _onchange_partner(self):
        if self.partner_id:
            self.partner_address = self.partner_id.address or self.partner_id.name

    @api.onchange('supplier_id')
    def _onchange_supplier(self):
        if self.supplier_id:
            self.supplier_address = self.supplier_id.address or self.supplier_id.name

    @api.depends('line_ids.qty_invoice', 'line_ids.price_unit', 'line_ids.netto', 
                 'line_ids.bruto', 'line_ids.volume', 'line_ids.package_qty', 
                 'line_ids.package_type_id', 'freight', 'insurance', 'other_charges')
    def _compute_totals(self):
        for rec in self:
            # --- LOOP 1: Hitung Total FOB & Fisik ---
            current_fob = 0.0
            current_netto = 0.0
            current_bruto = 0.0
            current_volume = 0.0
            current_pkg = 0
            unique_pkg_types = set()
            
            # Kita gunakan list untuk looping kedua agar tidak query ulang
            lines = rec.line_ids
            
            for line in lines:
                # Hitung Subtotal Manual (agar realtime saat onchange)
                line_subtotal = line.qty_invoice * line.price_unit
                current_fob += line_subtotal
                
                # Fisik
                current_netto += line.netto
                current_bruto += line.bruto
                current_volume += line.volume
                current_pkg += line.package_qty
                
                if line.package_type_id:
                    unique_pkg_types.add(line.package_type_id.id)

            rec.fob = current_fob
            rec.total_netto = current_netto
            rec.total_bruto = current_bruto
            rec.total_volume = current_volume
            rec.package_qty = current_pkg
            
            # Cek Jenis Kemasan
            if len(unique_pkg_types) == 1:
                rec.package_type_id = list(unique_pkg_types)[0]
            else:
                rec.package_type_id = False

            # --- LOOP 2: Distribusi Freight, Insurance & Hitung CIF Line ---
            total_distributed_freight = 0.0
            total_distributed_insurance = 0.0
            total_line_cif = 0.0
            
            num_lines = len(lines)
            
            for index, line in enumerate(lines):
                line_subtotal = line.qty_invoice * line.price_unit
                
                # 1. Hitung Rasio Proporsional
                ratio = 0.0
                if current_fob > 0:
                    ratio = line_subtotal / current_fob
                
                # 2. Hitung Nilai & Handle Rounding (Selisih ditaruh di baris terakhir)
                if index == num_lines - 1:
                    # Baris Terakhir: Ambil sisa agar total pas 100%
                    l_freight = rec.freight - total_distributed_freight
                    l_insurance = rec.insurance - total_distributed_insurance
                else:
                    # Baris Biasa
                    l_freight = rec.freight * ratio
                    l_insurance = rec.insurance * ratio
                
                # Update Accumulator
                total_distributed_freight += l_freight
                total_distributed_insurance += l_insurance
                
                # 3. Hitung CIF Line (FOB + Freight + Ins)
                l_cif = line_subtotal + l_freight + l_insurance
                
                # 4. Write ke Line
                line.freight_amount = l_freight
                line.insurance_amount = l_insurance
                line.cif_amount = l_cif
                
                # Akumulasi untuk Header
                total_line_cif += l_cif

            # --- FINAL: Hitung CIF Header ---
            # CIF Header = Total dari Lines + Other Charges (jika ada)
            rec.cif = total_line_cif + rec.other_charges

    def _compute_ls_count(self):
        for rec in self:
            rec.ls_count = len(rec.ls_ids)

    def action_view_ls(self):
        self.ensure_one()
        return {
            'name': 'Laporan Surveyor (LS)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.ls',
            'view_mode': 'tree,form',
            'domain': [('master_invoice_id', '=', self.id)],
            'context': {'default_master_invoice_id': self.id}
        }

    def action_view_partial_invoices(self):
        self.ensure_one()
        return {
            'name': 'Partial Invoices',
            'type': 'ir.actions.act_window',
            'res_model': 'master.invoice',
            'view_mode': 'tree,form',
            'domain': [('parent_id', '=', self.id)],
            'context': {
                'default_parent_id': self.id,
                'default_invoice_scope': 'partial' 
            }
        }

    # =========================================================
    # [ESTAFET UPDATE] LOGIKA POSTING YANG CERDAS
    # =========================================================
    def action_post(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError("Mohon isi detail barang sebelum posting.")
            if not rec.name:
                raise UserError("Nomor Invoice wajib diisi.")
            
            # --- SPLIT LOGIC VALIDASI ---
            
            # KASUS A: PARTIAL INVOICE (ANAK)
            if rec.invoice_scope in ['partial', 'realization']:
                pass # Validasi kuota diabaikan, sudah dijaga constraint parent

            # KASUS B: ONE-TIME / MASTER (INDUK)
            else:
                for line in rec.line_ids:
                    if line.quota_detail_id and line.qty_invoice > line.quota_remaining:
                        raise UserError(f"Gagal Post! Barang '{line.product_id.name}' melebihi sisa kuota PI saat ini.\n"
                                        f"Sisa: {line.quota_remaining}, Diminta: {line.qty_invoice}")
                    
                    line.locked_quota_status = 'ok'

            rec.state = 'posted'

    def action_draft(self):
        if self.request_id and self.request_id.state not in ['draft', 'revision']:
            raise UserError(f"Gagal Reset! Invoice ini sedang digunakan di VO '{self.request_id.name}' yang berstatus '{self.request_id.state}'.\n\n"
                            "Silakan kembalikan VO ke status Draft terlebih dahulu.")
        
        if self.invoice_scope == 'master' and any(c.state != 'cancel' for c in self.child_ids):
             raise UserError("Tidak bisa reset ke Draft! Master Invoice ini sudah memiliki Partial Invoice yang aktif. Batalkan dulu semua Partial Invoice-nya.")

        self.state = 'draft'

    def action_cancel(self):
        if self.request_id:
            raise UserError(f"Tidak bisa Cancel! Invoice ini sedang digunakan di VO {self.request_id.name}.")
        
        if self.invoice_scope == 'master' and any(c.state != 'cancel' for c in self.child_ids):
             raise UserError("Tidak bisa Cancel! Master Invoice ini memiliki Partial Invoice yang masih aktif.")

        self.state = 'cancel'
        
    def action_view_vo(self):
        self.ensure_one()
        if not self.request_id:
            return
        return {
            'name': 'Import Request (VO)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request',
            'view_mode': 'form',
            'res_id': self.request_id.id,
        }

    # =========================================================
    # [UPDATED] FITUR UTAMA: GENERATE PARTIAL INVOICE PROPORSIONAL
    # =========================================================
    def action_create_partial_invoice(self):
        self.ensure_one()
        if self.invoice_scope != 'master':
            raise UserError("Fitur ini hanya untuk Invoice bertipe 'Master Contract'.")
        
        if self.state != 'posted':
            raise UserError("Master Invoice harus di-Post terlebih dahulu.")

        existing_all_childs = self.with_context(active_test=False).search_count([('parent_id', '=', self.id)])
        next_seq = existing_all_childs + 1
        new_name = f"{self.name}-{str(next_seq).zfill(2)}"

        lines_data = []
        
        # Variabel penampung total proporsional untuk Header
        total_prop_freight = 0.0
        total_prop_insurance = 0.0
        total_prop_other = 0.0

        # [NEW] Variabel untuk hitung rasio global (Kontainer)
        total_master_qty = sum(self.line_ids.mapped('qty_invoice'))
        total_partial_qty = 0.0
        is_last_shipment = True
        
        for line in self.line_ids:
            used_qty = 0
            child_lines = self.env['master.invoice.line'].search([
                ('parent_line_id', '=', line.id),
                ('invoice_id.state', '!=', 'cancel')
            ])
            used_qty = sum(child_lines.mapped('qty_invoice'))
            
            remaining_qty = line.qty_invoice - used_qty

            if remaining_qty > 0:
                # 1. Hitung Rasio Barang ini terhadap Line Master
                # Rumus: Qty Sisa / Qty Awal Line
                ratio = 0.0
                if line.qty_invoice > 0:
                    ratio = remaining_qty / line.qty_invoice
                
                total_partial_qty += remaining_qty
                # 2. Hitung Fisik Proporsional
                prop_netto = line.netto * ratio
                prop_bruto = line.bruto * ratio
                prop_volume = line.volume * ratio
                prop_pkg_qty = int(round(line.package_qty * ratio))

                # 3. [NEW] Hitung Keuangan Proporsional (Freight/Ins per Baris)
                # Ini dikumpulkan untuk mengisi Header Partial Invoice
                prop_freight_amt = line.freight_amount * ratio
                prop_insurance_amt = line.insurance_amount * ratio
                
                # Akumulasi ke Total Header
                total_prop_freight += prop_freight_amt
                total_prop_insurance += prop_insurance_amt
                
                # Note: Other Charges biasanya global, bisa dibagi rata atau manual. 
                # Disini kita pakai rasio value line terhadap total value invoice, 
                # tapi agar simple kita biarkan 0 atau ikut rasio qty (opsional).

                lines_data.append((0, 0, {
                    'product_id': line.product_id.id,
                    'hs_code': line.hs_code,
                    'description': line.description,
                    'country_code_id': line.country_code_id.id,
                    'uom_id': line.uom_id.id,
                    'qty_invoice': remaining_qty, 
                    'price_unit': line.price_unit, 
                    
                    'netto': prop_netto, 
                    'bruto': prop_bruto,
                    'volume': prop_volume,
                    'package_qty': prop_pkg_qty,
                    'package_type_id': line.package_type_id.id, 
                    # [NEW] COPY TARIF PAJAK (PENTING!)
                    'tarif_bm': line.tarif_bm,
                    'tarif_bmt': line.tarif_bmt,
                    'tarif_ppn': line.tarif_ppn,
                    'tarif_ppnbm': line.tarif_ppnbm,
                    'tarif_pph': line.tarif_pph,

                    'quota_detail_id': line.quota_detail_id.id, 
                    'parent_line_id': line.id, 
                }))

        if not lines_data:
            raise UserError("Semua barang sudah habis teralokasi!")

        # 1. Hitung Sisa Saldo Kontainer di Master ("Bank")
        existing_partials = self.child_ids.filtered(lambda c: c.state != 'cancel')
        used_containers = sum(existing_partials.mapped('container_qty'))
        balance_containers = self.container_qty - used_containers
        
        # 2. Hitung Berapa yang Diminta (Proporsional)
        # Rasio Global = Total Barang Partial / Total Barang Master
        global_ratio = 0.0
        if total_master_qty > 0:
            global_ratio = total_partial_qty / total_master_qty
            
        requested_container = int(round(self.container_qty * global_ratio))
        
        # 3. Validasi & "Sapu Jagat"
        final_container_qty = 0
        
        # Cek apakah ini menghabiskan seluruh barang master?
        # Karena script ini mengambil 'remaining_qty' (sisa), maka secara teknis
        # ini akan menghabiskan barang. Jadi kita harus menghabiskan kontainer juga.
        
        # Cek Total Barang yang sudah keluar (termasuk yg ini)
        total_out_qty = sum(existing_partials.mapped('line_ids.qty_invoice')) + total_partial_qty
        
        # Toleransi floating point 0.01
        if abs(total_master_qty - total_out_qty) < 0.01:
            # SKENARIO: LAST SHIPMENT (Barang Habis) -> Ambil SEMUA Sisa Kontainer
            final_container_qty = balance_containers
        else:
            # SKENARIO: MASIH ADA SISA BARANG NANTI
            # Ambil proporsional, tapi jangan melebihi saldo
            if requested_container > balance_containers:
                final_container_qty = balance_containers
            else:
                final_container_qty = requested_container

        # ---------------------------------------------------------

        # 4. Create Header dengan Nilai Proporsional
        partial_inv = self.create({
            'name': new_name,
            'doc_date': fields.Date.context_today(self),
            'doc_type_id': self.doc_type_id.id,
            'invoice_scope': 'partial', 
            'parent_id': self.id,       
            'partner_id': self.partner_id.id,
            'supplier_id': self.supplier_id.id,
            'owner_id': self.owner_id.id,
            'customer_id': self.customer_id.id,
            'valuta_id': self.valuta_id.id,
            'ndpbm': self.ndpbm,
            'incoterm_id': self.incoterm_id.id,
            'loading_port_id': self.loading_port_id.id,
            'transit_port_id': self.transit_port_id.id,
            'discharge_port_id': self.discharge_port_id.id,
            'office_id': self.office_id.id,
            'container_qty': final_container_qty,
            # [FIX] ISI NILAI KEUANGAN HASIL HITUNGAN DI ATAS
            'freight': total_prop_freight,
            'insurance': total_prop_insurance,
            'other_charges': 0, # Biaya lain sebaiknya diinput manual di partial
            
            'line_ids': lines_data,
        })

        # Trigger Compute Totals di Anak agar CIF per baris terbentuk rapi
        partial_inv._compute_totals()

        return {
            'name': f'Partial Invoice ({new_name})',
            'type': 'ir.actions.act_window',
            'res_model': 'master.invoice',
            'view_mode': 'form',
            'res_id': partial_inv.id,
            'target': 'current',
        }

    # =========================================================
    # PERBAIKAN 2: CREATE REALIZATION (COPY 100%)
    # =========================================================
    def action_create_realization_invoice(self):
        self.ensure_one()
        if self.invoice_scope != 'one_time':
            raise UserError("Fitur ini hanya untuk Invoice tipe Non-Partial (One-Time).")
            
        if self.child_ids:
            existing = self.child_ids[0]
            raise UserError(f"Sudah ada Realisasi: {existing.name}")

        # Logic copy data 100% (Full Copy Header)
        vals = {
            'name': f"{self.name}",
            'doc_date': fields.Date.context_today(self),
            'doc_type_id': self.doc_type_id.id,
            'invoice_scope': 'realization', 
            'parent_id': self.id,
            
            'partner_id': self.partner_id.id,
            'supplier_id': self.supplier_id.id,
            'owner_id': self.owner_id.id,
            'customer_id': self.customer_id.id,
            
            'valuta_id': self.valuta_id.id,
            'incoterm_id': self.incoterm_id.id,
            'ndpbm': self.ndpbm, # Kurs ikut induk dulu, nanti bisa update
            
            'loading_port_id': self.loading_port_id.id,
            'transit_port_id': self.transit_port_id.id,
            'discharge_port_id': self.discharge_port_id.id,
            'office_id': self.office_id.id,
            
            # [LOGIC] Copy Jumlah Kontainer Full
            'container_qty': self.container_qty, 

            # [LOGIC] Copy Nilai Keuangan Full
            'freight': self.freight,
            'insurance': self.insurance,
            'other_charges': self.other_charges,
            
            'line_ids': [],
        }
        
        # Copy Lines (Full Quantity & Full Fisik & Full Tarif)
        for line in self.line_ids:
            vals['line_ids'].append((0, 0, {
                'product_id': line.product_id.id,
                'hs_code': line.hs_code,
                'description': line.description,
                'country_code_id': line.country_code_id.id,
                'uom_id': line.uom_id.id,
                
                'qty_invoice': line.qty_invoice,
                'price_unit': line.price_unit,
                
                'netto': line.netto,
                'bruto': line.bruto,
                'volume': line.volume,
                'package_qty': line.package_qty,
                'package_type_id': line.package_type_id.id,
                
                'brand': line.brand,
                'type_detail': line.type_detail,
                'size_detail': line.size_detail,
                'condition': line.condition,
                'spec_other': line.spec_other,
                
                # [NEW] COPY TARIF PAJAK (Agar perhitungan di anak valid)
                'tarif_bm': line.tarif_bm,
                'tarif_bmt': line.tarif_bmt,
                'tarif_ppn': line.tarif_ppn,
                'tarif_ppnbm': line.tarif_ppnbm,
                'tarif_pph': line.tarif_pph,
                
                'quota_detail_id': line.quota_detail_id.id,
                'parent_line_id': line.id,
            }))

        new_invoice = self.create(vals)
        new_invoice._compute_totals() # Trigger hitung CIF & Pajak
        
        return {
            'type': 'ir.actions.act_window',
            'name': 'Realisasi Invoice',
            'res_model': 'master.invoice',
            'res_id': new_invoice.id,
            'view_mode': 'form',
            'target': 'current',
        }

    @api.depends('contract_ids')
    def _compute_contract_count(self):
        for rec in self:
            rec.contract_count = len(rec.contract_ids)

    # 2. Method Smart Button (Create or View)
    def action_view_sales_contract(self):
        self.ensure_one()
        contracts = self.contract_ids

        # KONDISI A: Sudah ada kontrak -> Buka Kontraknya
        if contracts:
            if len(contracts) > 1:
                return {
                    'name': 'Sales Contracts',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.sales.contract',
                    'view_mode': 'tree,form',
                    'domain': [('id', 'in', contracts.ids)],
                }
            else:
                return {
                    'name': 'Sales Contract',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.sales.contract',
                    'res_id': contracts[0].id,
                    'view_mode': 'form',
                }
        
        # KONDISI B: Belum ada kontrak -> Buat Baru (Create)
        else:
            return self._create_new_contract()

    # 3. Logic Pembuatan Kontrak (Dipisah agar rapi)
    def _create_new_contract(self):
        # Validasi Customer
        if not self.customer_id:
            raise UserError("Gagal membuat kontrak: Harap isi field 'Pembeli (Customer)' di Header Invoice terlebih dahulu!")

        contract_lines = []
        for line in self.line_ids:
            # Format Deskripsi
            desc_str = f"{line.product_id.name}"
            if line.brand: desc_str += f" ({line.brand})"
            if line.type_detail: desc_str += f" {line.type_detail}"

            contract_lines.append((0, 0, {
                'product_id': line.product_id.id,
                'description_detail': desc_str,
                'qty': line.qty_invoice,
                'uom_id': line.uom_id.id,
                'pkg_qty': line.package_qty,
                'pkg_type_id': line.package_type_id.id,
                
                # [UPDATED] AMBIL HARGA DARI INVOICE
                'price_unit': line.price_unit, 
            }))

        vals = {
            'source_invoice_id': self.id,
            'seller_id': self.partner_id.id,
            'seller_address': self.partner_id.address,
            'buyer_id': self.customer_id.id,
            'buyer_address': self.customer_id.address,
            'valuta_id': self.valuta_id.id,
            'line_ids': contract_lines
        }
        
        new_contract = self.env['import.sales.contract'].create(vals)

        return {
            'name': 'Sales Contract',
            'type': 'ir.actions.act_window',
            'res_model': 'import.sales.contract',
            'res_id': new_contract.id,
            'view_mode': 'form',
        }    
    
    @api.depends('purchase_order_ids')
    def _compute_purchase_order_count(self):
        for rec in self:
            rec.purchase_order_count = len(rec.purchase_order_ids)

    def action_view_purchase_order(self):
        self.ensure_one()
        pos = self.purchase_order_ids

        if pos:
            if len(pos) > 1:
                return {
                    'name': 'Purchase Orders',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.purchase.order',
                    'view_mode': 'tree,form',
                    'domain': [('id', 'in', pos.ids)],
                }
            else:
                return {
                    'name': 'Purchase Order',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.purchase.order',
                    'res_id': pos[0].id,
                    'view_mode': 'form',
                }
        else:
            return self._create_new_purchase_order()

    def _create_new_purchase_order(self):
        # PO Created from Invoice -> Logic sama dengan Sales Contract tapi Targetnya Supplier
        if not self.supplier_id:
             raise UserError("Data Supplier kosong!")

        po_lines = []
        for line in self.line_ids:
            # Specification Snapshot
            desc_str = f"{line.product_id.name}"
            if line.brand: desc_str += f" ({line.brand})"
            if line.type_detail: desc_str += f" {line.type_detail}"

            po_lines.append((0, 0, {
                'product_id': line.product_id.id,
                'description_detail': desc_str,
                'qty': line.qty_invoice,
                'uom_id': line.uom_id.id,
                # PO HARUS ADA HARGA (Ambil Price Unit Invoice)
                'price_unit': line.price_unit, 
            }))

        vals = {
            'name': 'Draft PO', # Placeholder agar user ingat isi manual
            'source_invoice_id': self.id,
            'buyer_id': self.partner_id.id,     # Importir = Buyer
            'buyer_address': self.partner_id.address,
            'supplier_id': self.supplier_id.id, # Supplier = Seller
            'supplier_address': self.supplier_id.address,
            'valuta_id': self.valuta_id.id,
            
            # Copy Valuation
            'freight': self.freight,
            'insurance': self.insurance,
            
            'line_ids': po_lines
        }
        
        new_po = self.env['import.purchase.order'].create(vals)

        return {
            'name': 'Purchase Order',
            'type': 'ir.actions.act_window',
            'res_model': 'import.purchase.order',
            'res_id': new_po.id,
            'view_mode': 'form',
        }
    @api.depends('packing_list_ids')
    def _compute_packing_list_count(self):
        for rec in self:
            rec.packing_list_count = len(rec.packing_list_ids)

    def action_view_packing_list(self):
        self.ensure_one()
        pls = self.packing_list_ids

        if pls:
            if len(pls) > 1:
                return {
                    'name': 'Packing Lists',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.packing.list',
                    'view_mode': 'tree,form',
                    'domain': [('id', 'in', pls.ids)],
                }
            else:
                return {
                    'name': 'Packing List',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.packing.list',
                    'res_id': pls[0].id,
                    'view_mode': 'form',
                }
        else:
            return self._create_new_packing_list()

    def _create_new_packing_list(self):
        # Create PL from Invoice
        # Data Supplier & Buyer dibalik atau tidak tergantung konteks
        # Di Packing List Import:
        # FROM = Supplier (China)
        # TO = Buyer (Kita/Importir)
        
        pl_lines = []
        for line in self.line_ids:
            # Format Desc: Nama Produk + HS Code (Sesuai Contoh)
            desc_str = f"{line.product_id.name}"
            if line.hs_code:
                desc_str += f"\nHS CODE : {line.hs_code}"

            pl_lines.append((0, 0, {
                'shipping_marks': 'N/M', # Default sesuai contoh
                'product_id': line.product_id.id,
                'description_detail': desc_str,
                'qty': line.qty_invoice,
                'uom_id': line.uom_id.id,
                
                # Copy Data Fisik
                'pkg_qty': line.package_qty,
                'pkg_type_id': line.package_type_id.id,
                'gw': line.bruto,
                'nw': line.netto,
                'meas': line.volume,
            }))

        vals = {
            'name': self.name, # Default ambil nomor Invoice
            'source_invoice_id': self.id,
            'seller_id': self.supplier_id.id,     # From Supplier
            'seller_address': self.supplier_id.address,
            'buyer_id': self.partner_id.id,       # To Buyer
            'buyer_address': self.partner_id.address,
            
            # Logistics
            'loading_port_id': self.loading_port_id.id,
            'discharge_port_id': self.discharge_port_id.id,
            
            'line_ids': pl_lines
        }
        
        new_pl = self.env['import.packing.list'].create(vals)

        return {
            'name': 'Packing List',
            'type': 'ir.actions.act_window',
            'res_model': 'import.packing.list',
            'res_id': new_pl.id,
            'view_mode': 'form',
        }
    @api.depends('summary_invoice_ids')
    def _compute_summary_invoice_count(self):
        for rec in self:
            rec.summary_invoice_count = len(rec.summary_invoice_ids)

    def action_view_summary_invoice(self):
        self.ensure_one()
        invs = self.summary_invoice_ids

        if invs:
            if len(invs) > 1:
                return {
                    'name': 'Summary Invoices',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.summary.invoice',
                    'view_mode': 'tree,form',
                    'domain': [('id', 'in', invs.ids)],
                }
            else:
                return {
                    'name': 'Summary Invoice',
                    'type': 'ir.actions.act_window',
                    'res_model': 'import.summary.invoice',
                    'res_id': invs[0].id,
                    'view_mode': 'form',
                }
        else:
            return self._create_new_summary_invoice()

    def _create_new_summary_invoice(self):
        # Create Invoice Summary from Master Invoice
        # FROM = Supplier (China)
        # TO = Buyer (Kita/Importir)
        
        inv_lines = []
        for line in self.line_ids:
            # Format Desc: Nama Produk + HS Code
            desc_str = f"{line.product_id.name}"
            if line.hs_code:
                desc_str += f"\nHS CODE : {line.hs_code}"

            inv_lines.append((0, 0, {
                'shipping_marks': 'N/M',
                'product_id': line.product_id.id,
                'description_detail': desc_str,
                'qty': line.qty_invoice,
                'uom_id': line.uom_id.id,
                'price_unit': line.price_unit, # Ada Harga
            }))

        vals = {
            'name': self.name,
            'source_invoice_id': self.id,
            'seller_id': self.supplier_id.id,     # From Supplier
            'seller_address': self.supplier_id.address,
            'buyer_id': self.partner_id.id,       # To Buyer
            'buyer_address': self.partner_id.address,
            'valuta_id': self.valuta_id.id,
            
            # Logistics
            'loading_port_id': self.loading_port_id.id,
            'discharge_port_id': self.discharge_port_id.id,
            
            # Values
            'freight': self.freight,
            'insurance': self.insurance,
            'include_insurance': False, # Default False (CNF) sesuai contoh
            
            'line_ids': inv_lines
        }
        
        new_inv = self.env['import.summary.invoice'].create(vals)

        return {
            'name': 'Summary Invoice',
            'type': 'ir.actions.act_window',
            'res_model': 'import.summary.invoice',
            'res_id': new_inv.id,
            'view_mode': 'form',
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

class MasterInvoiceLine(models.Model):
    _name = 'master.invoice.line'
    _description = 'Detail Master Invoice'
    # [PENTING 1] Inherit Mixin agar punya field sequence & logika 1,2,3
    _inherit = ['import.sequence.mixin'] 
    
    # [PENTING 2] Urutkan data berdasarkan sequence saat diambil dari DB
    _order = 'sequence, id'

    invoice_id = fields.Many2one('master.invoice', string='Header Invoice', ondelete='cascade')
    
    parent_line_id = fields.Many2one('master.invoice.line', string='Ref Baris Master', index=True)

    header_partner_id = fields.Many2one(
        related='invoice_id.partner_id', 
        string='Importir (Header)', 
        store=True, 
        readonly=True
    )
    
    # === BARANG ===
    product_id = fields.Many2one('import.product', string='Uraian Barang', required=True)
    product_display_name = fields.Char(
        related='product_id.display_name', 
        string='Nama Produk (Display)', 
        readonly=True
    )
    hs_code = fields.Char('HS Code')
    description = fields.Char('Uraian Barang (Invoice)')
    
    country_code_id = fields.Many2one('import.reference', string='Negara Asal', domain=[('category', '=', 'country_code')], 
                                      help="ID untuk Indonesia, CN untuk China, dll.")
    
    # === STRATEGI KUOTA (VIA POP-UP SEARCH) ===
    quota_detail_id = fields.Many2one('import.quota.detail', string='ID Kuota', readonly=True)
    quota_header_name = fields.Char(related='quota_detail_id.quota_name', string='Gunakan PI', readonly=True)
    
    # Sisa Saldo (Realtime)
    quota_remaining = fields.Float(related='quota_detail_id.remaining_quota', string='Sisa Saldo PI', readonly=True)

    # === LOGIC SNAPSHOT / AUDIT TRAIL ===
    locked_quota_status = fields.Selection([
        ('ok', 'Aman'),
        ('over', 'Over Quota')
    ], string='Status Terkunci', copy=False)

    quota_visual_status = fields.Selection([
        ('ok', 'Aman'),
        ('over', 'Over Quota')
    ], compute='_compute_quota_visual', string='Status Kuota')
    
    @api.depends('invoice_id.state', 'quota_detail_id', 'qty_invoice', 'quota_remaining', 'locked_quota_status')
    def _compute_quota_visual(self):
        for line in self:
            if line.invoice_id.state == 'posted':
                line.quota_visual_status = line.locked_quota_status or 'ok'
            elif line.invoice_id.invoice_scope in ['partial', 'realization']:
                line.quota_visual_status = 'ok'
            else:
                if line.quota_detail_id and line.qty_invoice > line.quota_remaining:
                    line.quota_visual_status = 'over'
                else:
                    line.quota_visual_status = 'ok'

    # === QTY & HARGA ===
    qty_invoice = fields.Float('Qty', required=True, default=1.0)
    uom_id = fields.Many2one('import.reference', string='Satuan', 
                             domain=[('category', '=', 'uom')], required=True)
    
    price_unit = fields.Float('Harga Satuan', required=True, digits=(12, 4))
    price_subtotal = fields.Float('Subtotal (FOB)', compute='_compute_subtotal', store=True)

    # === FISIK PER BARIS ===
    netto = fields.Float('Netto (Kg)')
    bruto = fields.Float('Bruto (Kg)')
    volume = fields.Float('Volume (m3)')

    # === KEMASAN PER BARIS ===
    package_qty = fields.Integer('Jml Kemasan')
    package_type_id = fields.Many2one('import.reference', string='Jenis Kemasan', 
                                      domain=[('category', '=', 'packaging')])
    brand = fields.Char('Merk')
    type_detail = fields.Char('Tipe')
    size_detail = fields.Char('Ukuran')
    
    # Key harus SAMA PERSIS dengan Master Product agar tercopy
    condition = fields.Selection([
        ('baru', 'Baru'),
        ('bukan_baru', 'Bukan Baru/Bekas')
    ], string='Kondisi', default='baru')
    
    spec_other = fields.Char('Spek Lain')
    
    # === DISTRIBUSI BIAYA (Read-Only) ===
    freight_amount = fields.Float('Freight (Line)', digits=(12, 3), readonly=True)
    insurance_amount = fields.Float('Insurance (Line)', digits=(12, 3), readonly=True)
    cif_amount = fields.Float('CIF (Line)', digits=(12, 3), readonly=True,
                              help="FOB Line + Freight Line + Insurance Line")
    
    # =========================================================
    # [NEW] HITUNGAN PAJAK PER BARIS (STRICT MODE)
    # =========================================================
    
    # 1. Bea Masuk (BM) - Ceiling 1000
    tarif_bm = fields.Selection([
        ('0.0', '0%'), ('2.5', '2.5%'), ('5.0', '5%'), ('7.5', '7.5%'), 
        ('10.0', '10%'), ('12.5', '12.5%'), ('15.0', '15%'), ('17.5', '17.5%'), ('20.0', '20%')
    ], string='Tarif BM', default='0.0', required=True)
    nilai_bm = fields.Float('Nilai BM', compute='_compute_import_taxes_line', store=True)

    # 2. Bea Masuk Tambahan (BMT) - Ceiling 1000
    tarif_bmt = fields.Selection([
        ('0.0', '0%'), ('2.5', '2.5%'), ('5.0', '5%'), ('7.5', '7.5%'), 
        ('10.0', '10%'), ('12.5', '12.5%'), ('15.0', '15%') , ('17.5', '17.5%'), ('20.0', '20%')
    ], string='Tarif BMT', default='0.0', required=True)
    nilai_bmt = fields.Float('Nilai BMT', compute='_compute_import_taxes_line', store=True)

    # 3. PPN - Floor Satuan
    tarif_ppn = fields.Float('Tarif PPN (%)', default=12.0, required=True)
    nilai_ppn = fields.Float('Nilai PPN', compute='_compute_import_taxes_line', store=True)

    # 4. PPNBM - Floor Satuan
    tarif_ppnbm = fields.Float('Tarif PPNBM (%)', default=0.0, required=True)
    nilai_ppnbm = fields.Float('Nilai PPNBM', compute='_compute_import_taxes_line', store=True)

    # 5. PPh (Pasal 22) - Floor DPP 1000
    tarif_pph = fields.Selection([
        ('2.5', '2.5% (API)'), 
        ('7.5', '7.5% (Non-API)'), 
        ('15.0', '15% (Tanpa NPWP)'),
        ('0.5', '0.5% (Khusus)'),
        ('0.0', '0% (Bebas)')
    ], string='Tarif PPh', default='2.5', required=True)
    nilai_pph = fields.Float('Nilai PPh', compute='_compute_import_taxes_line', store=True)

    @api.depends('cif_amount', 'invoice_id.ndpbm', 'tarif_bm', 'tarif_bmt', 'tarif_ppn', 'tarif_ppnbm', 'tarif_pph')
    def _compute_import_taxes_line(self):
        """
        [STRICT MODE] Perhitungan Pajak Impor sesuai standar CEISA Bea Cukai.
        Menggunakan pembulatan CEILING (Ke Atas) dan FLOOR (Ke Bawah) secara ketat.
        """
        for line in self:
            # 1. Nilai Pabean (CIF x NDPBM)
            ndpbm = line.invoice_id.ndpbm or 1.0
            nilai_pabean = line.cif_amount * ndpbm

            # PERBAIKAN: Konversi tarif dari String ke Float dulu sebelum dikali
            f_tarif_bm = float(line.tarif_bm) if line.tarif_bm else 0.0
            f_tarif_bmt = float(line.tarif_bmt) if line.tarif_bmt else 0.0
            f_tarif_pph = float(line.tarif_pph) if line.tarif_pph else 0.0

            # # 2. Hitung BM (Ceiling Ribuan)
            # # Rumus: CEILING( (Pabean * Tarif) / 1000 ) * 1000
            # raw_bm = nilai_pabean * (f_tarif_bm / 100.0)
            # line.nilai_bm = math.ceil(raw_bm / 1000.0) * 1000.0

            # # 3. Hitung BMT (Ceiling Ribuan)
            # raw_bmt = nilai_pabean * (f_tarif_bmt / 100.0)
            # line.nilai_bmt = math.ceil(raw_bmt / 1000.0) * 1000.0

            # 2. Hitung BM (Tanpa Ceiling - Nilai Murni)
            # Langsung dikali saja
            line.nilai_bm = nilai_pabean * (f_tarif_bm / 100.0)

            # 3. Hitung BMT (Tanpa Ceiling - Nilai Murni)
            line.nilai_bmt = nilai_pabean * (f_tarif_bmt / 100.0)

            # 4. Tentukan Nilai Impor (DPP)
            nilai_impor = nilai_pabean + line.nilai_bm + line.nilai_bmt

            # 5. Hitung PPN (Floor Satuan)
            # Rumus: FLOOR( Nilai Impor * Tarif )
            raw_ppn = nilai_impor * (line.tarif_ppn / 100.0)
            line.nilai_ppn = math.floor(raw_ppn)

            # 6. Hitung PPNBM (Floor Satuan)
            raw_ppnbm = nilai_impor * (line.tarif_ppnbm / 100.0)
            line.nilai_ppnbm = math.floor(raw_ppnbm)

            # 7. Hitung PPh (Floor DPP Ribuan dulu, baru kali tarif)
            # Rumus: FLOOR( Nilai Impor / 1000 ) * 1000 * Tarif
            dpp_pph = math.floor(nilai_impor / 1000.0) * 1000.0
            line.nilai_pph = dpp_pph * (f_tarif_pph / 100.0)

    # =========================================================
    # [NEW] SAFETY GUARD: VALIDASI SERVER SIDE
    # =========================================================
    @api.constrains('product_id')
    def _check_product_required(self):
        for line in self:
            if not line.product_id:
                raise ValidationError("Anda wajib memilih 'Uraian Barang' (Produk) untuk setiap baris invoice!")

    # =========================================================
    # [NEW] LIVE CALCULATION: PROPORSIONAL FISIK SAAT EDIT
    # =========================================================
    @api.onchange('qty_invoice')
    def _onchange_qty_invoice_proportional(self):
        """
        Jika user mengubah Qty di Partial Invoice, otomatis hitung ulang
        Netto/Bruto/Volume/Kemasan berdasarkan rasio terhadap Master Invoice.
        """
        # Cek apakah ini Partial Invoice dan punya Induk
        if self.invoice_id.invoice_scope == 'partial' and self.parent_line_id:
            master_line = self.parent_line_id
            
            # Hindari pembagian dengan nol
            if master_line.qty_invoice > 0:
                # Hitung Rasio Baru (Qty Child / Qty Master)
                ratio = self.qty_invoice / master_line.qty_invoice
                
                # Terapkan Rasio ke Data Fisik
                self.netto = master_line.netto * ratio
                self.bruto = master_line.bruto * ratio
                self.volume = master_line.volume * ratio
                
                # Kemasan dibulatkan ke integer terdekat
                self.package_qty = int(round(master_line.package_qty * ratio))
                
                # Copy Jenis Kemasan jika kosong
                if not self.package_type_id:
                    self.package_type_id = master_line.package_type_id.id

    @api.depends('qty_invoice', 'price_unit')
    def _compute_subtotal(self):
        for line in self:
            line.price_subtotal = line.qty_invoice * line.price_unit

    @api.onchange('product_id')
    def _onchange_product(self):
        # 1. Logika Standar
        if self.product_id:
            self.hs_code = self.product_id.hs_code
            self.uom_id = self.product_id.uom_id
            
            if hasattr(self.product_id, 'country_code_id') and self.product_id.country_code_id:
                self.country_code_id = self.product_id.country_code_id
            
            # 2. [CORRECTED] Logika Copy Spesifikasi
            # Mengambil dari field asli import.product yang Anda berikan
            self.brand = self.product_id.brand              # Field asli: brand
            self.type_detail = self.product_id.product_type # Field asli: product_type
            self.size_detail = self.product_id.size         # Field asli: size
            self.condition = self.product_id.condition      # Field asli: condition
            self.spec_other = self.product_id.other_spec    # Field asli: other_spec
            
            # Reset Kuota
            self.quota_detail_id = False
            return self._onchange_hs_code()

    @api.onchange('hs_code', 'header_partner_id') # Tambahkan trigger partner
    def _onchange_hs_code(self):
        domain = {}
        
        # Domain untuk Product (Internal Odoo)
        if self.hs_code:
            domain['product_id'] = [('hs_code', '=', self.hs_code)]
        else:
            domain['product_id'] = []

        # Domain untuk Kuota (Logic kita)
        quota_data = self._get_quota_domain()
        if quota_data and 'domain' in quota_data:
            domain.update(quota_data['domain'])

        return {'domain': domain}

    def _get_quota_domain(self):
        # 1. Base Domain: Wajib HS Code sama, Saldo ada, dan Kuota Aktif
        domain = [
            ('hs_code', '=', self.hs_code), 
            ('remaining_quota', '>', 0),
            ('quota_id.is_active_quota', '=', True)
        ]
        
        # 2. Logic Filter Partner
        # JIKA Header ada isinya -> Filter sesuai Partner itu
        # JIKA Header kosong -> Filter ini TIDAK dipasang (muncul semua)
        if self.header_partner_id:
            domain.append(('quota_id.partner_id', '=', self.header_partner_id.id))
            
        return {'domain': {'quota_detail_id': domain}}

    def action_search_quota(self):
        self.ensure_one()
        
        # Panggil logic domain di atas
        domain_data = self._get_quota_domain()
        domain = domain_data['domain']['quota_detail_id']
        
        view_id = self.env.ref('custom_import_planning.view_import_quota_popup_tree').id
        
        return {
            'name': f'Pilih Kuota (HS: {self.hs_code or "?"})',
            'type': 'ir.actions.act_window',
            'res_model': 'import.quota.detail', 
            'view_mode': 'tree',
            'views': [(view_id, 'tree')],
            'target': 'new',
            'domain': domain, # Domain otomatis bawa logic "Jika kosong muncul semua"
            'context': {
                'active_line_id': self.id,       
                'active_model': 'master.invoice.line',
                'default_line_id': self.id
            } 
        }

    @api.onchange('quota_detail_id')
    def _onchange_quota_reverse_fill(self):
        if self.quota_detail_id:
            if not self.invoice_id.partner_id:
                self.invoice_id.partner_id = self.quota_detail_id.quota_id.partner_id
                self.invoice_id._onchange_partner()
            elif self.invoice_id.partner_id != self.quota_detail_id.quota_id.partner_id:
                self.quota_detail_id = False
                return {
                    'warning': {
                        'title': "Akses Ditolak",
                        'message': "Kuota yang Anda pilih bukan milik Importir di Header Invoice ini!"
                    }
                }
            self._check_balance_warning()

    @api.onchange('qty_invoice')
    def _check_balance_warning(self):
        if self.invoice_id.invoice_scope == 'partial':
            return
        if self.quota_detail_id and self.qty_invoice > self.quota_detail_id.remaining_quota:
            return {
                'warning': {
                    'title': "Kuota Tidak Cukup",
                    'message': f"PERINGATAN: Qty Invoice ({self.qty_invoice}) melebihi sisa saldo Kuota ({self.quota_detail_id.remaining_quota})!"
                }
            }
        
    @api.constrains('qty_invoice', 'parent_line_id')
    def _check_master_qty_limit(self):
        for line in self:
            if line.invoice_id.invoice_scope == 'partial' and line.parent_line_id:
                master_qty = line.parent_line_id.qty_invoice
                
                siblings = self.search([
                    ('parent_line_id', '=', line.parent_line_id.id),
                    ('invoice_id.state', '!=', 'cancel'),
                    ('id', '!=', line.id) 
                ])
                
                used_by_siblings = sum(siblings.mapped('qty_invoice'))
                total_proposed = used_by_siblings + line.qty_invoice
                
                if total_proposed > master_qty:
                    remaining = master_qty - used_by_siblings
                    raise ValidationError(
                        f"OVER LIMIT! Barang '{line.product_id.name}' melebihi kontrak Master Invoice.\n"
                        f"Total Master: {master_qty}\n"
                        f"Sudah Dipakai: {used_by_siblings}\n"
                        f"Sisa Tersedia: {remaining}\n"
                        f"Yang Anda Input: {line.qty_invoice}"
                    )
    # ... (kode field lainnya tetap sama) ...

    # =========================================================
    # DEBUGGING MODE: JEBAKAN UNTUK MELIHAT DATA
    # =========================================================
    @api.model
    def create(self, vals):
        # 1. Cetak Data Mentah ke Log
        print("\n" + "="*60)
        print(f">>> [DEBUG] CREATE DIPANGGIL di MasterInvoiceLine")
        print(f">>> [DEBUG] Data (vals) yang diterima: {vals}")
        
        # 2. Cek Spesifik apakah product_id ada?
        product_val = vals.get('product_id')
        print(f">>> [DEBUG] Nilai product_id: {product_val} (Tipe: {type(product_val)})")

        if 'product_id' not in vals:
            print(">>> [ALARM] Key 'product_id' HILANG total dari dictionary!")
        elif not product_val:
            print(">>> [ALARM] Key 'product_id' ada tapi KOSONG (False/None/0)!")
        else:
            print(">>> [INFO] Aman. product_id terisi.")
        
        print("="*60 + "\n")

        # 3. Validasi Keras di Python (Server Side)
        # Jika kosong, kita STOP disini dengan pesan error Python (bukan error SQL Database)
        if not vals.get('product_id'):
             raise ValidationError(
                 f"STOP!!! Data 'product_id' KOSONG saat masuk ke Server.\n"
                 f"Data lengkap yang diterima: {vals}\n"
                 "Kemungkinan Penyebab:\n"
                 "1. Field product_id tidak ada di XML (View).\n"
                 "2. Ada onchange yang menghapus value ini.\n"
                 "3. Masalah cache browser."
             )

        return super(MasterInvoiceLine, self).create(vals)