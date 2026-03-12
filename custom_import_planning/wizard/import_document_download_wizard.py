import base64
import io
import zipfile
from odoo import models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools.pdf import PdfFileReader, PdfFileWriter 

class ImportDocumentDownloadWizard(models.TransientModel):
    _name = 'import.document.download.wizard'
    _description = 'Wizard Download Dokumen (Universal)'

    mode = fields.Selection([
        ('zip', 'Archive (ZIP) - Semua File'),
        ('merge', 'Merge PDF - Khusus PDF (Auto Resize A4)')
    ], string='Metode Download', default='zip', required=True)

    line_ids = fields.One2many('import.document.download.line', 'wizard_id', string='Files')

    result_file = fields.Binary('Result File', readonly=True)
    result_filename = fields.Char('Result Filename', readonly=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        context = self.env.context
        active_ids = context.get('active_ids')
        active_model = context.get('active_model')

        if not active_ids or not active_model:
            return res

        lines = []
        source_records = self.env[active_model].browse(active_ids)

        for record in source_records:
            # Tentukan Field Dokumen berdasarkan Model
            docs = None
            if active_model == 'import.request':
                docs = record.doc_ids
            elif active_model == 'import.request.ls':
                docs = record.ceisa_doc_ids 
            
            if not docs:
                continue

            # Loop Dokumen & Masukkan ke Tabel Wizard
            for doc in docs.filtered(lambda d: d.file_upload):
                t_name = doc.type_id.name if hasattr(doc, 'type_id') and doc.type_id else 'Doc'
                
                lines.append((0, 0, {
                    'source_ref': record.name,
                    'doc_no': doc.doc_no or '',       # Kita simpan No Dokumen asli di sini
                    'doc_type': t_name,               # Kita simpan Tipe Dokumen (Commercial/Proforma dll)
                    'file_name': doc.file_name,
                    'file_upload': doc.file_upload,
                }))

        res['line_ids'] = lines
        return res

    def _get_sanitized_filename_zip(self, line):
        """Untuk ZIP: Nama file per dokumen tetap detail"""
        original_name = line.file_name or 'unknown.bin'
        if '.' in original_name:
            ext = '.' + original_name.rsplit('.', 1)[1]
        else:
            ext = ''

        clean_no = ""
        if line.doc_no:
            clean_no = line.doc_no.replace('/', '_').replace('\\', '_').replace(':', '-')

        if clean_no:
            new_name = f"{line.doc_type}_{clean_no}{ext}"
        else:
            name_part = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name
            new_name = f"{line.doc_type}_{name_part}{ext}"
            
        return new_name

    def _merge_and_resize_to_a4(self, pdf_bytes_list):
        writer = PdfFileWriter()
        A4_WIDTH = 595.27
        A4_HEIGHT = 841.89

        for pdf_content in pdf_bytes_list:
            try:
                reader = PdfFileReader(io.BytesIO(pdf_content), strict=False)
                for page in reader.pages:
                    curr_w = float(page.mediaBox.getWidth())
                    curr_h = float(page.mediaBox.getHeight())
                    scale = min(A4_WIDTH / curr_w, A4_HEIGHT / curr_h)
                    page.scaleBy(scale)
                    page.mediaBox.lowerLeft = (0, 0)
                    page.mediaBox.upperRight = (A4_WIDTH, A4_HEIGHT)
                    writer.addPage(page)
            except Exception:
                continue

        output_stream = io.BytesIO()
        writer.write(output_stream)
        return output_stream.getvalue()

    def action_download(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("Tidak ada dokumen yang dipilih."))

        # === SKENARIO 1: ZIP ===
        if self.mode == 'zip':
            # Logic Nama ZIP Biasa (Berdasarkan Source Ref Pertama)
            first_source = self.line_ids[0].source_ref
            unique_sources = set(self.line_ids.mapped('source_ref'))
            if len(unique_sources) > 1:
                 base_name = "Batch_Documents"
            else:
                 base_name = f"Docs_{first_source}"

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zip_file:
                used_names = {}
                for line in self.line_ids:
                    filename = self._get_sanitized_filename_zip(line)
                    if len(unique_sources) > 1:
                        filename = f"[{line.source_ref}] {filename}"

                    if filename in used_names:
                        used_names[filename] += 1
                        name_part, ext_part = filename.rsplit('.', 1) if '.' in filename else (filename, '')
                        filename = f"{name_part}_{used_names[filename]}{ext_part}"
                    else:
                        used_names[filename] = 0

                    file_content = base64.b64decode(line.file_upload)
                    zip_file.writestr(filename, file_content)

            filename = f"{base_name}.zip"
            mimetype = 'application/zip'
            final_content = base64.b64encode(buffer.getvalue())

        # === SKENARIO 2: MERGE PDF (LOGIKA BARU - SCAN ISI DOKUMEN) ===
        else:
            pdf_bytes_list = []
            doc_types_found = []
            
            # Variabel untuk menampung kandidat Nama Depan
            found_commercial_no = False
            found_proforma_no = False
            
            # Kita perlu loop untuk 2 tujuan: Ambil konten PDF & Scan Nomor
            for line in self.line_ids:
                # 1. Kumpulkan PDF
                if not line.file_name or not line.file_name.lower().endswith('.pdf'):
                    continue
                pdf_bytes_list.append(base64.b64decode(line.file_upload))
                
                # 2. Catat Tipe Dokumen (Untuk Suffix)
                if line.doc_type and line.doc_type not in doc_types_found:
                    doc_types_found.append(line.doc_type)

                # 3. SCANNING NOMOR INVOICE (Untuk Prefix)
                # Pastikan case-insensitive (huruf besar/kecil tidak masalah)
                line_type_lower = line.doc_type.lower() if line.doc_type else ''
                
                if 'commercial invoice' in line_type_lower and line.doc_no:
                    found_commercial_no = line.doc_no
                
                if 'proforma invoice' in line_type_lower and line.doc_no:
                    found_proforma_no = line.doc_no

            if not pdf_bytes_list:
                raise UserError(_("Tidak ada file PDF untuk digabungkan."))

            # --- PROSES MERGE ---
            merged_content = self._merge_and_resize_to_a4(pdf_bytes_list)
            
            # --- PENYUSUNAN NAMA FILE ---
            
            # A. TENTUKAN PREFIX (Kepala)
            prefix = "Unknown"
            
            # Prioritas 1: Commercial Invoice
            if found_commercial_no:
                prefix = found_commercial_no
            # Prioritas 2: Proforma Invoice
            elif found_proforma_no:
                prefix = found_proforma_no
            # Prioritas 3: Fallback ke Nama VO/LS (Source Ref)
            else:
                # Ambil source ref dari baris pertama saja
                unique_sources = list(set(self.line_ids.mapped('source_ref')))
                if len(unique_sources) == 1:
                    prefix = unique_sources[0]
                else:
                    prefix = "Batch_Merge"

            # Sanitasi Prefix (Ganti / jadi _)
            prefix = prefix.replace('/', '_').replace('\\', '_').replace(':', '-')

            # B. TENTUKAN SUFFIX (Ekor - Gabungan Tipe)
            # Contoh: Invoice_Packing List_BL
            suffix = "_".join(doc_types_found)
            
            # C. RAKIT FINAL
            filename = f"{prefix}_{suffix}.pdf"
            # ----------------------------------

            mimetype = 'application/pdf'
            final_content = base64.b64encode(merged_content)

        self.write({'result_file': final_content, 'result_filename': filename})

        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/?model=import.document.download.wizard&id={self.id}&field=result_file&filename_field=result_filename&download=true&filename={filename}',
            'target': 'self',
        }

class ImportDocumentDownloadLine(models.TransientModel):
    _name = 'import.document.download.line'
    _description = 'Line Sementara Download Dokumen'

    wizard_id = fields.Many2one('import.document.download.wizard')
    
    source_ref = fields.Char('Source')      # VO-001
    doc_type = fields.Char('Type')          # Invoice / BL
    doc_no = fields.Char('Doc No')          # No Dokumen Asli (Penting untuk Scan)
    
    file_name = fields.Char('Filename Asli')
    file_upload = fields.Binary('File Content')