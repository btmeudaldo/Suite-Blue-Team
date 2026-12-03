import ast
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import openpyxl

import vuelos_excel_service


class VuelosExcelContinuoTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

    def test_headers_blocks_ok_cancelled_and_individual_rows(self):
        records = [
            {
                "registration": "EC-OKC",
                "info": "GCTS-GCTS",
                "scheduledHoursFormatted": "02:30",
                "flownHoursFormatted": "02:30",
                "deviationMinutes": 0,
                "deviationHoursFormatted": "00:00",
                "isCancelled": False,
                "status": "ON_TIME",
                "instructorDisplay": "ZAMAN",
                "studentDisplay": "FFRES",
            },
            {
                "registration": "EC-NNX",
                "info": "GCTS-GCFV",
                "scheduledHoursFormatted": "02:00",
                "flownHoursFormatted": "02:40",
                "deviationMinutes": 40,
                "deviationHoursFormatted": "+00:40",
                "isCancelled": False,
                "status": "DELAYED",
                "instructorDisplay": "GMART",
                "studentDisplay": "MDASI",
            },
            {
                "registration": "EC-NNA",
                "info": "GCXO-GCXO",
                "scheduledHoursFormatted": "02:00",
                "flownHoursFormatted": "01:55",
                "deviationMinutes": -5,
                "deviationHoursFormatted": "-00:05",
                "isCancelled": False,
                "status": "EARLY",
                "instructorDisplay": "APEMO",
                "studentDisplay": "EHERN",
            },
            {
                "registration": "EC-OKM",
                "info": "Student unavailable",
                "scheduledHoursFormatted": "04:00",
                "flownHoursFormatted": "00:00",
                "deviationMinutes": 0,
                "deviationHoursFormatted": "00:00",
                "isCancelled": True,
                "status": "CANCELLED",
                "instructorDisplay": "ZAMAN",
                "studentDisplay": "TSIVE",
            },
        ]

        result = vuelos_excel_service.append_day_to_master_excel(
            report_date="01-12-2026",
            records=records,
            downloads_dir=self.temporary.name,
        )

        self.assertEqual(result["rows_added"], 4)
        self.assertEqual(result["total_rows"], 4)

        wb = openpyxl.load_workbook(result["path"])
        ws = wb[vuelos_excel_service.SHEET_NAME]
        rows = list(ws.iter_rows(values_only=True))

        self.assertEqual(rows[0], tuple(vuelos_excel_service.HEADERS))
        # Sin consolidación de linkedGroupId: 1 banda separadora del día + 4 filas de datos
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[1], ("Martes 01/12/2026", None, None, None, None, None, None, None))
        self.assertEqual(len(ws.merged_cells.ranges), 0)
        self.assertEqual(ws.auto_filter.ref, "A1:H6")
        self.assertEqual(ws.cell(row=2, column=1).alignment.horizontal, "centerContinuous")

        by_reg = {r[1]: r for r in rows[2:]}
        self.assertEqual(by_reg["EC-OKC"], ("01/12/2026", "EC-OKC", "GCTS-GCTS", "02:30", "02:30", "BLOCKS OK", "ZAMAN", "FFRES"))
        self.assertEqual(by_reg["EC-NNX"], ("01/12/2026", "EC-NNX", "GCTS-GCFV", "02:00", "02:40", "+00:40", "GMART", "MDASI"))
        self.assertEqual(by_reg["EC-NNA"], ("01/12/2026", "EC-NNA", "GCXO-GCXO", "02:00", "01:55", "-00:05", "APEMO", "EHERN"))
        self.assertEqual(by_reg["EC-OKM"], ("01/12/2026", "EC-OKM", "Student unavailable", "04:00", "—", "CANCELADO", "ZAMAN", "TSIVE"))

    def test_empty_or_arrow_only_route_leaves_info_cell_blank(self):
        records = [
            {
                "registration": "EC-NNX",
                "info": " -> ",
                "scheduledHoursFormatted": "02:00",
                "flownHoursFormatted": "02:00",
                "deviationMinutes": 0,
                "instructorDisplay": "GMART",
                "studentDisplay": "MDASI",
            },
            {
                "registration": "EC-OKC",
                "info": "—",
                "scheduledHoursFormatted": "01:30",
                "flownHoursFormatted": "01:30",
                "deviationMinutes": 0,
                "instructorDisplay": "APEMO",
                "studentDisplay": "LANSO",
            },
        ]
        res = vuelos_excel_service.append_day_to_master_excel(
            report_date="02-12-2026",
            records=records,
            downloads_dir=self.temporary.name,
        )
        wb = openpyxl.load_workbook(res["path"])
        ws = wb[vuelos_excel_service.SHEET_NAME]
        data_rows = list(ws.iter_rows(min_row=3, values_only=True))
        self.assertEqual(data_rows[0][2], None)
        self.assertEqual(data_rows[1][2], None)

    def test_linked_group_merges_programado_and_desvio_only_option_a_and_preserves_on_append(self):
        day_linked = [
            {
                "registration": "EC-NNX",
                "info": "GCTS-GCFV",
                "scheduledMinutes": 360,
                "scheduledHoursFormatted": "06:00",
                "flownMinutes": 140,
                "flownHoursFormatted": "02:20",
                "deviationMinutes": 5,
                "deviationHoursFormatted": "+00:05",
                "instructorDisplay": "",
                "studentDisplay": "MDASI",
                "linkedGroupId": "grp-tb",
                "linkedGroupTotalScheduledMinutes": 360,
                "linkedGroupTotalFlownMinutes": 365,
                "linkedGroupDeviationMinutes": 5,
            },
            {
                "registration": "EC-NNX",
                "info": "GCFV-GCGM",
                "scheduledMinutes": 0,
                "scheduledHoursFormatted": "00:00",
                "flownMinutes": 140,
                "flownHoursFormatted": "02:20",
                "deviationMinutes": 140,
                "deviationHoursFormatted": "+02:20",
                "instructorDisplay": "EMASC",
                "studentDisplay": "MDASI",
                "linkedGroupId": "grp-tb",
                "linkedGroupTotalScheduledMinutes": 360,
                "linkedGroupTotalFlownMinutes": 365,
                "linkedGroupDeviationMinutes": 5,
            },
            {
                "registration": "EC-NNX",
                "info": "GCGM-GCTS",
                "scheduledMinutes": 0,
                "scheduledHoursFormatted": "00:00",
                "flownMinutes": 85,
                "flownHoursFormatted": "01:25",
                "deviationMinutes": 0,
                "deviationHoursFormatted": "00:00",
                "instructorDisplay": "",
                "studentDisplay": "MDASI",
                "linkedGroupId": "grp-tb",
                "linkedGroupTotalScheduledMinutes": 360,
                "linkedGroupTotalFlownMinutes": 365,
                "linkedGroupDeviationMinutes": 5,
            },
            {
                "registration": "EC-OKC",
                "info": "GCTS-GCXO",
                "scheduledMinutes": 180,
                "scheduledHoursFormatted": "03:00",
                "flownMinutes": 90,
                "flownHoursFormatted": "01:30",
                "deviationMinutes": 0,
                "deviationHoursFormatted": "00:00",
                "instructorDisplay": "APEMO",
                "studentDisplay": "LANSO",
                "linkedGroupId": "grp-ok",
                "linkedGroupTotalScheduledMinutes": 180,
                "linkedGroupTotalFlownMinutes": 180,
                "linkedGroupDeviationMinutes": 0,
            },
            {
                "registration": "EC-OKC",
                "info": "GCXO-GCTS",
                "scheduledMinutes": 0,
                "scheduledHoursFormatted": "00:00",
                "flownMinutes": 90,
                "flownHoursFormatted": "01:30",
                "deviationMinutes": 0,
                "deviationHoursFormatted": "00:00",
                "instructorDisplay": "APEMO",
                "studentDisplay": "LANSO",
                "linkedGroupId": "grp-ok",
                "linkedGroupTotalScheduledMinutes": 180,
                "linkedGroupTotalFlownMinutes": 180,
                "linkedGroupDeviationMinutes": 0,
            },
        ]

        res1 = vuelos_excel_service.append_day_to_master_excel(
            report_date="02-12-2026",
            records=day_linked,
            downloads_dir=self.temporary.name,
        )
        self.assertEqual(res1["rows_added"], 5)
        self.assertEqual(res1["total_rows"], 5)

        wb = openpyxl.load_workbook(res1["path"])
        ws = wb[vuelos_excel_service.SHEET_NAME]
        merged = {str(r) for r in ws.merged_cells.ranges}
        # Opción A: solo columnas D (Programado) y F (Desvío) combinadas por grupo
        self.assertIn("D3:D5", merged)
        self.assertIn("F3:F5", merged)
        self.assertIn("D6:D7", merged)
        self.assertIn("F6:F7", merged)
        self.assertEqual(len(merged), 4)

        # Verificar los valores de los 3 tramos EC-NNX y propagación de Instructor/Alumno sin combinar
        self.assertEqual(ws["C3"].value, "GCTS-GCFV")
        self.assertEqual(ws["D3"].value, "06:00")
        self.assertEqual(ws["E3"].value, "02:20")
        self.assertEqual(ws["F3"].value, "+00:05")
        self.assertEqual(ws["G3"].value, "EMASC")
        self.assertEqual(ws["H3"].value, "MDASI")

        self.assertEqual(ws["C4"].value, "GCFV-GCGM")
        self.assertEqual(ws["E4"].value, "02:20")
        self.assertEqual(ws["G4"].value, "EMASC")
        self.assertEqual(ws["H4"].value, "MDASI")

        self.assertEqual(ws["C5"].value, "GCGM-GCTS")
        self.assertEqual(ws["E5"].value, "01:25")
        self.assertEqual(ws["G5"].value, "EMASC")
        self.assertEqual(ws["H5"].value, "MDASI")

        # Grupo BLOCKS OK
        self.assertEqual(ws["D6"].value, "03:00")
        self.assertEqual(ws["F6"].value, "BLOCKS OK")

        # Añadir un nuevo día (03-12-2026) y comprobar que las fusiones del 02-12-2026 se conservan intactas
        day_next = [{
            "registration": "EC-NNA",
            "info": "GCXO-GCXO",
            "scheduledMinutes": 120,
            "scheduledHoursFormatted": "02:00",
            "flownMinutes": 120,
            "flownHoursFormatted": "02:00",
            "deviationMinutes": 0,
            "instructorDisplay": "LARTE",
            "studentDisplay": "VPERE",
        }]
        res2 = vuelos_excel_service.append_day_to_master_excel(
            report_date="03-12-2026",
            records=day_next,
            downloads_dir=self.temporary.name,
        )
        self.assertEqual(res2["total_rows"], 6)

        wb2 = openpyxl.load_workbook(res2["path"])
        ws2 = wb2[vuelos_excel_service.SHEET_NAME]
        merged2 = {str(r) for r in ws2.merged_cells.ranges}
        # 03/12 arriba (fila 2 banner, fila 3 vuelo), luego 02/12 (fila 4 banner, filas 5-7 EC-NNX, filas 8-9 EC-OKC)
        self.assertEqual(ws2["A2"].value, "Jueves 03/12/2026")
        self.assertEqual(ws2["A4"].value, "Miércoles 02/12/2026")
        self.assertIn("D5:D7", merged2)
        self.assertIn("F5:F7", merged2)
        self.assertIn("D8:D9", merged2)
        self.assertIn("F8:F9", merged2)
        self.assertEqual(ws2["D5"].value, "06:00")
        self.assertEqual(ws2["F5"].value, "+00:05")
        self.assertEqual(ws2["G5"].value, "EMASC")
        self.assertEqual(ws2["G7"].value, "EMASC")
        self.assertEqual(ws2["F8"].value, "BLOCKS OK")

    def test_append_multiple_days_and_idempotent_reexport(self):
        day1 = [
            {
                "registration": "EC-OKC",
                "info": "GCTS-GCTS",
                "scheduledHoursFormatted": "02:00",
                "flownHoursFormatted": "02:00",
                "deviationMinutes": 0,
                "instructorDisplay": "APEMO",
                "studentDisplay": "LANSO",
            }
        ]
        day2 = [
            {
                "registration": "EC-NNX",
                "info": "GCTS-GCHI",
                "scheduledHoursFormatted": "03:00",
                "flownHoursFormatted": "03:10",
                "deviationMinutes": 10,
                "deviationHoursFormatted": "+00:10",
                "instructorDisplay": "GMART",
                "studentDisplay": "MDASI",
            }
        ]

        vuelos_excel_service.append_day_to_master_excel("02-12-2026", day2, downloads_dir=self.temporary.name)
        res = vuelos_excel_service.append_day_to_master_excel("01-12-2026", day1, downloads_dir=self.temporary.name)
        self.assertEqual(res["total_rows"], 2)

        # Re-exportar día 01-12-2026 corregido: no debe duplicar ni borrar el día 02-12-2026
        day1_updated = [
            {
                "registration": "EC-OKC",
                "info": "GCTS-GCTS",
                "scheduledHoursFormatted": "02:00",
                "flownHoursFormatted": "02:05",
                "deviationMinutes": 5,
                "deviationHoursFormatted": "+00:05",
                "instructorDisplay": "APEMO",
                "studentDisplay": "LANSO",
            }
        ]
        res2 = vuelos_excel_service.append_day_to_master_excel("01/12/2026", day1_updated, downloads_dir=self.temporary.name)
        self.assertEqual(res2["rows_added"], 1)
        self.assertEqual(res2["total_rows"], 2)

        wb = openpyxl.load_workbook(res2["path"])
        ws = wb[vuelos_excel_service.SHEET_NAME]
        all_rows = list(ws.iter_rows(min_row=2, values_only=True))
        # 2 bandas de fecha + 2 filas de vuelo = 4 filas tras cabecera, sin celdas combinadas
        self.assertEqual(len(all_rows), 4)
        self.assertEqual(len(ws.merged_cells.ranges), 0)
        self.assertEqual(ws.auto_filter.ref, "A1:H5")
        # Ordenado con fecha más reciente arriba: banda + vuelo 02/12/2026, luego banda + vuelo 01/12/2026
        self.assertEqual(all_rows[0][0], "Miércoles 02/12/2026")
        self.assertEqual(all_rows[1][0], "02/12/2026")
        self.assertEqual(all_rows[1][5], "+00:10")
        self.assertEqual(all_rows[2][0], "Martes 01/12/2026")
        self.assertEqual(all_rows[3][0], "01/12/2026")
        self.assertEqual(all_rows[3][5], "+00:05")
        self.assertGreaterEqual(ws.column_dimensions["D"].width, 17)

    def test_endpoint_saves_to_downloads_and_reveals_in_explorer(self):
        tree = ast.parse(Path("server.py").read_text(encoding="utf-8"))
        functions = [
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in ("save_flight_pdf", "save_flight_excel", "save_flight_image", "reveal_file_in_explorer")
        ]
        handler = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ExamHandler")
        do_post = next(node for node in handler.body if isinstance(node, ast.FunctionDef) and node.name == "do_POST")
        do_post.decorator_list = []
        handler = ast.ClassDef(name="ExamHandler", bases=[], keywords=[], body=[do_post], decorator_list=[])
        ns = {
            "os": os,
            "re": __import__("re"),
            "json": json,
            "urllib": __import__("urllib"),
            "subprocess": subprocess,
            "BASE_DIR": self.temporary.name,
        }
        exec(compile(ast.fix_missing_locations(ast.Module(body=functions + [handler], type_ignores=[])), "server.py", "exec"), ns)

        downloads = Path(self.temporary.name) / "Downloads"
        downloads.mkdir()
        payload = json.dumps({
            "report_date": "01-12-2026",
            "records": [{
                "registration": "EC-NNX",
                "info": "GCTS-GCTS",
                "scheduledHoursFormatted": "02:00",
                "flownHoursFormatted": "02:00",
                "deviationMinutes": 0,
                "instructorDisplay": "GMART",
                "studentDisplay": "MDASI",
            }]
        }).encode("utf-8")

        response = {}

        class Request:
            path = "/api/vuelos/excel_acumulado"
            headers = {"Content-Length": str(len(payload))}
            rfile = io.BytesIO(payload)

            def send_json(inner, data, status=200):
                response.update(data=data, status=status)

        with patch("os.path.expanduser", return_value=self.temporary.name), patch.object(subprocess, "Popen") as open_explorer:
            ns["ExamHandler"].do_POST(Request())

        expected_path = downloads / vuelos_excel_service.DEFAULT_MASTER_FILENAME
        self.assertEqual(response["status"], 200)
        self.assertEqual(response["data"]["status"], "ok")
        self.assertEqual(Path(response["data"]["ruta"]), expected_path)
        self.assertTrue(expected_path.is_file())
        self.assertEqual(response["data"]["rows_added"], 1)
        self.assertEqual(response["data"]["total_rows"], 1)
        open_explorer.assert_called_once_with(["explorer.exe", f"/select,{expected_path}"])
