from odoo import models, fields, api
from odoo.exceptions import ValidationError

class ImportQuotaDetail(models.Model):
    _name = 'import.quota.detail'
    _description = 'Detail Kuota per HS Code'
    _rec_name = 'hs_code'
    _order = 'end_date asc, id desc'

    quota_id = fields.Many2one('import.quota', string='Dokumen PI', required=True, ondelete='cascade')
    
    # === [UPDATE UX] FIELD JEMBATAN DARI HEADER ===
    partner_id = fields.Many2one(related='quota_id.partner_id', string='Importir', store=True)
    quota_name = fields.Char(related='quota_id.name', string='Nomor SK', store=True)
    end_date = fields.Date(related='quota_id.end_date', string='Berlaku Sampai', store=True)

    hs_code = fields.Char(string='HS Code', required=True, help="Pos Tarif (Misal: 7318.15.00)")
    
    # === [BARU] SATUAN RESMI KUOTA (Untuk Validasi) ===
    uom_id = fields.Many2one('import.reference', string='Satuan Resmi', 
                             domain=[('category', '=', 'uom')], required=True,
                             help="Satuan kuota sesuai yang tertulis di SK PI (Misal: KGM, TON)")

    total_quota = fields.Float('Kuota Awal', required=True, default=0.0, tracking=True)

    # Relasi ke VO Line (Existing)
    request_line_ids = fields.One2many('import.request.line', 'quota_detail_id', string='History Penggunaan')

    # === [NEW] RELASI KE MASTER INVOICE LINE (Untuk Estafet / Reservasi Awal) ===
    invoice_line_ids = fields.One2many('master.invoice.line', 'quota_detail_id', string='Reserved Invoices')

    # COMPUTED FIELDS (STORE=TRUE Agar bisa muncul di Monitoring View)
    booked_quota = fields.Float('Total Booking (VO)', compute='_compute_remaining', store=True)
    realized_quota = fields.Float('Total Realisasi (LS)', compute='_compute_remaining', store=True)
    
    # [NEW] Field Reservasi (Visual Only)
    reserved_quota = fields.Float('Reserved (Invoice)', compute='_compute_remaining', store=True,
                                  help="Kuota yang sedang dipegang oleh Master Invoice namun belum dibuatkan VO.")

    remaining_quota = fields.Float('Sisa Saldo', compute='_compute_remaining', store=True)
    usage_progress = fields.Float('Persentase', compute='_compute_remaining', store=True)
    realization_progress = fields.Float('Realisasi Fisik (%)', compute='_compute_remaining', store=True,
                                        help="Persentase kuota yang BENAR-BENAR sudah Final (LS Terbit).")
    # =========================================================
    # LOGIC PERHITUNGAN SALDO (PER HS CODE)
    # =========================================================
    @api.depends('total_quota', 
                 # Dependency VO (Existing)
                 'request_line_ids.qty_ceisa', 
                 'request_line_ids.request_id.state', 
                 'request_line_ids.ls_line_ids.qty_realization', 
                 'request_line_ids.ls_line_ids.ls_id.state',
                 'request_line_ids.request_id.ls_ids.is_last_ls',
                 'request_line_ids.request_id.ls_ids.state',
                 # Dependency Master Invoice (New - Estafet Logic)
                 'invoice_line_ids.qty_invoice',
                 'invoice_line_ids.invoice_id.state',       # Trigger saat Post/Cancel
                 'invoice_line_ids.invoice_id.request_id',  # Trigger saat Handover ke VO
                 'invoice_line_ids.invoice_id.invoice_scope') # Trigger tipe One-time/Master/Partial
    @api.depends('total_quota', 
                 # Dependency VO
                 'request_line_ids.qty_ceisa', 
                 'request_line_ids.request_id.state', 
                 'request_line_ids.ls_line_ids.qty_realization', 
                 'request_line_ids.ls_line_ids.ls_id.state',
                 'request_line_ids.request_id.ls_ids.is_last_ls',
                 'request_line_ids.request_id.ls_ids.state',
                 # Dependency Master Invoice
                 'invoice_line_ids.qty_invoice',
                 'invoice_line_ids.invoice_id.state',       
                 'invoice_line_ids.invoice_id.request_id',
                 'invoice_line_ids.invoice_id.invoice_scope') 
    def _compute_remaining(self):
        for rec in self:
            total_booked = 0.0
            total_realized = 0.0
            calculator_usage = 0.0 
            total_reserved = 0.0 

            # -------------------------------------------------------------
            # 1. HITUNG RESERVASI DARI MASTER INVOICE (ESTAFET START)
            # -------------------------------------------------------------
            # Syarat Invoice yang memotong kuota (Reserved):
            # a. Status POSTED
            # b. Belum punya pasangan VO (Jomblo)
            # c. Scope BUKAN 'partial' (Anak) DAN BUKAN 'realization' (Pelunasan/Selisih)
            
            valid_reserved_lines = rec.invoice_line_ids.filtered(
                lambda l: l.invoice_id.state == 'posted' and 
                          not l.invoice_id.request_id and 
                          l.invoice_id.invoice_scope not in ['partial', 'realization'] # [UPDATE FIX]
            )
            total_reserved = sum(valid_reserved_lines.mapped('qty_invoice'))

            # -------------------------------------------------------------
            # 2. HITUNG PENGGUNAAN DARI VO & LS (ESTAFET FINISH)
            # -------------------------------------------------------------
            vo_valid_states = ['submitted', 'in_progress', 'checked', 'submission', 'approved','done']
            ls_valid_states = ['approved', 'done']

            # Filter VO Line yang terhubung ke DETAIL INI (HS ini) & Status Header Valid
            valid_vo_lines = rec.request_line_ids.filtered(lambda l: l.request_id.state in vo_valid_states)

            # Grouping per Request Header untuk Cek Last LS
            unique_requests = valid_vo_lines.mapped('request_id')

            for req in unique_requests:
                # Ambil lines dalam 1 VO yang pakai HS ini
                lines_in_req = valid_vo_lines.filtered(lambda l: l.request_id == req)
                
                # A. Booking VO (Sum semua baris)
                sub_booked = sum(lines_in_req.mapped('qty_ceisa'))
                total_booked += sub_booked

                # B. Realisasi LS (Sum semua baris)
                sub_realized = 0.0
                for vo_line in lines_in_req:
                    valid_ls_children = vo_line.ls_line_ids.filtered(lambda child: child.ls_id.state in ls_valid_states)
                    sub_realized += sum(valid_ls_children.mapped('qty_realization'))
                
                total_realized += sub_realized

                # C. Logic Switching (Last LS)
                has_final_ls = req.ls_ids.filtered(lambda l: l.is_last_ls and l.state in ls_valid_states)
                
                if has_final_ls:
                    calculator_usage += sub_realized # Pakai Realisasi (Fakta)
                else:
                    calculator_usage += sub_booked   # Pakai Booking (Estimasi)

            # -------------------------------------------------------------
            # 3. FINAL SUMMARY
            # -------------------------------------------------------------
            rec.booked_quota = total_booked
            rec.realized_quota = total_realized
            rec.reserved_quota = total_reserved 
            
            # RUMUS: Total Awal - (Pemakaian Real + Reservasi Invoice)
            rec.remaining_quota = rec.total_quota - (calculator_usage + total_reserved)
            
            if rec.total_quota > 0:
                rec.usage_progress = ((calculator_usage + total_reserved) / rec.total_quota) * 100
                rec.realization_progress = (total_realized / rec.total_quota) * 100
            else:
                rec.usage_progress = 0.0
                rec.realization_progress = 0.0

    # =========================================================
    # [FIX] METHOD INI WAJIB ADA DI DETAIL AGAR TOMBOL MONITORING JALAN
    # =========================================================
    def action_view_usage_history(self):
        """Membuka history penggunaan KHUSUS untuk HS Code ini saja"""
        self.ensure_one()
        tree_view_id = self.env.ref('custom_import_planning.view_quota_history_line_tree').id
        
        return {
            'name': f'History: {self.hs_code} ({self.quota_name})',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.line',
            'view_mode': 'tree,form',
            'views': [(tree_view_id, 'tree'), (False, 'form')], 
            'domain': [('quota_detail_id', '=', self.id)], 
            'context': {
                'create': False, 
                'edit': False,
                'search_default_group_by_req': 1 
            },
        }

    # =========================================================
    # ACTION SELECT (DIPANGGIL DARI POP-UP) [UNIVERSAL LOGIC]
    # =========================================================
    def action_select_this_quota(self):
        """
        Method ini sekarang Universal.
        Bisa dipanggil dari VO Line, Invoice Line (Lama), atau Master Invoice Line (Baru).
        """
        self.ensure_one()
        line_id = self.env.context.get('active_line_id')
        active_model = self.env.context.get('active_model') 

        if not line_id or not active_model:
            return {'type': 'ir.actions.act_window_close'}

        # ---------------------------------------------------------
        # SKENARIO 1: DIPANGGIL DARI MASTER INVOICE (NEW)
        # ---------------------------------------------------------
        if active_model == 'master.invoice.line':
            line = self.env['master.invoice.line'].browse(line_id)
            
            line.write({'quota_detail_id': self.id})
            
            if not line.invoice_id.partner_id:
                line.invoice_id.write({'partner_id': self.quota_id.partner_id.id})
                
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'params': {
                        'title': 'Importir Terisi Otomatis',
                        'message': f"Invoice Header diset untuk: {self.quota_id.partner_id.name}",
                        'type': 'success',
                        'sticky': False,
                        'next': {'type': 'ir.actions.act_window_close'}
                    }
                }

        # ---------------------------------------------------------
        # SKENARIO 2: DIPANGGIL DARI VO (REQUEST)
        # ---------------------------------------------------------
        elif active_model == 'import.request.line':
            line = self.env['import.request.line'].browse(line_id)
            line.write({'quota_detail_id': self.id})

            if not line.request_id.partner_id:
                line.request_id.write({'partner_id': self.quota_id.partner_id.id})
                
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'params': {
                        'title': 'Importir Terkunci',
                        'message': f"Dokumen VO otomatis diset untuk: {self.quota_id.partner_id.name}",
                        'type': 'success',
                        'sticky': False,
                        'next': {'type': 'ir.actions.act_window_close'}
                    }
                }

        # ---------------------------------------------------------
        # SKENARIO 3: DIPANGGIL DARI INVOICE LAMA (LEGACY)
        # ---------------------------------------------------------
        elif active_model == 'import.invoice.line':
            line = self.env['import.invoice.line'].browse(line_id)
            line.write({'quota_detail_id': self.id})
            
            if not line.invoice_id.partner_id:
                line.invoice_id.write({'partner_id': self.quota_id.partner_id.id})
                
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'params': {
                        'title': 'Importir Terisi Otomatis',
                        'message': f"Invoice Header diset untuk: {self.quota_id.partner_id.name}",
                        'type': 'success',
                        'sticky': False,
                        'next': {'type': 'ir.actions.act_window_close'}
                    }
                }

        return {'type': 'ir.actions.act_window_close'}


class ImportQuota(models.Model):
    _name = 'import.quota'
    _description = 'Master Persetujuan Impor (PI)'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char('Nomor SK (PI)', required=True, tracking=True)
    
    partner_id = fields.Many2one('import.partner', string='Importir', 
                                 domain=[('type', '=', 'importir')], 
                                 required=True, tracking=True)
    
    description = fields.Char(string='Uraian Barang (SK)', 
                              help="Deskripsi umum barang sesuai yang tertulis di SK PI")

    doc_date = fields.Date('Tanggal SK', required=True, default=fields.Date.context_today,
                           help="Tanggal surat terbit. Digunakan untuk menentukan PI mana yang paling aktif (Revisi Terbaru).")

    start_date = fields.Date('Berlaku Mulai', required=True)
    end_date = fields.Date('Berlaku Sampai', required=True)
    
    evidence_file = fields.Binary(string='Bukti Fisik SK', attachment=True)
    evidence_filename = fields.Char(string='Nama File')
    
    is_active_quota = fields.Boolean(string='Status Aktif', compute='_compute_active_status', store=True)

    detail_ids = fields.One2many('import.quota.detail', 'quota_id', string='Rincian HS Code')
    product_ids = fields.One2many('import.quota.product', 'quota_id', string='Daftar Produk')

    history_count = fields.Integer(compute='_compute_history_count')

    def _compute_history_count(self):
        for rec in self:
            rec.history_count = sum(len(d.request_line_ids) for d in rec.detail_ids)

    # =========================================================
    # LOGIC AKTIF (KING OF THE HILL / SUPERSEDE)
    # =========================================================
    @api.depends('start_date', 'end_date', 'doc_date', 'evidence_file', 'detail_ids.remaining_quota', 'partner_id')
    def _compute_active_status(self):
        for rec in self:
            today = fields.Date.context_today(rec)
            
            basic_conditions = False
            if rec.start_date and rec.end_date and rec.doc_date:
                in_date_range = rec.start_date <= today <= rec.end_date
                has_file = bool(rec.evidence_file) 
                has_quota = any(d.remaining_quota > 0 for d in rec.detail_ids)
                basic_conditions = in_date_range and has_file and has_quota
            
            if not basic_conditions:
                rec.is_active_quota = False
                continue

            # LOGIC "SINGLE ACTIVE VERSION"
            domain = [
                ('partner_id', '=', rec.partner_id.id),
                ('doc_date', '!=', False),
            ]
            
            if isinstance(rec.id, int):
                domain.append(('id', '!=', rec.id))
            
            newer_doc = self.search_count(domain + [('doc_date', '>', rec.doc_date)])
            
            if newer_doc > 0:
                rec.is_active_quota = False
            else:
                rec.is_active_quota = True

    @api.model_create_multi
    def create(self, vals_list):
        records = super(ImportQuota, self).create(vals_list)
        records._trigger_recompute_siblings()
        return records

    def write(self, vals):
        res = super(ImportQuota, self).write(vals)
        if 'doc_date' in vals or 'partner_id' in vals:
            self._trigger_recompute_siblings()
        return res

    def _trigger_recompute_siblings(self):
        for rec in self:
            siblings = self.search([
                ('partner_id', '=', rec.partner_id.id),
                ('id', '!=', rec.id)
            ])
            siblings._compute_active_status()

    # =========================================================
    # ACTIONS
    # =========================================================

    def action_generate_products(self):
        self.ensure_one()
        all_hs = self.detail_ids.mapped('hs_code')
        if not all_hs:
            raise ValidationError("Mohon isi Rincian HS Code terlebih dahulu sebelum menarik produk.")

        matching_products = self.env['import.product'].search([
            ('hs_code', 'in', all_hs)
        ])
        
        existing_pids = self.product_ids.mapped('product_id.id')
        new_lines = []
        
        for prod in matching_products:
            if prod.id not in existing_pids:
                new_lines.append((0, 0, {
                    'product_id': prod.id,
                    'is_excluded': False
                }))
        
        if new_lines:
            self.product_ids = new_lines
        else:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Info',
                    'message': 'Tidak ditemukan produk baru yang sesuai dengan HS Code terdaftar.',
                    'type': 'warning',
                    'sticky': False,
                }
            }

    def action_view_usage_history(self):
        self.ensure_one()
        detail_ids = self.detail_ids.ids
        tree_view_id = self.env.ref('custom_import_planning.view_quota_history_line_tree').id
        
        return {
            'name': 'History Penggunaan Kuota (All HS)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.line',
            'view_mode': 'tree,form',
            'views': [(tree_view_id, 'tree'), (False, 'form')], 
            'domain': [('quota_detail_id', 'in', detail_ids)],
            'context': {
                'create': False, 
                'edit': False,
                'search_default_group_by_req': 1 
            },
        }

    def action_force_recompute(self):
        for rec in self:
            rec.detail_ids._compute_remaining()
            rec._compute_active_status()
        
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Recompute Selesai',
                'message': 'Data saldo berhasil dihitung ulang.',
                'type': 'success',
                'sticky': False,
            }
        }

class ImportQuotaProduct(models.Model):
    _name = 'import.quota.product'
    _description = 'Detail Produk pada Kuota'

    quota_id = fields.Many2one('import.quota', string='Quota Ref', ondelete='cascade')
    product_id = fields.Many2one('import.product', string='Produk', required=True)
    product_hs_code = fields.Char(related='product_id.hs_code', string='HS (Produk)', readonly=True)
    is_excluded = fields.Boolean(string='Exclude?', default=False, 
                                 help="Centang jika produk ini DILARANG menggunakan kuota ini.")