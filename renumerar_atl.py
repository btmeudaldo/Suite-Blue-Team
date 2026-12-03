#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Módulo y herramienta CLI para renumerar documentos Word (.docx) de secuencias ATL.
Soporta talonarios técnicos de aeronaves (NNA, NNX, OKC, OKM, OMS, OXT, OXV)
y simuladores FSTD (ej. ES-3A-099, ES-1A-099).
No requiere dependencias externas (usa zipfile, xml.parsers.expat y xml.etree.ElementTree nativos).
"""

import os
import sys
import glob
import io
import re
import json
import shutil
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape
import xml.parsers.expat as expat
import xml.etree.ElementTree as ET

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECUENCIA_STATE_FILE = os.path.join(BASE_DIR, "estado_secuencia.json")


def cargar_estado_secuencias():
    """Carga el registro histórico de últimas secuencias emitidas por aeronave o simulador."""
    if os.path.exists(SECUENCIA_STATE_FILE):
        try:
            with open(SECUENCIA_STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def guardar_estado_secuencias(estado):
    """Guarda atómicamente el registro de secuencias en estado_secuencia.json."""
    try:
        tmp = SECUENCIA_STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(estado, f, indent=2, ensure_ascii=False)
        shutil.move(tmp, SECUENCIA_STATE_FILE)
    except Exception as e:
        print(f"Aviso: Error al guardar estado_secuencia.json: {e}")


# Importar utilidades de verificación técnica P/N y S/N
try:
    from verificar_atl import (
        verificar_atl_documento,
        verificar_todos_los_atl,
        TABLA_REFERENCIA_MOTORES_HELICES,
        TABLA_REFERENCIA_ACCESORIOS
    )
except ImportError:
    pass

W_NS = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

# Tabla canónica de namespaces OOXML para preservar y autorreparar cabeceras Word sin corrupción
OOXML_PREFIX_TO_URI = {
    'wpc': 'http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas',
    'cx': 'http://schemas.microsoft.com/office/drawing/2014/chartex',
    'cx1': 'http://schemas.microsoft.com/office/drawing/2015/9/8/chartex',
    'cx2': 'http://schemas.microsoft.com/office/drawing/2015/10/21/chartex',
    'cx3': 'http://schemas.microsoft.com/office/drawing/2016/5/9/chartex',
    'cx4': 'http://schemas.microsoft.com/office/drawing/2016/5/10/chartex',
    'cx5': 'http://schemas.microsoft.com/office/drawing/2016/5/11/chartex',
    'cx6': 'http://schemas.microsoft.com/office/drawing/2016/5/12/chartex',
    'cx7': 'http://schemas.microsoft.com/office/drawing/2016/5/13/chartex',
    'cx8': 'http://schemas.microsoft.com/office/drawing/2016/5/14/chartex',
    'mc': 'http://schemas.openxmlformats.org/markup-compatibility/2006',
    'aink': 'http://schemas.microsoft.com/office/drawing/2016/ink',
    'am3d': 'http://schemas.microsoft.com/office/drawing/2017/model3d',
    'o': 'urn:schemas-microsoft-com:office:office',
    'oel': 'http://schemas.microsoft.com/office/2019/extlst',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'm': 'http://schemas.openxmlformats.org/officeDocument/2006/math',
    'v': 'urn:schemas-microsoft-com:vml',
    'wp14': 'http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing',
    'wp': 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
    'w10': 'urn:schemas-microsoft-com:office:word',
    'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
    'w14': 'http://schemas.microsoft.com/office/word/2010/wordml',
    'w15': 'http://schemas.microsoft.com/office/word/2012/wordml',
    'w16cex': 'http://schemas.microsoft.com/office/word/2018/wordml/cex',
    'w16cid': 'http://schemas.microsoft.com/office/word/2016/wordml/cid',
    'w16': 'http://schemas.microsoft.com/office/word/2018/wordml',
    'w16du': 'http://schemas.microsoft.com/office/word/2023/wordml/word16du',
    'w16sdtdh': 'http://schemas.microsoft.com/office/word/2020/wordml/sdtdatahash',
    'w16sdtfl': 'http://schemas.microsoft.com/office/word/2024/wordml/sdtformatlock',
    'w16se': 'http://schemas.microsoft.com/office/word/2015/wordml/symex',
    'wpg': 'http://schemas.microsoft.com/office/word/2010/wordprocessingGroup',
    'wpi': 'http://schemas.microsoft.com/office/word/2010/wordprocessingInk',
    'wne': 'http://schemas.microsoft.com/office/word/2006/wordml',
    'wps': 'http://schemas.microsoft.com/office/word/2010/wordprocessingShape',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'a14': 'http://schemas.microsoft.com/office/drawing/2010/main',
    'pic': 'http://schemas.openxmlformats.org/drawingml/2006/picture',
}
OOXML_URI_TO_PREFIX = {uri: prefix for prefix, uri in OOXML_PREFIX_TO_URI.items()}

XML_DECLARATION_STANDARD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

FSTD_ID_RE = re.compile(r'\b(ES-\d[A-Z]-\d{2,4})\b', re.IGNORECASE)
LOG_PARAGRAPH_RE = re.compile(
    r'^LOG(?:\s+[A-Z]\s*[-–]?|\s*[-–]|\s+)(?:\s*\d|\s*.*(?:PAGE|SEQ)\b)|^LOG\d+$',
    re.IGNORECASE
)

_DEFAULT_RPR_XML = (
    '<w:rPr>'
    '<w:rFonts w:ascii="Asap" w:hAnsi="Asap"/>'
    '<w:b/><w:bCs/>'
    '</w:rPr>'
)


def detectar_identificador_equipo(filename, doc_xml_bytes=None):
    """
    Identifica la matrícula de aeronave (EC-XXX) o código de simulador FSTD (ES-3A-099)
    a partir del nombre de archivo y/o contenido XML.

    :return: tupla (identificador, es_simulador)
    """
    fname = os.path.basename(filename or "")
    es_simulador = False

    # 1. Buscar código FSTD en el nombre de archivo (ej. ES-3A-099, ES-1A-099)
    m_sim = FSTD_ID_RE.search(fname)
    if m_sim:
        return m_sim.group(1).upper(), True

    # 2. Buscar en el contenido XML si está disponible
    if doc_xml_bytes:
        if b'FSTD TECHNICAL LOG' in doc_xml_bytes:
            es_simulador = True
        try:
            xml_text = doc_xml_bytes.decode('utf-8', errors='ignore')
            # Extraer texto plano mínimo para localizar código FSTD aunque esté dividido en runs
            plain_chunks = re.findall(r'>([^<]+)<', xml_text[:300000])
            joined_head = ''.join(plain_chunks)
            m_xml_sim = FSTD_ID_RE.search(joined_head)
            if m_xml_sim:
                return m_xml_sim.group(1).upper(), True
            if 'FSTD TECHNICAL LOG' in joined_head.upper():
                es_simulador = True
        except Exception:
            pass

    if es_simulador:
        return os.path.splitext(fname)[0], True

    # 3. Aeronave estándar: EC-XXX explícito o prefijo de 3 letras seguido de delimitador
    m_ec = re.search(r'\bEC-([A-Z]{3})\b', fname, re.IGNORECASE)
    if m_ec:
        return f"EC-{m_ec.group(1).upper()}", False

    m_aero = re.match(r'^([A-Z]{3})(?=[\s._-])', fname, re.IGNORECASE)
    if m_aero:
        return f"EC-{m_aero.group(1).upper()}", False

    return os.path.splitext(fname)[0], False


def es_parrafo_log(text):
    """Determina si el texto completo de un párrafo corresponde a una cabecera numérica LOG."""
    t = (text or '').strip()
    if not t or 'TECHNICAL LOG' in t.upper():
        return False
    return bool(LOG_PARAGRAPH_RE.match(t))


def detectar_prefijo_log(first_sample):
    """
    Autodetecta el prefijo de numeración a partir de la primera muestra encontrada,
    preservando el espacio final en simuladores (ej. 'LOG ').
    """
    sample = (first_sample or '').strip()
    if not sample:
        return "LOG H-"

    # Caso 1: Prefijo de avión con letra (LOG B-1601, LOG H-0001, LOG H- SEQ...)
    m_letra = re.match(r'^(LOG\s+[A-Z]\s*[-–]?)', sample, re.IGNORECASE)
    if m_letra:
        pref = re.sub(r'\s+', ' ', m_letra.group(1).strip()).replace('–', '-')
        if not pref.endswith('-'):
            pref += '-'
        return pref

    # Caso 2: Simulador / genérico con espacio antes del número o campo (LOG 0301 -> 'LOG ')
    m_espacio = re.match(r'^(LOG)(\s+)(?=\d|.*(?:PAGE|SEQ)\b)', sample, re.IGNORECASE)
    if m_espacio:
        return "LOG "

    # Caso 3: Guion sin letra (LOG-0301 -> 'LOG-')
    m_guion = re.match(r'^(LOG[-–])(?=\d)', sample, re.IGNORECASE)
    if m_guion:
        return m_guion.group(1).replace('–', '-')

    # Caso 4: Compacto sin espacio (LOG0301 -> 'LOG')
    m_compact = re.match(r'^(LOG)(?=\d)', sample, re.IGNORECASE)
    if m_compact:
        return "LOG"

    return "LOG H-"


def _extraer_doc_tag(xml_text):
    """Devuelve (match_obj, doc_tag) del tag de apertura <w:document ...>."""
    m = re.search(r'<w:document\b[^>]*>', xml_text)
    if not m:
        raise ValueError("No se encontró el elemento raíz <w:document> en word/document.xml.")
    return m, m.group(0)


def reparar_cabecera_ooxml(xml_bytes):
    """
    Repara documentos XML previamente corrompidos por ElementTree (prefijos ns1..nsN,
    mc:Ignorable con prefijos sin declarar o declaración XML no estándar).
    Si el XML ya está sano, lo devuelve intacto sin modificar un solo byte.

    :return: tupla (xml_bytes_reparados, fue_modificado)
    """
    xml_text = xml_bytes.decode('utf-8')
    _, doc_tag = _extraer_doc_tag(xml_text)

    decl_ok = xml_text.startswith(XML_DECLARATION_STANDARD)
    declared = dict(re.findall(r'xmlns:([A-Za-z0-9_.-]+)="([^"]+)"', doc_tag))
    has_ns_auto = any(re.match(r'^ns\d+$', p) for p in declared)

    m_ign = re.search(r'\b(?:mc|ns\d+):Ignorable="([^"]*)"', doc_tag)
    ign_prefixes = m_ign.group(1).split() if m_ign else []
    missing_ign = [p for p in ign_prefixes if p not in declared]

    if decl_ok and not has_ns_auto and not missing_ign:
        return xml_bytes, False

    # 1. Normalizar declaración XML estándar de Word
    if xml_text.lstrip().startswith('<?xml'):
        xml_text = re.sub(r'^\s*<\?xml[^?]*\?>', XML_DECLARATION_STANDARD, xml_text, count=1)
    else:
        xml_text = XML_DECLARATION_STANDARD + '\n' + xml_text

    # 2. Restaurar prefijos autogenerados ns1, ns4, ns5... a sus prefijos OOXML canónicos
    m_doc, doc_tag = _extraer_doc_tag(xml_text)
    ns_auto_decls = re.findall(r'xmlns:(ns\d+)="([^"]+)"', doc_tag)
    for old_pref, uri in ns_auto_decls:
        canon_pref = OOXML_URI_TO_PREFIX.get(uri)
        if not canon_pref:
            continue

        # Actualizar declaración en <w:document>
        m_doc, doc_tag = _extraer_doc_tag(xml_text)
        if re.search(rf'\bxmlns:{re.escape(canon_pref)}="', doc_tag):
            new_doc_tag = re.sub(rf'\s+xmlns:{re.escape(old_pref)}="[^"]*"', '', doc_tag)
        else:
            new_doc_tag = re.sub(
                rf'\bxmlns:{re.escape(old_pref)}="',
                f'xmlns:{canon_pref}="',
                doc_tag
            )
        xml_text = xml_text[:m_doc.start()] + new_doc_tag + xml_text[m_doc.end():]

        # Renombrar prefijo únicamente en sintaxis de etiquetas y atributos XML
        xml_text = re.sub(rf'<(/?)({re.escape(old_pref)}):', rf'<\1{canon_pref}:', xml_text)
        xml_text = re.sub(
            rf'(\s)({re.escape(old_pref)}):([A-Za-z_][\w.-]*=)',
            rf'\1{canon_pref}:\3',
            xml_text
        )

    # 3. Asegurar que todo prefijo en mc:Ignorable tenga su xmlns:<prefijo> declarado
    m_doc, doc_tag = _extraer_doc_tag(xml_text)
    declared_set = set(re.findall(r'xmlns:([A-Za-z0-9_.-]+)="[^"]*"', doc_tag))
    m_ign = re.search(r'\bmc:Ignorable="([^"]*)"', doc_tag)
    if m_ign:
        ign_list = m_ign.group(1).split()
        extra_decls = []
        valid_ign = []
        for p in ign_list:
            if p in declared_set:
                valid_ign.append(p)
            elif p in OOXML_PREFIX_TO_URI:
                extra_decls.append(f'xmlns:{p}="{OOXML_PREFIX_TO_URI[p]}"')
                declared_set.add(p)
                valid_ign.append(p)
        new_doc_tag = doc_tag
        if extra_decls:
            insert_str = ' ' + ' '.join(extra_decls) + ' '
            new_doc_tag = new_doc_tag.replace(' mc:Ignorable=', insert_str + 'mc:Ignorable=', 1)
        if valid_ign != ign_list:
            new_doc_tag = re.sub(
                r'\bmc:Ignorable="[^"]*"',
                f'mc:Ignorable="{" ".join(valid_ign)}"',
                new_doc_tag,
                count=1
            )
        xml_text = xml_text[:m_doc.start()] + new_doc_tag + xml_text[m_doc.end():]

    return xml_text.encode('utf-8'), True


def validar_ooxml_documento(xml_bytes):
    """
    Valida que word/document.xml sea XML bien formado, no contenga prefijos ns\\d+
    y declare todos los namespaces referenciados por mc:Ignorable.
    """
    ET.fromstring(xml_bytes)
    xml_text = xml_bytes.decode('utf-8')
    _, doc_tag = _extraer_doc_tag(xml_text)

    declared = set(re.findall(r'xmlns:([A-Za-z0-9_.-]+)="[^"]*"', doc_tag))
    ns_auto = [p for p in declared if re.match(r'^ns\d+$', p)]
    if ns_auto:
        raise ValueError(f"Cabecera OOXML inválida: prefijos autogenerados detectados: {ns_auto}")

    m_ign = re.search(r'\bmc:Ignorable="([^"]*)"', doc_tag)
    if m_ign:
        ign_prefixes = m_ign.group(1).split()
        missing = [p for p in ign_prefixes if p not in declared]
        if missing:
            raise ValueError(
                f"Cabecera OOXML inválida: prefijos en mc:Ignorable sin declarar: {missing}"
            )

    if re.search(r'</?ns\d+:', xml_text):
        raise ValueError("Cabecera OOXML inválida: etiquetas con prefijo nsN residual en el cuerpo.")

    return True


def _encontrar_spans_parrafos_log(xml_bytes):
    """
    Localiza mediante expat los rangos exactos de bytes (start, end, text)
    de cada elemento <w:p>...</w:p> que contiene una cabecera numérica LOG.
    """
    spans = []
    p_stack = []

    parser = expat.ParserCreate()

    def start_el(name, attrs):
        if name == 'w:p':
            p_stack.append([parser.CurrentByteIndex, []])

    def char_data(data):
        if p_stack:
            p_stack[-1][1].append(data)

    def end_el(name):
        if name == 'w:p' and p_stack:
            start_idx, texts = p_stack.pop()
            end_gt = xml_bytes.find(b'>', parser.CurrentByteIndex)
            if end_gt == -1:
                return
            end_idx = end_gt + 1
            text = ''.join(texts).strip()
            if es_parrafo_log(text):
                spans.append((start_idx, end_idx, text))

    parser.StartElementHandler = start_el
    parser.CharacterDataHandler = char_data
    parser.EndElementHandler = end_el
    parser.Parse(xml_bytes, True)
    return spans


def _extraer_rpr_sin_noproof(r_xml):
    """Extrae <w:rPr>...</w:rPr> de un run eliminando <w:noProof/> si existiera."""
    m = re.search(r'<w:rPr\b[^>]*>.*?</w:rPr>', r_xml, re.DOTALL)
    if not m:
        return None
    rpr = re.sub(r'<w:noProof\s*/>', '', m.group(0))
    return rpr


def _reconstruir_parrafo_log(p_xml_bytes, prefix, num_str):
    """
    Reconstruye únicamente el contenido de runs de un párrafo <w:p>...</w:p>,
    preservando intactos el tag de apertura <w:p ...>, su <w:pPr> y los <w:rPr> originales.
    """
    p_xml = p_xml_bytes.decode('utf-8')

    m_open = re.match(r'^<w:p\b[^>]*>', p_xml)
    if not m_open:
        raise ValueError("Fragmento de párrafo XML no válido.")
    p_open_tag = m_open.group(0)

    # Preservar <w:pPr>...</w:pPr> o <w:pPr/> exacto
    ppr_xml = ""
    m_ppr = re.search(r'<w:pPr\b[^>]*>.*?</w:pPr>|<w:pPr\b[^>]*/\s*>', p_xml, re.DOTALL)
    if m_ppr:
        ppr_xml = m_ppr.group(0)

    # Inspeccionar los <w:r> con <w:t> para conservar la tipografía original
    prefix_rpr = None
    sep_rpr = None
    num_rpr = None
    first_t_rpr = None

    for m_run in re.finditer(r'<w:r\b[^>]*>.*?</w:r>', p_xml, re.DOTALL):
        run_xml = m_run.group(0)
        m_t = re.search(r'<w:t\b[^>]*>(.*?)</w:t>', run_xml, re.DOTALL)
        if not m_t:
            continue
        t_val = m_t.group(1)
        rpr = _extraer_rpr_sin_noproof(run_xml)
        if first_t_rpr is None and rpr:
            first_t_rpr = rpr
        if 'LOG' in t_val.upper() and prefix_rpr is None and rpr:
            prefix_rpr = rpr
        elif t_val.strip() == '' and t_val != '' and sep_rpr is None and rpr:
            sep_rpr = rpr
        elif re.search(r'\d', t_val) and num_rpr is None and rpr:
            num_rpr = rpr

    base_rpr = prefix_rpr or first_t_rpr or _DEFAULT_RPR_XML
    digit_rpr = num_rpr or base_rpr

    runs_xml = []
    if prefix_rpr and num_rpr and prefix_rpr != num_rpr:
        # Preservar formato diferenciado entre "LOG" y los dígitos (ej. simulador ES-3A-099)
        if prefix.endswith(' ') and sep_rpr:
            core_prefix = prefix[:-1]
            if core_prefix:
                runs_xml.append(
                    f'<w:r>{prefix_rpr}<w:t xml:space="preserve">{xml_escape(core_prefix)}</w:t></w:r>'
                )
            runs_xml.append(
                f'<w:r>{sep_rpr}<w:t xml:space="preserve"> </w:t></w:r>'
            )
        elif prefix:
            runs_xml.append(
                f'<w:r>{prefix_rpr}<w:t xml:space="preserve">{xml_escape(prefix)}</w:t></w:r>'
            )
        runs_xml.append(
            f'<w:r>{digit_rpr}<w:t xml:space="preserve">{xml_escape(num_str)}</w:t></w:r>'
        )
    else:
        full_text = f"{prefix}{num_str}"
        runs_xml.append(
            f'<w:r>{base_rpr}<w:t xml:space="preserve">{xml_escape(full_text)}</w:t></w:r>'
        )

    return f"{p_open_tag}{ppr_xml}{''.join(runs_xml)}</w:p>".encode('utf-8')


def _construir_docx_bytes(infolist, file_map, modified_files):
    """
    Empaqueta el .docx preservando la metadata ZipInfo original (compresión, fechas)
    de las entradas no modificadas.
    """
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w') as zout:
        for orig_info in infolist:
            fname = orig_info.filename
            data = file_map[fname]
            if fname in modified_files:
                zinfo = zipfile.ZipInfo(filename=fname, date_time=datetime.now().timetuple()[:6])
                zinfo.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zinfo, data, compress_type=zipfile.ZIP_DEFLATED)
            else:
                zinfo = zipfile.ZipInfo(filename=fname, date_time=orig_info.date_time)
                zinfo.compress_type = orig_info.compress_type
                zinfo.external_attr = orig_info.external_attr
                zout.writestr(zinfo, data, compress_type=orig_info.compress_type)
    return zip_buffer.getvalue()


def reparar_documento_ooxml(docx_path, backup=False):
    """
    Repara únicamente la cabecera OOXML (namespaces / mc:Ignorable) de un archivo .docx
    que hubiera quedado dañado por versiones anteriores, sin alterar contenido ni numeración.

    :return: dict con el estado de la reparación
    """
    if not os.path.isfile(docx_path):
        raise FileNotFoundError(f"No existe el archivo: {docx_path}")

    with zipfile.ZipFile(docx_path, 'r') as zin:
        infolist = zin.infolist()
        file_map = {item.filename: zin.read(item.filename) for item in infolist}

    if 'word/document.xml' not in file_map:
        raise ValueError("El archivo no contiene 'word/document.xml'.")

    repaired_xml, modified = reparar_cabecera_ooxml(file_map['word/document.xml'])
    validar_ooxml_documento(repaired_xml)

    if not modified:
        return {
            "status": "ok",
            "archivo": os.path.basename(docx_path),
            "reparado": False,
            "mensaje": "El documento ya tenía una cabecera OOXML válida."
        }

    file_map['word/document.xml'] = repaired_xml
    zip_bytes = _construir_docx_bytes(infolist, file_map, {'word/document.xml'})

    if backup:
        bak_path = docx_path + ".bak"
        if not os.path.exists(bak_path):
            shutil.copy2(docx_path, bak_path)

    with open(docx_path, "wb") as f:
        f.write(zip_bytes)

    return {
        "status": "ok",
        "archivo": os.path.basename(docx_path),
        "reparado": True,
        "mensaje": "Cabecera OOXML saneada sin modificar contenido ni numeración."
    }


def extraer_info_documento(docx_path):
    """
    Analiza un documento docx y devuelve el número de páginas/partes detectadas,
    el prefijo sugerido (ej: 'LOG H-' o 'LOG '), tipo de equipo y muestras del estado actual.
    """
    if not os.path.isfile(docx_path):
        raise FileNotFoundError(f"No existe el archivo: {docx_path}")

    filename = os.path.basename(docx_path)

    with zipfile.ZipFile(docx_path, 'r') as z:
        if 'word/document.xml' not in z.namelist():
            raise ValueError(f"El archivo {docx_path} no es un documento docx válido.")
        doc_xml = z.read('word/document.xml')

    aeronave, es_simulador = detectar_identificador_equipo(filename, doc_xml)

    spans = _encontrar_spans_parrafos_log(doc_xml)
    log_paragraphs = [t for _, _, t in spans]

    first_sample = log_paragraphs[0] if log_paragraphs else ""
    last_sample = log_paragraphs[-1] if log_paragraphs else ""
    prefix = detectar_prefijo_log(first_sample)

    # Detectar último número emitido a partir de muestra_fin o del registro guardado
    m_fin = re.search(r'(\d+)\s*$', last_sample)
    ultimo_num_detectado = int(m_fin.group(1)) if m_fin else None

    # Consultar si hay estado guardado en estado_secuencia.json
    estado_guardado = cargar_estado_secuencias()
    entry = estado_guardado.get(filename) or estado_guardado.get(aeronave) or {}
    ultimo_num_guardado = entry.get("ultimo_numero")

    if ultimo_num_guardado is not None and ultimo_num_detectado is not None:
        ultimo_numero = max(ultimo_num_guardado, ultimo_num_detectado)
    elif ultimo_num_guardado is not None:
        ultimo_numero = ultimo_num_guardado
    else:
        ultimo_numero = ultimo_num_detectado

    siguiente_sugerido = (ultimo_numero + 1) if ultimo_numero is not None else 1

    return {
        "archivo": filename,
        "ruta_completa": os.path.abspath(docx_path),
        "aeronave": aeronave,
        "es_simulador": es_simulador,
        "tipo": "simulador" if es_simulador else "aeronave",
        "total_paginas": len(log_paragraphs),
        "prefijo_detectado": prefix,
        "muestra_inicio": first_sample,
        "muestra_fin": last_sample,
        "ultimo_numero": ultimo_numero,
        "siguiente_sugerido": siguiente_sugerido,
        "tamano_bytes": os.path.getsize(docx_path),
        "fecha_modificacion": os.path.getmtime(docx_path)
    }


def renumerar_documento(docx_path, start_num=1, prefix=None, digits=4, backup=True, output_path=None):
    """
    Renumera las páginas de un archivo docx secuencialmente desde start_num mediante
    reemplazo quirúrgico de los párrafos LOG, preservando el XML y formato originales.

    :param docx_path: Ruta al archivo .docx
    :param start_num: Número entero desde el cual comenzar (ej: 1 o 1101)
    :param prefix: Prefijo (ej: 'LOG H-' o 'LOG '). Si es None o vacío, se autodetecta.
    :param digits: Cantidad de dígitos con relleno de ceros (por defecto 4 -> '0001')
    :param backup: Si es True y se sobrescribe, crea una copia .bak
    :param output_path: Ruta de salida. Si es None, sobrescribe docx_path.
    :return: dict con el resultado de la operación
    """
    if not os.path.isfile(docx_path):
        raise FileNotFoundError(f"No existe el archivo: {docx_path}")

    start_num = int(start_num)
    digits = int(digits)

    # Cargar todos los archivos internos del zip en memoria conservando ZipInfo
    with zipfile.ZipFile(docx_path, 'r') as zin:
        infolist = zin.infolist()
        file_map = {item.filename: zin.read(item.filename) for item in infolist}

    if 'word/document.xml' not in file_map:
        raise ValueError("El archivo no contiene 'word/document.xml'.")

    # Autorreparar cabecera OOXML si el archivo provenía de una versión anterior corrupta
    doc_xml, _ = reparar_cabecera_ooxml(file_map['word/document.xml'])

    # Localizar exactamente los párrafos LOG por desplazamiento de bytes
    spans = _encontrar_spans_parrafos_log(doc_xml)
    if not spans:
        raise ValueError("No se encontraron párrafos de cabecera 'LOG' en el documento.")

    # Si no se pasó prefijo (None o cadena vacía), autodetectar conservando espacios si aplica
    if prefix is None or prefix == "":
        prefix = detectar_prefijo_log(spans[0][2])

    primer_resultado = ""
    ultimo_resultado = ""

    # Ensamblar XML modificado sustituyendo únicamente los párrafos LOG
    chunks = []
    cursor = 0
    total = len(spans)
    for i, (start_idx, end_idx, _orig_text) in enumerate(spans):
        num_val = start_num + i
        num_str = f"{num_val:0{digits}d}"
        formatted_str = f"{prefix}{num_str}"

        if i == 0:
            primer_resultado = formatted_str
        if i == total - 1:
            ultimo_resultado = formatted_str

        chunks.append(doc_xml[cursor:start_idx])
        chunks.append(_reconstruir_parrafo_log(doc_xml[start_idx:end_idx], prefix, num_str))
        cursor = end_idx

    chunks.append(doc_xml[cursor:])
    new_doc_xml = b"".join(chunks)

    # Validar integridad OOXML estricta antes de empaquetar
    validar_ooxml_documento(new_doc_xml)
    file_map['word/document.xml'] = new_doc_xml

    # Determinar destino
    target_path = output_path if output_path else docx_path
    aviso_bloqueo = None

    zip_bytes = _construir_docx_bytes(infolist, file_map, {'word/document.xml'})

    # Intentar guardar en destino
    try:
        if backup and os.path.abspath(target_path) == os.path.abspath(docx_path):
            bak_path = docx_path + ".bak"
            if not os.path.exists(bak_path):
                try:
                    shutil.copy2(docx_path, bak_path)
                except Exception:
                    pass

        with open(target_path, "wb") as f:
            f.write(zip_bytes)

    except (PermissionError, OSError):
        # El archivo está abierto en Microsoft Word u otra aplicación
        dir_name = os.path.dirname(target_path)
        base_name, ext = os.path.splitext(os.path.basename(target_path))
        target_path = os.path.join(dir_name, f"{base_name}_renumerado{ext}")
        with open(target_path, "wb") as f:
            f.write(zip_bytes)
        aviso_bloqueo = (
            f"El archivo original está abierto en Microsoft Word. "
            f"Para no bloquearte, se guardó como '{os.path.basename(target_path)}'. "
            f"Si deseas sobrescribir el original directamente, ciérralo en Word y pulsa de nuevo."
        )

    # Limpiar archivo temporal si quedó alguno
    tmp_candidate = (output_path if output_path else docx_path) + ".tmp"
    if os.path.exists(tmp_candidate):
        try:
            os.remove(tmp_candidate)
        except Exception:
            pass

    ultimo_emitido = start_num + total - 1
    siguiente_sugerido = ultimo_emitido + 1

    # Guardar en estado_secuencia.json para sugerencia inmediata en próximas ediciones
    try:
        target_fname = os.path.basename(target_path)
        aeronave, es_simulador = detectar_identificador_equipo(target_fname, new_doc_xml)
        estado = cargar_estado_secuencias()
        registro = {
            "archivo": target_fname,
            "aeronave": aeronave,
            "es_simulador": es_simulador,
            "tipo": "simulador" if es_simulador else "aeronave",
            "ultimo_numero": ultimo_emitido,
            "siguiente_sugerido": siguiente_sugerido,
            "prefijo": prefix,
            "digitos": digits,
            "paginas": total,
            "fecha_actualizacion": datetime.now().isoformat()
        }
        estado[target_fname] = registro
        estado[aeronave] = registro
        guardar_estado_secuencias(estado)
    except Exception as e:
        print(f"Aviso al guardar estado_secuencia.json: {e}")

    return {
        "status": "ok",
        "archivo": os.path.basename(target_path),
        "ruta": target_path,
        "paginas_procesadas": total,
        "prefijo": prefix,
        "inicio": start_num,
        "fin": ultimo_emitido,
        "ultimo_numero": ultimo_emitido,
        "siguiente_sugerido": siguiente_sugerido,
        "secuencia": f"{primer_resultado} -> {ultimo_resultado}",
        "primer_registro": primer_resultado,
        "ultimo_registro": ultimo_resultado,
        "aviso": aviso_bloqueo
    }


def listar_documentos_carpeta(directorio="Sequencia ATL"):
    """Lista todos los archivos docx de la carpeta dada con su información."""
    if not os.path.isdir(directorio):
        return []

    archivos = sorted(glob.glob(os.path.join(directorio, "*.docx")))
    # Ignorar archivos temporales de Word que empiezan por ~$
    archivos = [a for a in archivos if not os.path.basename(a).startswith("~$")]

    resultados = []
    for a in archivos:
        try:
            info = extraer_info_documento(a)
            resultados.append(info)
        except Exception as e:
            print(f"Error analizando {a}: {e}")
    return resultados


# Modo interactivo / CLI
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Renumerar secuencialmente talonarios Word ATL.")
    parser.add_argument("--archivo", "-a", help="Ruta al archivo .docx a renumerar")
    parser.add_argument("--carpeta", "-c", default="Sequencia ATL", help="Carpeta con archivos .docx")
    parser.add_argument("--inicio", "-i", type=int, default=1, help="Número inicial de la secuencia (ej: 1)")
    parser.add_argument("--prefijo", "-p", help="Prefijo personalizado (ej: 'LOG H-' o 'LOG ')")
    parser.add_argument("--digitos", "-d", type=int, default=4, help="Dígitos de relleno con ceros (ej: 4)")
    parser.add_argument("--todos", action="store_true", help="Renumerar todos los archivos en la carpeta")

    args = parser.parse_args()

    if args.todos:
        docs = listar_documentos_carpeta(args.carpeta)
        if not docs:
            print(f"No se encontraron archivos .docx en {args.carpeta}")
            sys.exit(1)
        print(f"\nRenumerando {len(docs)} archivos en lote desde el número {args.inicio}...")
        for d in docs:
            res = renumerar_documento(
                d["ruta_completa"],
                start_num=args.inicio,
                prefix=args.prefijo if args.prefijo is not None else d["prefijo_detectado"],
                digits=args.digitos
            )
            print(f" [OK] {d['aeronave']:<10} | {res['archivo']}: {res['secuencia']} ({res['paginas_procesadas']} págs)")
        print("\n¡Todos los documentos han sido renumerados correctamente!")

    elif args.archivo:
        res = renumerar_documento(
            args.archivo,
            start_num=args.inicio,
            prefix=args.prefijo,
            digits=args.digitos
        )
        print("\n[OK] Documento renumerado con éxito:")
        print(f"Archivo:    {res['archivo']}")
        print(f"Secuencia:  {res['secuencia']}")
        print(f"Total págs: {res['paginas_procesadas']}")

    else:
        print("=" * 60)
        print("  RENUMERADOR SECUENCIAL DE TALONARIOS ATL (WORD)")
        print("=" * 60)
        docs = listar_documentos_carpeta(args.carpeta)
        if not docs:
            print(f"No se encontraron archivos en la carpeta '{args.carpeta}'.")
            sys.exit(0)

        print(f"\nArchivos detectados en '{args.carpeta}':")
        for idx, d in enumerate(docs, 1):
            print(f"  [{idx}] {d['aeronave']:<10} | {d['archivo']:<40} | Prefijo: '{d['prefijo_detectado']}'")

        print("  [T] Procesar TODOS los archivos")
        print("  [Q] Salir")

        opc = input("\nSelecciona un número de archivo o 'T' para todos: ").strip().upper()
        if opc == 'Q':
            sys.exit(0)

        num_str = input("Número inicial de la secuencia [por defecto 1]: ").strip()
        start_val = int(num_str) if num_str.isdigit() else 1

        if opc == 'T':
            for d in docs:
                res = renumerar_documento(d["ruta_completa"], start_num=start_val, prefix=d["prefijo_detectado"])
                print(f" -> {res['archivo']}: {res['secuencia']}")
            print("\n¡Completado con éxito!")
        elif opc.isdigit() and 1 <= int(opc) <= len(docs):
            sel = docs[int(opc) - 1]
            pref_input = input(f"Prefijo a utilizar [Enter para '{sel['prefijo_detectado']}']: ")
            pref_val = pref_input if pref_input != "" else sel['prefijo_detectado']
            res = renumerar_documento(sel["ruta_completa"], start_num=start_val, prefix=pref_val)
            print(f"\n¡Éxito! {res['archivo']} -> {res['secuencia']} ({res['paginas_procesadas']} páginas)")
        else:
            print("Opción no válida.")
