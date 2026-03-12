from odoo import models, fields, api

class ImportRevisionWizard(models.TransientModel):
    _name = 'import.revision.wizard'
    _description = 'Wizard Alasan Revisi'

    reason = fields.Text(string='Alasan / Catatan Revisi', required=True)

    def action_confirm_revision(self):
        """ 
        Logic: 
        1. Ambil dokumen VO/LS yang sedang aktif.
        2. Post alasan ke Chatter (Log).
        3. Panggil method asli 'action_ask_revision' milik dokumen tersebut.
        """
        # Ambil Context (Model apa & ID berapa yang memanggil wizard ini)
        active_model = self._context.get('active_model')
        active_id = self._context.get('active_id')
        
        if active_model and active_id:
            # Cari record VO atau LS-nya
            record = self.env[active_model].browse(active_id)
            
            # 1. Post Pesan ke Chatter (Styling Merah agar terlihat jelas revisi)
            message_body = f"""
                <div style="background-color: #fff5f5; padding: 10px; border-left: 5px solid #d9534f;">
                    <strong>⚠️ PERMINTAAN REVISI</strong><br/>
                    <br/>
                    <strong>Catatan:</strong><br/>
                    {self.reason}
                </div>
            """
            record.message_post(body=message_body)
            
            # 2. Panggil Method Asli (State Change ada di sini)
            # Pastikan method action_ask_revision ada di model VO/LS
            if hasattr(record, 'action_ask_revision'):
                record.action_ask_revision()
                
        return {'type': 'ir.actions.act_window_close'}