"""Fase 4: conectores de BOCYL (CSV de datos abiertos) y DOUE (SPARQL de la Oficina de Publicaciones).

Los dos devuelven elementos con la MISMA estructura que el conector del BOE, para que el resto del
agente (filtro, clasificación, IA, informe, web) funcione sin cambios:
  id, titulo, seccion_codigo, seccion, departamento, epigrafe, url_html, url_pdf,
  fuente, fecha_iso, ventana (True = se consulta una ventana de días y se evitan repetidos)

IMPORTANTE: el formato real del CSV del BOCYL no se ha podido comprobar al escribir este código; las columnas
se detectan por su nombre y, si no se reconocen, el error lista las que hay para ajustarlo.
Use `python vigilancia.py --sondeo` para ver la estructura real en el log.
"""
import csv
import hashlib
import io
import json
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta

import requests

CABECERAS = {
    "User-Agent": "legislacion-tte/1.0 (vigilancia normativa personal)",
    "Accept-Language": "es,spa;q=0.9",
}
ULTIMA_FECHA_BOCYL = None  # fecha más reciente que trae el CSV (para avisar si no está al día)
CSV_BOCYL = "https://datosabiertos.jcyl.es/web/jcyl/risp/es/sector-publico/bocyl/1284948181134.csv"
SPARQL_URL = "https://publications.europa.eu/webapi/rdf/sparql"


def _norm(t):
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c)).strip()


def _https(u):
    """El CSV trae http://; la web solo admite enlaces https y bocyl.jcyl.es los sirve por https."""
    return "https://" + u[len("http://"):] if u.lower().startswith("http://") else u


def _id_seguro(t):
    return re.sub(r"[^A-Za-z0-9_.-]", "-", t)[:120].strip("-")


# ----------------------------------------------------------------------------
# BOCYL
# ----------------------------------------------------------------------------
FORMATOS_FECHA = ("%d/%m/%Y", "%Y-%m-%d", "%Y%m%d", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%Y")


def parsear_fecha(s):
    s = re.split(r"[T ]", (s or "").strip())[0]
    for f in FORMATOS_FECHA:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def detectar_columnas(cabecera):
    n = [_norm(h) for h in cabecera]

    def buscar(*claves):
        for clave in claves:
            for i, h in enumerate(n):
                if clave in h:
                    return i
        return None

    return {
        "titulo": buscar("titulo", "sumario", "descripcion", "denominacion", "asunto", "texto"),
        "fecha": buscar("fecha publicacion", "fecha de publicacion", "fecha boletin", "fecha"),
        "url": buscar("html", "enlace", "url", "link", "pdf"),
        "pdf": buscar("pdf"),
        "seccion": buscar("seccion", "apartado", "categoria"),
        "subseccion": buscar("subseccion"),
        "organismo": buscar("organismo", "consejeria", "departamento", "emisor", "entidad"),
        "id": buscar("identificador", "codigo", "id"),
    }


def descargar_csv_bocyl(url=CSV_BOCYL):
    r = requests.get(url, headers=CABECERAS, timeout=180)
    r.raise_for_status()
    try:
        texto = r.content.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = r.content.decode("latin-1")
    primera = texto.split("\n", 1)[0]
    delim = max("#;\t|,", key=primera.count)  # el CSV del BOCYL separa con '#'
    if delim == "#":  # sin comillas: los títulos pueden contener comillas sueltas
        filas = csv.reader(io.StringIO(texto), delimiter="#", quoting=csv.QUOTE_NONE)
    else:
        filas = csv.reader(io.StringIO(texto), delimiter=delim)
    cabecera = next(filas, [])
    return cabecera, filas, delim


def bocyl(desde, hasta, conf):
    """Disposiciones del BOCYL publicadas entre `desde` y `hasta` (ambas incluidas)."""
    cabecera, filas, _ = descargar_csv_bocyl(conf.get("csv_url") or CSV_BOCYL)
    col = detectar_columnas(cabecera)
    if col["titulo"] is None or col["fecha"] is None:
        raise ValueError("No se reconocen las columnas del CSV del BOCYL. Columnas encontradas: "
                         + " | ".join(cabecera))
    global ULTIMA_FECHA_BOCYL
    ULTIMA_FECHA_BOCYL = None
    items = []

    def celda(fila, clave):
        i = col[clave]
        return fila[i].strip() if i is not None and i < len(fila) else ""

    for fila in filas:
        f = parsear_fecha(celda(fila, "fecha"))
        if f is not None and (ULTIMA_FECHA_BOCYL is None or f > ULTIMA_FECHA_BOCYL):
            ULTIMA_FECHA_BOCYL = f
        if f is None or not (desde <= f <= hasta):
            continue
        titulo = celda(fila, "titulo")
        seccion = celda(fila, "seccion")
        # Se omiten anuncios y nombramientos/oposiciones: no son normativa de transporte.
        if _norm(titulo).startswith(("anuncio", "informacion publica", "notificacion")):
            continue  # trámites y avisos, no normativa
        if not titulo or "anuncio" in _norm(seccion) or "autoridades y personal" in _norm(celda(fila, "subseccion")):
            continue
        url = _https(celda(fila, "url"))
        pdf = _https(celda(fila, "pdf"))
        ident = celda(fila, "id")
        m = re.search(r"BOCYL-D-\d{8}-\d+(?:-\d+)?", url + " " + pdf + " " + ident)
        if m:
            ident = m.group(0)
        elif not ident:
            ident = "h" + hashlib.sha1((titulo + f.isoformat()).encode()).hexdigest()[:12]
        items.append({
            "id": _id_seguro("BOCYL-" + ident.replace("BOCYL-", "")),
            "titulo": titulo,
            "seccion_codigo": "1",
            "seccion": seccion or "BOCYL",
            "departamento": celda(fila, "organismo") or "Junta de Castilla y León",
            "epigrafe": "",
            "url_html": url if url.startswith("http") else "https://bocyl.jcyl.es/",
            "url_pdf": pdf if pdf.startswith("http") and pdf != url else None,
            "fuente": "BOCYL",
            "fecha_iso": f.isoformat(),
            "ventana": True,
        })
    return items


# ----------------------------------------------------------------------------
# DOUE
# ----------------------------------------------------------------------------
# Primer filtro amplio, en la propia consulta, para que la respuesta sea pequeña.
# El filtro fino (materias, normas ancla) se aplica después en vigilancia.evaluar_item.
REGEX_AMPLIA = ("transport|carretera|tac[oó]graf|conductor|veh[ií]culo|movilidad|autob[uú]s|mercanc|"
                "viajeros|cabotaje|cami[oó]n|561/2006|165/2014|1071/2009|1072/2009|1073/2009|2020/105[4-7]|2002/15|2003/59")

SPARQL = """prefix cdm: <http://publications.europa.eu/ontology/cdm#>
prefix owl: <http://www.w3.org/2002/07/owl#>
prefix xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT DISTINCT ?celex ?date ?title WHERE {{
  ?work cdm:work_date_document ?date .
  FILTER(?date >= "{desde}"^^xsd:date && ?date <= "{hasta}"^^xsd:date)
  ?work owl:sameAs ?c .
  FILTER(STRSTARTS(STR(?c), "http://publications.europa.eu/resource/celex/3"))
  ?e cdm:expression_belongs_to_work ?work .
  ?e cdm:expression_title ?title .
  FILTER(lang(?title) = "es")
  FILTER(REGEX(STR(?title), "{regex}", "i"))
  BIND(REPLACE(STR(?c), "^.*/celex/", "") AS ?celex)
}} ORDER BY DESC(?date) LIMIT 2000"""

TIPOS_CELEX = {"R": "Reglamento UE", "L": "Directiva UE", "D": "Decisión UE"}


def consulta_doue(desde, hasta, conf):
    q = SPARQL.format(desde=desde.isoformat(), hasta=hasta.isoformat(), regex=conf.get("regex") or REGEX_AMPLIA)
    r = requests.get(conf.get("sparql_url") or SPARQL_URL,
                     params={"query": q, "format": "application/sparql-results+json"},
                     headers={**CABECERAS, "Accept": "application/sparql-results+json"}, timeout=180)
    r.raise_for_status()
    return r.json()["results"]["bindings"]


def doue(desde, hasta, conf):
    """Actos de legislación de la UE (CELEX sector 3) con fecha de documento entre `desde` y `hasta`."""
    filas = consulta_doue(desde, hasta, conf)
    items, vistos = [], set()
    for f in filas:
        celex = f["celex"]["value"].strip()
        if celex in vistos:
            continue
        vistos.add(celex)
        m = re.match(r"^3(\d{4})([A-Z])(\d+)(.*)$", celex)
        tipo = None
        if m:
            tipo = "Corrección de errores" if m.group(4).strip() else TIPOS_CELEX.get(m.group(2))
        base = f"https://eur-lex.europa.eu/legal-content/ES/TXT/?uri=CELEX:{celex}"
        items.append({
            "id": _id_seguro("CELEX-" + celex),
            "titulo": " ".join(f["title"]["value"].split()),
            "seccion_codigo": "1",
            "seccion": "Legislación de la Unión Europea",
            "departamento": "Unión Europea",
            "epigrafe": "",
            "url_html": base,
            "url_pdf": f"https://eur-lex.europa.eu/legal-content/ES/TXT/PDF/?uri=CELEX:{celex}",
            # Vías oficiales de Cellar (negociación de contenido). La web de EUR-Lex exige una comprobación
            # anti-robots y no se utiliza.
            # Comprobado en el sondeo: solo esta variante devuelve el texto (las demás dan 404).
            "urls_texto": [(f"https://publications.europa.eu/resource/celex/{celex}", "application/xhtml+xml")],
            "fuente": "DOUE",
            "fecha_iso": hasta.isoformat(),               # fecha de detección: el acto puede haberse adoptado antes
            "fecha_documento": f["date"]["value"][:10],
            "tipo_forzado": tipo,
            "ventana": True,
        })
    return items


# ----------------------------------------------------------------------------
# Sondeo: muestra la estructura real de cada fuente (para ajustar el código con datos reales)
# ----------------------------------------------------------------------------
def sondeo(cfg, evaluar=None, sospechoso=None):
    hoy = date.today()
    print("===== SONDEO BOCYL =====")
    try:
        cabecera, filas, delim = descargar_csv_bocyl((cfg.get("fuentes", {}).get("bocyl") or {}).get("csv_url") or CSV_BOCYL)
        print("Separador:", repr(delim))
        print("Columnas:", cabecera)
        col = detectar_columnas(cabecera)
        print("Detección automática:", {k: (cabecera[v] if v is not None else None) for k, v in col.items()})
        todas = list(filas)
        print("Filas totales:", len(todas))
        for fila in todas[:3]:
            print("  Fila de ejemplo:", fila)
        if col["fecha"] is not None:
            fechas = [d for d in (parsear_fecha(f[col["fecha"]]) for f in todas if len(f) > col["fecha"]) if d]
            if fechas:
                print("Fecha más antigua:", min(fechas), "| más reciente:", max(fechas))
        its = bocyl(hoy - timedelta(days=30), hoy, cfg.get("fuentes", {}).get("bocyl") or {})
        print("Fecha más reciente del CSV:", ULTIMA_FECHA_BOCYL)
        print(f"Disposiciones de los últimos 30 días (sin anuncios ni personal): {len(its)}")
        if evaluar:
            cand = [i for i in its if evaluar(i)]
            sosp = [i for i in its if not evaluar(i) and sospechoso and sospechoso(i)]
            print(f"  Candidatas según el filtro: {len(cand)} | descartadas con palabras sospechosas: {len(sosp)}")
            for i in cand[:15]:
                print("  [CANDIDATA]", i["fecha_iso"], i["id"], "|", i["titulo"][:260])
            for i in sosp[:15]:
                print("  [descartada, revisar]", i["fecha_iso"], i["id"], "|", i["titulo"][:260])
    except Exception as e:
        print(f"✘ BOCYL falló: {type(e).__name__}: {e}")
    print("\n===== SONDEO DOUE =====")
    try:
        its = doue(hoy - timedelta(days=30), hoy, cfg.get("fuentes", {}).get("doue") or {})
        print(f"Actos de los últimos 30 días con palabras de transporte: {len(its)}")
        for it in its[:30]:
            marca = ("[CANDIDATA]" if evaluar(it) else "[descartada]") if evaluar else "-"
            print(" ", marca, it["fecha_documento"], it["id"], it.get("tipo_forzado"), "|", it["titulo"][:300])
        if its:
            print("Descarga de texto de prueba (vías oficiales de Cellar):")
            for u, accept in its[0]["urls_texto"]:
                try:
                    r = requests.get(u, headers={**CABECERAS, "Accept": accept}, timeout=60)
                    print(f"  Accept={accept} -> HTTP {r.status_code}, {len(r.content)} bytes, {r.headers.get('content-type')}")
                except Exception as e:
                    print(f"  Accept={accept} -> {type(e).__name__}: {e}")
    except Exception as e:
        print(f"✘ DOUE falló: {type(e).__name__}: {e}")
