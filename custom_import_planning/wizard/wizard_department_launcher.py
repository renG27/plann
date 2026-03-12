from odoo import models, fields, api, _

class ImportDepartmentLauncher(models.TransientModel):
    _name = 'import.department.launcher'
    _description = 'Launcher Menu Departemen Import & Marketing'

    menu_type = fields.Selection([
        ('invoice', 'Master Commercial Invoice'),
        ('vo', 'Request VO'),
        ('ls', 'Request LS'),
        ('approval', 'Approval Import'),
        ('monitoring', 'Monitoring Dokumen'),
        ('archive', 'Berkas Dokumen (Done)'),
        ('unified_request', 'Unified Request'),
        ('finance', 'Finance Department'),
        ('logistics', 'Logistics Department'),
    ], string="Menu Mode")

    # =========================================================
    # A. ACTIONS MARKETING - INVOICE (UPDATED)
    # =========================================================
    def action_open_invoice_realization(self):
        # [UPDATE] Menampilkan Invoice Anak (Partial & Realisasi)
        return self._open_view(
            'master.invoice', 
            'Realisasi & Partial Invoices (Anak)', 
            [('invoice_scope', 'in', ['partial', 'realization'])]
        )

    def action_open_invoice_non_partial(self):
        # 2. Non-Partial Invoice >> Master Invoice yg Non Partial (Sekali Kirim)
        return self._open_view('master.invoice', 'Non-Partial Invoices', 
                               [('invoice_scope', '=', 'one_time')])

    def action_open_invoice_master_partial(self):
        # 3. Master Invoice Partial >> Master Invoice Partial (Induk)
        return self._open_view('master.invoice', 'Master Invoice Partial (Induk)', 
                               [('invoice_scope', '=', 'master')])

    # (Button Siap Realisasi DIHAPUS sesuai request)

    # =========================================================
    # B. ACTIONS MARKETING - VO (TETAP)
    # =========================================================
    def action_open_vo_all(self):
        return self._open_view('import.request', 'All Request VO', [])

    def action_open_vo_partial(self):
        return self._open_view('import.request', 'VO Partial', 
                               [('shipment_type', '=', 'partial')])

    def action_open_vo_non_partial(self):
        return self._open_view('import.request', 'VO Non-Partial', 
                               [('shipment_type', '=', 'full')])

    # =========================================================
    # C. ACTIONS MARKETING - LS (TETAP)
    # =========================================================
    def action_open_ls_all(self):
        return self._open_view('import.request.ls', 'All Request LS', [])

    def action_open_ls_partial(self):
        # LS untuk Invoice Partial (Anak dari Master)
        return self._open_view('import.request.ls', 'LS Partial', 
                               [('invoice_scope', '=', 'partial')])

    def action_open_ls_non_partial(self):
        # LS untuk Invoice Non-Partial (Realisasi One Time)
        # JANGAN pakai '!=' partial, nanti Master & OneTime (Proforma) ikut muncul.
        return self._open_view('import.request.ls', 'LS Non-Partial (Realization)', 
                               [('invoice_scope', '=', 'realization')])
    
    # =========================================================
    # D. ACTIONS IMPORT DEPT - APPROVAL (TETAP)
    # =========================================================
    def action_open_validation_vo(self):
        return self._open_view('import.request', 'VO To Validate', 
                               [('state', 'in', ['submitted', 'checked'])])

    def action_open_validation_ls(self):
        return self._open_view('import.request.ls', 'LS To Validate', 
                               [('state', 'in', ['submitted', 'checked'])])
    
    def action_open_approval_vo(self):
        return self._open_view('import.request', 'VO To Approve', 
                               [('state', 'in', ['submission'])])

    def action_open_approval_ls(self):
        return self._open_view('import.request.ls', 'LS To Approve', 
                               [('state', 'in', ['submission'])])

    # =========================================================
    # E. MONITORING & ARSIP (TETAP)
    # =========================================================
    def action_monitor_vo_status(self):
        return self._open_view('import.request', 'Monitoring VO', [], group_by='state')

    def action_monitor_ls_status(self):
        return self._open_view('import.request.ls', 'Monitoring LS', [], group_by='state')

    def action_archive_vo_done(self):
        return self._open_view('import.request', 'Arsip VO (Done)', [('state', '=', 'done')])

    def action_archive_ls_done(self):
        return self._open_view('import.request.ls', 'Arsip LS (Done)', [('state', '=', 'done')])

    # --- HELPER FUNCTION (TETAP) ---
    def _open_view(self, model, name, domain, group_by=False):
        context = dict(self.env.context)
        if group_by:
            context[f'search_default_group_{group_by}'] = 1
            
        return {
            'name': name,
            'type': 'ir.actions.act_window',
            'res_model': model,
            'view_mode': 'tree,form',
            'domain': domain,
            'context': context,
            'target': 'current'
        }
    def action_monitor_complete_docs(self):
        # Menggunakan View Tree Khusus yang lengkap
        view_id = self.env.ref('custom_import_planning.view_import_request_ls_monitoring_tree', raise_if_not_found=False)
        
        return {
            'name': 'Monitoring Dokumen Lengkap',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.ls',
            'view_mode': 'tree,form',
            # Force load view tree spesifik
            'views': [(view_id.id if view_id else False, 'tree'), (False, 'form')],
            'domain': [],
            'context': {'search_default_group_by': 0}, # Tanpa Group By agar terlihat tabel penuh
            'target': 'current'
        }
    def action_monitor_bl_ready(self):
        return {
            'name': 'Monitoring BL Ready (Siap Pabean)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.planning.ls', # Pastikan ini nama model LS Anda
            'view_mode': 'tree,form',
            'domain': [('no_bl', '!=', False), ('no_bl', '!=', '')], # Logic: BL Tidak False & Tidak String Kosong
            'context': {'create': False}, # Monitoring biasanya tidak boleh Create baru
            'help': """
                <p class="o_view_nocontent_smiling_face">
                    Tidak ada dokumen dengan BL Ready.
                </p>
                <p>
                    Data akan muncul di sini jika Nomor BL di dokumen LS sudah diinput.
                </p>
            """
        }
    # =========================================================
    # FINANCE DEPARTMENT ACTIONS
    # =========================================================
    
    def action_open_finance_unbilled(self):
        """
        [UPDATED] Membuka Daftar BILLING yang Belum Lunas
        Target Model: import.finance
        Domain: Status Draft (Baru) atau Confirm (Menunggu Bayar)
        """
        return {
            'name': 'Billing: Menunggu Pembayaran',
            'type': 'ir.actions.act_window',
            'res_model': 'import.finance',  # <--- LANGSUNG BUKA BILLING
            'view_mode': 'tree,form',
            'domain': [('state','=','confirm')], # Cari yang belum Paid
            'context': {'create': False},
            'help': """<p class="o_view_nocontent_smiling_face">Tidak ada tagihan pending.</p>"""
        }

    def action_open_finance_paid(self):
        """
        [UPDATED] Membuka Daftar BILLING yang Sudah Lunas
        Target Model: import.finance
        Domain: Status Paid
        """
        return {
            'name': 'Billing: Sudah Lunas (History)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.finance', # <--- LANGSUNG BUKA BILLING
            'view_mode': 'tree,form',
            'domain': [('state', '=', 'paid')], # Cari yang statusnya Paid
            'context': {'create': False},
            'help': """<p class="o_view_nocontent_smiling_face">Belum ada history pembayaran.</p>"""
        }
    # =========================================================
    # LOGISTICS DEPARTMENT ACTIONS
    # =========================================================
    
    def action_open_logistics_destination(self):
        """ 1. Perekaman Tujuan (Level JOB) 
            Filter: Nopen Ada, tapi Alamat Pengiriman belum diset
        """
        return {
            'name': '1. Perekaman Tujuan Pengiriman',
            'type': 'ir.actions.act_window',
            'res_model': 'import.job',
            'view_mode': 'tree,form',
            # Logic: Nopen Tidak Kosong AND Delivery Address Kosong
            'domain': [
                ('nopen', '!=', False), 
                ('delivery_address', '=', False) # Asumsi ada field ini di Job
            ], 
            'context': {'create': False},
        }

    def action_open_logistics_gate_out(self):
        """ 2. Perekaman Gate Out (Level JOB)
            Logic: Tampilkan Job yang sudah SPPB/Lunas/Done,
            DI MANA masih ada minimal satu kontainer yang Tgl Gate Out-nya kosong.
        """
        return {
            'name': '2. Input Gate Out (Pilih Job)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.job',  # <--- Buka Job
            'view_mode': 'tree,form',
            'domain': [
                # Status Job Aman
                ('state', 'in', ['sppb', 'paid', 'done']), 
                # Masuk ke tabel anak (container_ids), cari yang date_gate_out-nya False
                ('container_ids.date_gate_out', '=', False) 
            ],
            'context': {'create': False},
        }

    def action_open_logistics_gate_in(self):
        """ 3. Perekaman Gate In (Level JOB)
            Logic: Tampilkan Job di mana ada kontainer yang 
            Sudah Gate Out TAPI Belum Gate In (Sedang di jalan).
        """
        return {
            'name': '3. Input Gate In (Pilih Job)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.job', # <--- Buka Job
            'view_mode': 'tree,form',
            'domain': [
                # Ada kontainer yang sudah keluar port
                ('container_ids.date_gate_out', '!=', False), 
                # TAPI kontainer tersebut belum sampai gudang
                ('container_ids.date_gate_in_dest', '=', False)
            ],
            'context': {'create': False},
        }

    def action_open_logistics_stripping(self):
        """ 4. Perekaman Pembongkaran (Level JOB)
            Logic: Tampilkan Job di mana ada kontainer yang
            Sudah Gate In TAPI Belum Stripping (Sedang antri bongkar).
        """
        return {
            'name': '4. Input Stripping (Pilih Job)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.job', # <--- Buka Job
            'view_mode': 'tree,form',
            'domain': [
                # Ada kontainer yang sudah sampai gudang
                ('container_ids.date_gate_in_dest', '!=', False), 
                # TAPI kontainer tersebut belum dibongkar
                ('container_ids.date_stripping', '=', False)
            ],
            'context': {'create': False},
        }