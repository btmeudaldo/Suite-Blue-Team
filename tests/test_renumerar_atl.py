#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pruebas unitarias para renumerar_atl.py y verificar_atl.py:
- Detección y renumeración de simuladores FSTD (ES-3A-099) conservando diseño y prefijo 'LOG '.
- Reemplazo quirúrgico OOXML sin corrupción (namespaces, mc:Ignorable, standalone="yes").
- Autorreparación de documentos con cabecera OOXML corrompida previamente.
- Verificación técnica de flota sin falsas discrepancias en simuladores.
"""

import os
import re
import shutil
import tempfile
import unittest
import zipfile

import renumerar_atl
import verificar_atl

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEQUENCIA_DIR = os.path.join(BASE_DIR, "Sequencia ATL")
SIM_BAK = os.path.join(SEQUENCIA_DIR, "FLIGHT DATA ES-3A-099.LOG0301-0400.docx.bak")
NNA_BAK = os.path.join(SEQUENCIA_DIR, "NNA. AIRCRAFT TECHNICAL LOG. Rev. 2.docx.bak")
OXV_BAK = os.path.join(SEQUENCIA_DIR, "OXV. AIRCRAFT TECHNICAL LOG. Rev. 2.docx.bak")


class TestRenumerarAtl(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self._orig_state_file = renumerar_atl.SECUENCIA_STATE_FILE
        renumerar_atl.SECUENCIA_STATE_FILE = os.path.join(self.tmpdir.name, "estado_secuencia_test.json")

    def tearDown(self):
        renumerar_atl.SECUENCIA_STATE_FILE = self._orig_state_file
        self.tmpdir.cleanup()

    def _copy_to_tmp(self, src_path, dest_name):
        dst = os.path.join(self.tmpdir.name, dest_name)
        shutil.copy2(src_path, dst)
        return dst

    def test_extraer_info_simulador(self):
        sim_copy = self._copy_to_tmp(SIM_BAK, "FLIGHT DATA ES-3A-099.LOG0301-0400.docx")
        info = renumerar_atl.extraer_info_documento(sim_copy)

        self.assertEqual(info["aeronave"], "ES-3A-099")
        self.assertTrue(info["es_simulador"])
        self.assertEqual(info["tipo"], "simulador")
        self.assertEqual(info["total_paginas"], 100)
        self.assertEqual(info["prefijo_detectado"], "LOG ")
        self.assertEqual(info["muestra_inicio"], "LOG 0301")
        self.assertEqual(info["muestra_fin"], "LOG 0400")
        self.assertEqual(info["siguiente_sugerido"], 401)

    def test_renumerar_simulador_preserva_xml_y_formato(self):
        sim_copy = self._copy_to_tmp(SIM_BAK, "FLIGHT DATA ES-3A-099.LOG0301-0400.docx")
        with zipfile.ZipFile(sim_copy, "r") as z:
            orig_xml = z.read("word/document.xml").decode("utf-8")
        orig_doc_tag = re.search(r"<w:document\b[^>]*>", orig_xml).group(0)

        # Probar con autodetect de prefijo (prefix=None) desde 401
        res = renumerar_atl.renumerar_documento(sim_copy, start_num=401, prefix=None, digits=4, backup=False)

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["paginas_procesadas"], 100)
        self.assertEqual(res["prefijo"], "LOG ")
        self.assertEqual(res["primer_registro"], "LOG 0401")
        self.assertEqual(res["ultimo_registro"], "LOG 0500")
        self.assertEqual(res["siguiente_sugerido"], 501)

        with zipfile.ZipFile(sim_copy, "r") as z:
            new_bytes = z.read("word/document.xml")
            # Debe conservar la compresión STORED en la imagen
            img_info = z.getinfo("word/media/image1.png")
            self.assertEqual(img_info.compress_type, zipfile.ZIP_STORED)

        renumerar_atl.validar_ooxml_documento(new_bytes)
        new_xml = new_bytes.decode("utf-8")
        self.assertTrue(new_xml.startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'))
        self.assertEqual(re.search(r"<w:document\b[^>]*>", new_xml).group(0), orig_doc_tag)

        # Verificar los 100 párrafos y que no se alteró FSTD TECHNICAL LOG / ES-3A-099 / ENTROL EN1000X
        spans = renumerar_atl._encontrar_spans_parrafos_log(new_bytes)
        self.assertEqual(len(spans), 100)
        self.assertEqual(spans[0][2], "LOG 0401")
        self.assertEqual(spans[-1][2], "LOG 0500")

        # Preserva formato tipográfico de "LOG" y los dígitos
        s0, e0, _ = spans[0]
        first_p_xml = new_bytes[s0:e0].decode("utf-8")
        self.assertIn('<w:w w:val="85"/>', first_p_xml)
        self.assertIn('<w:spacing w:val="-4"/>', first_p_xml)

        import xml.etree.ElementTree as ET
        plain_text = "".join(ET.fromstring(new_bytes).itertext())
        self.assertIn("FSTD TECHNICAL LOG", plain_text)
        self.assertIn("ES-3A-099", plain_text)
        self.assertIn("ENTROL EN1000X", plain_text)

    def test_renumerar_aviones_con_campos_page_y_seq(self):
        for bak_path, fname, exp_pref in [
            (NNA_BAK, "NNA. AIRCRAFT TECHNICAL LOG. Rev. 2.docx", "LOG B-"),
            (OXV_BAK, "OXV. AIRCRAFT TECHNICAL LOG. Rev. 2.docx", "LOG H-"),
        ]:
            copy_path = self._copy_to_tmp(bak_path, fname)
            res = renumerar_atl.renumerar_documento(copy_path, start_num=1701, prefix=None, digits=4, backup=False)
            self.assertEqual(res["paginas_procesadas"], 100)
            self.assertEqual(res["prefijo"], exp_pref)
            self.assertEqual(res["primer_registro"], f"{exp_pref}1701")
            self.assertEqual(res["ultimo_registro"], f"{exp_pref}1800")

            with zipfile.ZipFile(copy_path, "r") as z:
                doc_bytes = z.read("word/document.xml")
            renumerar_atl.validar_ooxml_documento(doc_bytes)
            spans = renumerar_atl._encontrar_spans_parrafos_log(doc_bytes)
            self.assertEqual(len(spans), 100)

    def test_reparar_cabecera_ooxml_sintetica_corrupta(self):
        corrupted = (
            b"<?xml version='1.0' encoding='utf-8'?>\n"
            b'<w:document xmlns:ns1="http://schemas.openxmlformats.org/markup-compatibility/2006" '
            b'xmlns:ns4="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
            b'xmlns:ns5="http://schemas.openxmlformats.org/drawingml/2006/main" '
            b'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            b'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
            b'ns1:Ignorable="w14 w15 w16se w16cid w16 wp14">'
            b'<w:body><w:p><w:r><w:t>ns1: texto intacto</w:t></w:r></w:p>'
            b'<ns4:anchor/><ns5:blip/></w:body></w:document>'
        )
        with self.assertRaises(ValueError):
            renumerar_atl.validar_ooxml_documento(corrupted)

        repaired, modified = renumerar_atl.reparar_cabecera_ooxml(corrupted)
        self.assertTrue(modified)
        renumerar_atl.validar_ooxml_documento(repaired)
        repaired_str = repaired.decode("utf-8")
        self.assertIn("<wp14:anchor/>", repaired_str)
        self.assertIn("<a:blip/>", repaired_str)
        # El texto dentro de <w:t> no debe corromperse por reemplazo ciego
        self.assertIn("<w:t>ns1: texto intacto</w:t>", repaired_str)

    def test_verificar_atl_simulador(self):
        sim_copy = self._copy_to_tmp(SIM_BAK, "FLIGHT DATA ES-3A-099.LOG0301-0400.docx")
        res = verificar_atl.verificar_atl_documento(sim_copy)
        self.assertEqual(res["status"], "simulador")
        self.assertTrue(res["es_valido"])
        self.assertTrue(res["es_simulador"])
        self.assertTrue(res["no_aplica_pnsn"])
        self.assertEqual(res["aeronave"], "ES-3A-099")
        self.assertEqual(res["total_paginas"], 100)


if __name__ == "__main__":
    unittest.main()
