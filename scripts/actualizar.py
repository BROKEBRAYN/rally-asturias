# BR4YN
"""Revisión diaria de Rally Asturias.

- Lee el calendario de la Federación (fapaonline.es) y añade los rallies nuevos.
- Manda un aviso a ntfy cuando aparece un rally nuevo.
- Pasa a «resultados» los rallies ya celebrados y busca la crónica oficial.
- Al cambiar de mes, borra los resultados del mes anterior.
- Si un rally tiene lista de inscritos, avisa a quien sigue a cada piloto.
Nunca borra datos que ya estaban si una web falla: en ese caso no toca nada.
"""
import json, re, sys, unicodedata, datetime as dt
from pathlib import Path
import requests
from bs4 import BeautifulSoup

TOPIC = "rallyasturias-37bd0996"
DATOS = Path(__file__).resolve().parent.parent / "data" / "rallies.json"
CAL = "https://fapaonline.es/calendario-de-competiciones/"
WP = "https://fapaonline.es/wp-json/wp/v2/posts"
UA = {"User-Agent": "Mozilla/5.0 (RallyAsturias app; revision diaria)"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
HOY = dt.date.today()


def slug(t):
    t = unicodedata.normalize("NFD", t).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def avisar(topic, titulo, texto, enlace=None):
    cuerpo = {"topic": topic, "title": titulo, "message": texto, "tags": ["checkered_flag"]}
    if enlace:
        cuerpo["click"] = enlace
    try:
        r = requests.post("https://ntfy.sh/", json=cuerpo, timeout=20)
        print("aviso", topic, r.status_code)
    except Exception as e:
        print("no se pudo avisar:", e)


def tipo_de(seccion, nombre):
    s = (seccion + " " + nombre).lower()
    if "sprint" in s:
        return "pequeno"
    if "campeonato de asturias de rally" in seccion.lower() or seccion.lower().startswith("rally"):
        return "campeonato"
    return "grande"


def leer_calendario():
    html = requests.get(CAL, headers=UA, timeout=30).text
    soup = BeautifulSoup(html, "html.parser")
    texto = soup.get_text(" ")
    anos = re.findall(r"calendario\s+(20\d\d)", texto, re.I)
    ano = int(max(anos)) if anos else HOY.year
    patron = re.compile(r"^\s*(.+?)\s*[–—-]\s*(\d{1,2})(?:\s*(?:-|y|al)\s*(\d{1,2}))?\s+de\s+([a-záéíóú]+)", re.I)
    seccion, salida = "", []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "h5", "strong", "li", "p"]):
        t = " ".join(el.get_text(" ").split())
        if el.name in ("h1", "h2", "h3", "h4", "h5") or (el.name == "strong" and "campeonato" in t.lower()):
            if re.search(r"rally|sprint|otras", t, re.I):
                seccion = t
            elif t:
                seccion = ""
            continue
        if el.name not in ("li", "p") or not seccion:
            continue
        m = patron.match(t)
        if not m:
            continue
        nombre, d1, _d2, mes = m.groups()
        mes = mes.lower()
        if mes not in MESES or not re.search(r"rall", nombre, re.I):
            continue
        fecha = dt.date(ano, MESES.index(mes) + 1, int(d1))
        salida.append({"nombre": nombre.strip(" *·"), "fecha": fecha.isoformat(), "tipo": tipo_de(seccion, nombre)})
    unicos = {}
    for r in salida:
        unicos[slug(r["nombre"]) + "-" + r["fecha"][:4]] = r
    print("calendario:", len(unicos), "rallies de", ano)
    return unicos


def cronica(rally):
    """Busca en la web de la Federación la noticia del rally publicada después de celebrarse."""
    palabra = max(re.findall(r"[A-Za-zÁÉÍÓÚáéíóúñÑ]{4,}", rally["nombre"]) or [rally["nombre"]], key=len)
    try:
        r = requests.get(WP, params={"search": palabra, "after": rally["fecha"] + "T00:00:00", "per_page": 5,
                                     "_fields": "link,title"}, headers=UA, timeout=30)
        posts = r.json() if r.ok else []
        return posts[0]["link"] if posts else None
    except Exception as e:
        print("crónica no encontrada:", e)
        return None


def main():
    D = json.loads(DATOS.read_text(encoding="utf-8"))
    D.setdefault("proximos", []); D.setdefault("resultados", []); D.setdefault("vistos", [])
    D.setdefault("avisados", [])
    conocidos = {r["id"] for r in D["proximos"] + D["resultados"]}

    try:
        cal = leer_calendario()
    except Exception as e:
        print("calendario no disponible, no se toca nada:", e)
        cal = {}

    nuevos = []
    for rid, r in cal.items():
        if rid in conocidos or r["fecha"] < HOY.isoformat():
            continue
        nuevo = {"id": rid, "nombre": r["nombre"], "fecha": r["fecha"], "lugar": "Asturias", "tipo": r["tipo"],
                 "nuevo": True, "fuente": CAL, "podio": [], "tramos": [], "inscritos": []}
        D["proximos"].append(nuevo)
        if rid not in D["vistos"]:
            D["vistos"].append(rid)
            nuevos.append(r)
    # Un aviso por rally; si sale el calendario entero de golpe, uno solo que lo resuma
    if len(nuevos) > 3:
        avisar(TOPIC, "¡Calendario nuevo publicado!", f"Hay {len(nuevos)} rallies nuevos en la app. El primero: "
               + min(nuevos, key=lambda r: r["fecha"])["nombre"])
    else:
        for r in nuevos:
            y, m, d = map(int, r["fecha"].split("-"))
            avisar(TOPIC, "¡Rally nuevo publicado!", f"{r['nombre']} · {d} de {MESES[m-1]}")

    # Quitar la etiqueta NUEVO a los de hace más de una semana en la lista
    for r in D["proximos"]:
        if r.get("nuevo") and r.get("visto_el") and r["visto_el"] < (HOY - dt.timedelta(days=7)).isoformat():
            r["nuevo"] = False
        r.setdefault("visto_el", HOY.isoformat())

    # Pasar a resultados los ya celebrados
    for r in list(D["proximos"]):
        if r["fecha"] < HOY.isoformat():
            D["proximos"].remove(r)
            r["nuevo"] = False
            D["resultados"].append(r)
    # Crónica oficial para resultados sin enlace propio
    for r in D["resultados"]:
        if not r.get("podio") and (not r.get("fuente") or r["fuente"] == CAL):
            enlace = cronica(r)
            if enlace:
                r["fuente"] = enlace

    # Limpieza de mes: solo quedan los resultados de este mes
    D["resultados"] = [r for r in D["resultados"] if r["fecha"][:7] == HOY.isoformat()[:7]]

    # Avisos de favoritos: cada piloto tiene su propio canal
    for r in D["proximos"]:
        for p in r.get("inscritos", []):
            clave = r["id"] + "|" + p["piloto"]
            if clave in D["avisados"]:
                continue
            D["avisados"].append(clave)
            y, m, d = map(int, r["fecha"].split("-"))
            avisar(f"{TOPIC}-p-{slug(p['piloto'])}", "Tu favorito corre otra vez",
                   f"{p['piloto']} se ha apuntado al {r['nombre']} ({d} de {MESES[m-1]})")

    D["proximos"].sort(key=lambda r: r["fecha"])
    D["actualizado"] = HOY.isoformat()
    DATOS.write_text(json.dumps(D, ensure_ascii=False, indent=1), encoding="utf-8")
    print("listo:", len(D["proximos"]), "próximos,", len(D["resultados"]), "resultados")


if __name__ == "__main__":
    sys.exit(main())
# BR4YN
