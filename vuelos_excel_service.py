"""
vuelos_excel_service.py - Servicio para generar y actualizar el Excel continuo
de Control de Desviación de Vuelos (un único archivo .xlsx acumulativo por día).
"""

import datetime
import os
import re
import tempfile

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


DEFAULT_MASTER_FILENAME = "Control_Desviacion_Vuelos.xlsx"
SHEET_NAME = "Registro Vuelos"
HEADERS = [
    "Fecha",
    "Matrícula",
    "Información",
    "Programado",
    "Horas de Bloque",
    "Desvío",
    "Instructor (PR)",
    "Alumno (PR)",
]

_HEADER_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_BODY_FONT = Font(name="Calibri", size=10, color="0F172A")
_ZEBRA_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

_OK_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
_OK_FONT = Font(name="Calibri", size=10, bold=True, color="166534")

_PLUS_FILL = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
_PLUS_FONT = Font(name="Calibri", size=10, bold=True, color="854D0E")

_MINUS_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
_MINUS_FONT = Font(name="Calibri", size=10, bold=True, color="991B1B")

_CANCEL_FILL = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
_CANCEL_FONT = Font(name="Calibri", size=10, bold=True, color="64748B")

_THIN_SIDE = Side(style="thin", color="CBD5E1")
_CELL_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)

_WEEKDAYS_ES = [
    "Lunes",
    "Martes",
    "Miércoles",
    "Jueves",
    "Viernes",
    "Sábado",
    "Domingo",
]
_DAY_BANNER_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
_DAY_BANNER_FONT = Font(name="Calibri", size=11, bold=True, color="0F172A")
_DAY_BANNER_TOP = Side(style="medium", color="0F172A")
_DAY_BANNER_BOTTOM = Side(style="thin", color="94A3B8")
_DAY_BANNER_BORDER = Border(top=_DAY_BANNER_TOP, bottom=_DAY_BANNER_BOTTOM)
_DAY_BANNER_ALIGNMENT = Alignment(horizontal="centerContinuous", vertical="center")

_MIN_COL_WIDTHS = {
    1: 14,  # Fecha
    2: 14,  # Matrícula
    3: 28,  # Información
    4: 17,  # Programado
    5: 19,  # Horas de Bloque
    6: 15,  # Desvío
    7: 18,  # Instructor (PR)
    8: 17,  # Alumno (PR)
}


def sanitize_excel_filename(filename=None):
    """Devuelve un nombre .xlsx seguro sin componentes de ruta."""
    candidate = os.path.basename((filename or DEFAULT_MASTER_FILENAME).strip())
    candidate = re.sub(r"[^A-Za-z0-9_.-]", "_", candidate).strip("._")
    if not candidate:
        candidate = DEFAULT_MASTER_FILENAME
    if not candidate.lower().endswith(".xlsx"):
        if "." in candidate:
            candidate = candidate.rsplit(".", 1)[0]
        candidate = f"{candidate}.xlsx"
    if candidate == ".xlsx":
        candidate = DEFAULT_MASTER_FILENAME
    return candidate


def normalize_date_display(value):
    """
    Normaliza una fecha a (DD/MM/YYYY, datetime.date).
    Acepta DD-MM-YYYY, DD/MM/YYYY, YYYY-MM-DD, cadenas ISO o date/datetime.
    """
    if isinstance(value, datetime.datetime):
        d = value.date()
        return d.strftime("%d/%m/%Y"), d
    if isinstance(value, datetime.date):
        return value.strftime("%d/%m/%Y"), value

    raw = str(value or "").strip()
    if not raw:
        raise ValueError("La fecha operativa del informe está vacía")

    # Formato DD/MM/YYYY o DD-MM-YYYY
    m_dmy = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?:\s.*)?$", raw)
    if m_dmy:
        day, month, year = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        d = datetime.date(year, month, day)
        return d.strftime("%d/%m/%Y"), d

    # Formato YYYY-MM-DD o ISO (YYYY-MM-DDTHH:MM:SS...)
    m_ymd = re.match(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?:[T\s].*)?$", raw)
    if m_ymd:
        year, month, day = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        d = datetime.date(year, month, day)
        return d.strftime("%d/%m/%Y"), d

    raise ValueError(f"Formato de fecha no reconocido: {raw}")


def format_day_banner(date_obj):
    """Devuelve el texto de banda separadora de jornada, p. ej. 'Martes 01/12/2026'."""
    weekday_name = _WEEKDAYS_ES[date_obj.weekday()]
    return f"{weekday_name} {date_obj.strftime('%d/%m/%Y')}"


def _format_minutes_hh_mm(minutes, include_plus=False):
    val = int(round(float(minutes)))
    sign = "-" if val < 0 else ("+" if include_plus and val > 0 else "")
    abs_val = abs(val)
    hours = abs_val // 60
    mins = abs_val % 60
    return f"{sign}{hours:02d}:{mins:02d}"


def _parse_hh_mm_to_minutes(val):
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return int(round(float(val)))
    raw = str(val).strip()
    if not raw or raw == "—":
        return None
    m = re.match(r"^([+-])?(\d{1,3}):(\d{2})$", raw)
    if m:
        sign = -1 if m.group(1) == "-" else 1
        return sign * (int(m.group(2)) * 60 + int(m.group(3)))
    return None


def build_row_from_record(record, display_date):
    """Construye la fila de 8 columnas para un vuelo individual."""
    if not isinstance(record, dict):
        raise ValueError("Cada registro de vuelo debe ser un objeto JSON")

    is_cancelled = bool(record.get("isCancelled") or str(record.get("status") or "").upper() == "CANCELLED")
    raw_dev = record.get("deviationMinutes")
    try:
        dev_minutes = int(round(float(raw_dev))) if raw_dev is not None else 0
    except (TypeError, ValueError):
        dev_minutes = 0

    if is_cancelled:
        desvio = "CANCELADO"
        bloque = "—"
    elif dev_minutes == 0:
        desvio = "BLOCKS OK"
        bloque = str(record.get("flownHoursFormatted") or "00:00").strip() or "00:00"
    else:
        formatted_dev = str(record.get("deviationHoursFormatted") or "").strip()
        if not formatted_dev or formatted_dev in ("00:00", "+00:00", "-00:00"):
            formatted_dev = _format_minutes_hh_mm(dev_minutes, include_plus=True)
        desvio = formatted_dev
        bloque = str(record.get("flownHoursFormatted") or "00:00").strip() or "00:00"

    programado = str(record.get("scheduledHoursFormatted") or "00:00").strip() or "00:00"
    registration = str(record.get("registration") or "").strip()

    info = str(record.get("info") or "").strip()
    if not info:
        if is_cancelled:
            info = str(record.get("cancellationReason") or record.get("comments") or "Cancelado").strip()
        else:
            info = str(record.get("route") or "").strip()

    if not is_cancelled and re.match(r"^(?:->|[-–—]+|n/?a)$", info, re.IGNORECASE):
        info = ""

    instructor = str(
        record.get("instructorDisplay")
        or record.get("instructorCode")
        or record.get("instructorName")
        or ""
    ).strip()
    alumno = str(
        record.get("studentDisplay")
        or record.get("studentCode")
        or record.get("studentName")
        or ""
    ).strip()

    return [
        display_date,
        registration,
        info,
        programado,
        bloque,
        desvio,
        instructor,
        alumno,
    ]


def build_groups_for_day(records, display_date, target_date_obj):
    """
    Agrupa los registros de una jornada preservando su orden.
    Los vuelos con el mismo `linkedGroupId` (2 o más tramos) se devuelven en un
    único grupo para fusionar verticalmente `Programado` y `Desvío` (Opción A).
    """
    groups = []
    seen_group_ids = set()

    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            raise ValueError("Cada registro de vuelo debe ser un objeto JSON")

        group_id = str(rec.get("linkedGroupId") or "").strip()
        if not group_id:
            groups.append({
                "date": target_date_obj,
                "rows": [build_row_from_record(rec, display_date)],
                "is_linked": False,
            })
            continue

        if group_id in seen_group_ids:
            continue
        seen_group_ids.add(group_id)

        group_recs = [
            r for r in records
            if isinstance(r, dict) and str(r.get("linkedGroupId") or "").strip() == group_id
        ]
        if len(group_recs) <= 1:
            groups.append({
                "date": target_date_obj,
                "rows": [build_row_from_record(rec, display_date)],
                "is_linked": False,
            })
            continue

        group_sched_min = None
        for r in group_recs:
            raw_total_sched = r.get("linkedGroupTotalScheduledMinutes")
            if raw_total_sched is not None:
                group_sched_min = int(round(float(raw_total_sched)))
                break
        if group_sched_min is None:
            group_sched_min = 0
            for r in group_recs:
                raw_s = r.get("scheduledMinutes")
                if raw_s is not None:
                    group_sched_min += int(round(float(raw_s)))
                else:
                    parsed_s = _parse_hh_mm_to_minutes(r.get("scheduledHoursFormatted"))
                    if parsed_s is not None:
                        group_sched_min += parsed_s

        leg_flown_vals = []
        for r in group_recs:
            raw_f = r.get("flownMinutes")
            if raw_f is not None:
                leg_flown_vals.append(int(round(float(raw_f))))
            else:
                parsed_f = _parse_hh_mm_to_minutes(r.get("flownHoursFormatted"))
                if parsed_f is not None:
                    leg_flown_vals.append(parsed_f)

        group_flown_min = sum(leg_flown_vals) if any(v > 0 for v in leg_flown_vals) else None
        if group_flown_min is None:
            for r in group_recs:
                raw_total_flown = r.get("linkedGroupTotalFlownMinutes")
                if raw_total_flown is not None:
                    group_flown_min = int(round(float(raw_total_flown)))
                    break
        if group_flown_min is None:
            group_flown_min = sum(leg_flown_vals)

        if any(v > 0 for v in leg_flown_vals) or any(r.get("linkedGroupTotalFlownMinutes") is not None for r in group_recs):
            group_dev_min = group_flown_min - group_sched_min
        else:
            group_dev_min = None
            for r in group_recs:
                raw_total_dev = r.get("linkedGroupDeviationMinutes")
                if raw_total_dev is not None:
                    group_dev_min = int(round(float(raw_total_dev)))
                    break
            if group_dev_min is None:
                group_dev_min = group_flown_min - group_sched_min

        group_programado = _format_minutes_hh_mm(group_sched_min)
        group_desvio = "BLOCKS OK" if group_dev_min == 0 else _format_minutes_hh_mm(group_dev_min, include_plus=True)

        leg_rows = [build_row_from_record(r, display_date) for r in group_recs]
        shared_instructor = next((row[6] for row in leg_rows if row[6]), "")
        shared_alumno = next((row[7] for row in leg_rows if row[7]), "")

        for leg_idx, row in enumerate(leg_rows):
            if not row[6] and shared_instructor:
                row[6] = shared_instructor
            if not row[7] and shared_alumno:
                row[7] = shared_alumno
            if leg_idx == 0:
                row[3] = group_programado
                row[5] = group_desvio
            else:
                row[3] = ""
                row[5] = ""

        groups.append({
            "date": target_date_obj,
            "rows": leg_rows,
            "is_linked": True,
        })

    return groups


def _resolve_target_directories(downloads_dir=None, base_dir=None):
    if downloads_dir is not None:
        return [os.path.abspath(downloads_dir)]

    user_home = os.path.expanduser("~")
    preferred_downloads = os.path.join(user_home, "Downloads")
    if not os.path.isdir(preferred_downloads):
        alt_downloads = os.path.join(user_home, "Descargas")
        if os.path.isdir(alt_downloads):
            preferred_downloads = alt_downloads

    root_dir = base_dir or os.path.dirname(os.path.abspath(__file__))
    return [
        os.path.abspath(preferred_downloads),
        os.path.abspath(os.path.join(root_dir, "Informes_Vuelos")),
    ]


def _read_existing_groups(filepath):
    """
    Lee los grupos existentes de un Excel maestro reconstruyendo los bloques
    vinculados a partir de las celdas combinadas verticales en Programado (4) o Desvío (6).
    """
    wb = openpyxl.load_workbook(filepath, data_only=True)
    ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb.active

    merge_spans = {}
    for rng in ws.merged_cells.ranges:
        if rng.min_row < rng.max_row and rng.min_col in (4, 6) and rng.max_col == rng.min_col:
            for rr in range(rng.min_row, rng.max_row + 1):
                prev = merge_spans.get(rr)
                if prev is None:
                    merge_spans[rr] = (rng.min_row, rng.max_row)
                else:
                    merge_spans[rr] = (min(prev[0], rng.min_row), max(prev[1], rng.max_row))

    def _clean_excel_row(row_idx):
        values = [ws.cell(row=row_idx, column=c).value for c in range(1, len(HEADERS) + 1)]
        if row_idx == 1 and str(values[0] or "").strip().lower() == "fecha":
            return None
        if not any(v is not None and str(v).strip() != "" for v in values):
            return None
        if all(v is None or str(v).strip() == "" for v in values[1:]):
            return None
        display_date, date_obj = normalize_date_display(values[0])
        cleaned = [
            display_date,
            str(values[1] or "").strip(),
            str(values[2] or "").strip(),
            str(values[3] or "").strip(),
            str(values[4] or "").strip(),
            str(values[5] or "").strip(),
            str(values[6] or "").strip(),
            str(values[7] or "").strip(),
        ]
        return date_obj, cleaned

    groups = []
    consumed_rows = set()
    for r in range(2, ws.max_row + 1):
        if r in consumed_rows:
            continue
        if r in merge_spans:
            span_start, span_end = merge_spans[r]
            group_rows = []
            group_date = None
            for rr in range(span_start, span_end + 1):
                consumed_rows.add(rr)
                parsed = _clean_excel_row(rr)
                if parsed is None:
                    continue
                d_obj, cleaned = parsed
                if group_date is None:
                    group_date = d_obj
                if len(group_rows) > 0:
                    cleaned[3] = ""
                    cleaned[5] = ""
                group_rows.append(cleaned)
            if group_rows and group_date is not None:
                groups.append({
                    "date": group_date,
                    "rows": group_rows,
                    "is_linked": len(group_rows) > 1,
                })
        else:
            parsed = _clean_excel_row(r)
            if parsed is not None:
                d_obj, cleaned = parsed
                groups.append({
                    "date": d_obj,
                    "rows": [cleaned],
                    "is_linked": False,
                })

    wb.close()
    return groups


def _apply_workbook_styles(ws, total_excel_rows, banner_row_indices=None, merge_spans=None):
    banner_rows = set(banner_row_indices or ())
    spans = list(merge_spans or ())
    row_to_span = {}
    for s, e in spans:
        for rr in range(s, e + 1):
            row_to_span[rr] = (s, e)

    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{max(1, total_excel_rows)}"
    ws.row_dimensions[1].height = 26

    for col_idx in range(1, len(HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.border = _CELL_BORDER
        cell.alignment = Alignment(
            horizontal="left" if col_idx == 3 else "center",
            vertical="center",
        )

    data_group_counter = 0
    for row_idx in range(2, total_excel_rows + 1):
        if row_idx in banner_rows:
            ws.row_dimensions[row_idx].height = 23
            for col_idx in range(1, len(HEADERS) + 1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.fill = _DAY_BANNER_FILL
                cell.font = _DAY_BANNER_FONT
                cell.border = _DAY_BANNER_BORDER
                cell.alignment = _DAY_BANNER_ALIGNMENT
            continue

        span = row_to_span.get(row_idx)
        if span is None or row_idx == span[0]:
            data_group_counter += 1
        ws.row_dimensions[row_idx].height = 21
        is_even = (data_group_counter % 2) == 0
        desvio_row = span[0] if span is not None else row_idx
        desvio_val = str(ws.cell(row=desvio_row, column=6).value or "").strip()

        for col_idx in range(1, len(HEADERS) + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.border = _CELL_BORDER
            cell.font = _BODY_FONT
            cell.alignment = Alignment(
                horizontal="left" if col_idx == 3 else "center",
                vertical="center",
            )
            if is_even:
                cell.fill = _ZEBRA_FILL

            if col_idx == 6:
                if desvio_val == "BLOCKS OK":
                    cell.fill = _OK_FILL
                    cell.font = _OK_FONT
                elif desvio_val == "CANCELADO":
                    cell.fill = _CANCEL_FILL
                    cell.font = _CANCEL_FONT
                elif desvio_val.startswith("+"):
                    cell.fill = _PLUS_FILL
                    cell.font = _PLUS_FONT
                elif desvio_val.startswith("-"):
                    cell.fill = _MINUS_FILL
                    cell.font = _MINUS_FONT

    for start_row, end_row in spans:
        if end_row > start_row:
            ws.merge_cells(start_row=start_row, start_column=4, end_row=end_row, end_column=4)
            ws.merge_cells(start_row=start_row, start_column=6, end_row=end_row, end_column=6)

    for col_idx in range(1, len(HEADERS) + 1):
        max_len = len(HEADERS[col_idx - 1])
        for row_idx in range(2, total_excel_rows + 1):
            if row_idx in banner_rows:
                continue
            val = str(ws.cell(row=row_idx, column=col_idx).value or "")
            if len(val) > max_len:
                max_len = len(val)
        width = max(_MIN_COL_WIDTHS.get(col_idx, 12), min(max_len + 4, 48))
        ws.column_dimensions[get_column_letter(col_idx)].width = width


def append_day_to_master_excel(
    report_date,
    records,
    filename=None,
    downloads_dir=None,
    base_dir=None,
):
    """
    Agrega o reemplaza los vuelos de `report_date` en el archivo Excel continuo
    y lo guarda de forma atómica en Descargas (con respaldo en Informes_Vuelos).
    """
    if not isinstance(records, list):
        raise ValueError("La lista de vuelos debe ser un array JSON")

    display_date, target_date_obj = normalize_date_display(report_date)
    safe_filename = sanitize_excel_filename(filename)
    target_directories = _resolve_target_directories(downloads_dir=downloads_dir, base_dir=base_dir)

    existing_groups = []
    for candidate_dir in target_directories:
        candidate_path = os.path.join(candidate_dir, safe_filename)
        if os.path.isfile(candidate_path):
            existing_groups = _read_existing_groups(candidate_path)
            break

    # Idempotencia por fecha: conservar otros días y sustituir solo el día exportado
    kept_groups = [g for g in existing_groups if g["date"] != target_date_obj]
    new_groups = build_groups_for_day(records, display_date, target_date_obj)

    combined_groups = kept_groups + new_groups
    combined_groups.sort(key=lambda g: (-g["date"].toordinal(), g["rows"][0][1].upper(), g["rows"][0][7].upper()))

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    ws.append(HEADERS)

    banner_row_indices = set()
    merge_spans = []
    current_date_obj = None
    current_excel_row = 1
    for group in combined_groups:
        d_obj = group["date"]
        if d_obj != current_date_obj:
            current_date_obj = d_obj
            ws.append([format_day_banner(d_obj), "", "", "", "", "", "", ""])
            current_excel_row += 1
            banner_row_indices.add(current_excel_row)

        start_row = current_excel_row + 1
        for row_vals in group["rows"]:
            ws.append(row_vals)
            current_excel_row += 1
        end_row = current_excel_row
        if group.get("is_linked") and end_row > start_row:
            merge_spans.append((start_row, end_row))

    _apply_workbook_styles(ws, current_excel_row, banner_row_indices, merge_spans)

    rows_added = sum(len(g["rows"]) for g in new_groups)
    total_rows = sum(len(g["rows"]) for g in combined_groups)

    permission_error = None
    for target_directory in target_directories:
        temporary_path = None
        try:
            os.makedirs(target_directory, exist_ok=True)
            target_path = os.path.abspath(os.path.join(target_directory, safe_filename))
            with tempfile.NamedTemporaryFile(
                dir=target_directory,
                prefix=".vuelos-master-",
                suffix=".tmp",
                delete=False,
            ) as temp_file:
                temporary_path = temp_file.name
            wb.save(temporary_path)
            os.replace(temporary_path, target_path)
            return {
                "path": target_path,
                "filename": safe_filename,
                "report_date": display_date,
                "rows_added": rows_added,
                "total_rows": total_rows,
            }
        except PermissionError as error:
            permission_error = error
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass
        except OSError:
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass
            raise

    if permission_error:
        raise permission_error
    raise OSError("No se encontró una carpeta disponible para guardar el Excel continuo")
