from odoo import models, fields, api

class ImportJob(models.Model):
    _inherit = 'import.job'
    
    # 1. LINK KE LS (Laporan Surveyor)
    # Gunakan ondelete='restrict' agar LS tidak bisa dihapus jika sudah jadi Job
    ls_id = fields.Many2one('import.request.ls', string='Referensi LS', readonly=True, ondelete='restrict')
    
    # 2. LINK KE COMMERCIAL INVOICE (Master Invoice)
    # Ini menjawab request Anda: "agar commercial invoice terhubung juga di job"
    commercial_invoice_id = fields.Many2one('master.invoice', string='Link Commercial Invoice', 
                                            readonly=True, help="Link ke dokumen Master Invoice di Planning")

    # === SMART BUTTON ACTION (Menuju LS) ===
    def action_view_source_ls(self):
        self.ensure_one()
        if not self.ls_id:
            return
        
        return {
            'name': 'Source LS',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.ls',
            'view_mode': 'form',
            'res_id': self.ls_id.id,
            'target': 'current',
        }

    # === SMART BUTTON ACTION (Menuju Invoice) ===
    def action_view_commercial_invoice(self):
        self.ensure_one()
        if not self.commercial_invoice_id:
            return
            
        return {
            'name': 'Commercial Invoice',
            'type': 'ir.actions.act_window',
            'res_model': 'master.invoice',
            'view_mode': 'form',
            'res_id': self.commercial_invoice_id.id,
            'target': 'current',
        }


class ImportJobLine(models.Model):
    _inherit = 'import.job.line'
    
    # 1. LINK KE LS LINE (Traceability per Baris)
    ls_line_id = fields.Many2one('import.request.ls.line', string='Ref Baris LS', readonly=True)

    # 2. KONVERSI (Agar Stok Gudang Valid)
    conversion_id = fields.Many2one('import.product.conversion', string='Standar Konversi', readonly=True)
    
    # 3. FIELD TAMBAHAN SPESIFIKASI (Jika Core tidak punya field ini)
    # Jika di Core sudah ditambahkan field basic seperti condition/brand, 
    # disini tidak perlu inherit lagi. Tapi jika di Core POLOS, wajib tambah disini.
    # Asumsi: Di Core sudah Anda tambahkan field 'condition', 'brand', dll.