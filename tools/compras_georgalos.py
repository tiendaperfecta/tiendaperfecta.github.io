#!/usr/bin/env python3
"""
compras_georgalos.py — Datos del panel Compras Georgalos (compras-georgalos/).

El panel es la copia en la central del tablero de Mariano
(marianozeballos-tp.github.io/compras-georgalos), que el actualizaba a mano. Este
script arma los datos todos los dias, con las mismas cuentas:

    compras-georgalos/datos.json  articulos (stock, venta, costo, kilos), remitos
                                  recibidos y objetivos del mes
    compras-georgalos/fecha.txt   "Ultima actualizacion: AAAA-MM-DD" (lo lee la central)

Fuentes:

    base propia   /api/catalogo/articulos      articulos de Georgalos (proveedor 101):
                                               descripcion, empresa, costo y unidades
                                               por bulto
                  /api/lineas-proveedor        renglones de venta de Georgalos de los
                                               ultimos 28 dias (por fecha de carga)
    Gescom        inventario/api/v1/get-stock  stock de ahora, sin lo reservado
                  compras/api/v1/get           remitos de Georgalos (REMI-I y REMI) con
                                               sus articulos: la base no guarda los
                                               renglones de las compras

    compras-georgalos/tablas.json (a mano): objetivos del mes, kilos por bulto,
    codigos de Georgalos, unidades por bulto mal cargadas en Gescom, codigos
    recodificados y clientes que no cuentan en la venta.

Cuentas (las del tablero de Mariano, verificadas contra sus numeros del 17/11/2026):

    venta    unidades de las ventas VEN (cantidad x unidad_factor) de las tres
             empresas, por fecha de carga. Las devoluciones DEV-RE no se restan. La
             venta de un codigo recodificado se suma al codigo nuevo. No cuentan
             los clientes de clientesExcluidos.
    periodo  28 dias corridos hasta ayer (24 habiles de lunes a sabado) y los
             ultimos 14.
    stock    depositos 0 y 10, sin lo reservado.
    remitos  REMI-I y REMI de Georgalos por fecha de carga; las facturas no se
             suman porque repiten los remitos. Bultos x kilos por bulto. El importe
             sin IVA sale del total del renglon dividido por (1 + IVA del articulo).

El sugerido, la cobertura y el avance del objetivo los calcula la pagina.

Secretos: BASE_CLAVE, GESCOM_REALM, GESCOM_CLIENT_ID, GESCOM_USERNAME y
GESCOM_PASSWORD. Si falta alguno o algo falla, corta sin tocar nada y queda
publicado el dato anterior.
"""
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gescom  # noqa: E402  (login directo a Gescom; NO se llama a usar_base)

DIR = Path(__file__).resolve().parent.parent / "compras-georgalos"
BASE = "https://base.tienda-perfecta.workers.dev"
PROVEEDOR = "101"
DEPOSITOS = {"0", "10"}
REMITOS = {"REMI-I", "REMI"}
INICIO_REMITOS = date(2026, 10, 1)   # primer mes del objetivo
IVA = {"I21": 0.21, "I105": 0.105, "I27": 0.27, "I0": 0.0, "EXE": 0.0}
AR = timezone(timedelta(hours=-3))


def cod(v):
    return str(v if v is not None else "").strip()


def sin_guion_bajo(d):
    return {k: v for k, v in d.items() if not k.startswith("_")}


# ---------------------------------------------------------------- lecturas

def base_get(ruta, params=None):
    for intento in range(3):
        try:
            r = requests.get(BASE + ruta, params=params, timeout=240,
                             headers={"Authorization": "Bearer " + os.environ["BASE_CLAVE"].strip()})
            if r.status_code < 500:
                break
        except requests.ConnectionError:
            if intento == 2:
                raise
        time.sleep(10 * (intento + 1))
    r.raise_for_status()
    return r.json()


class Gescom:
    def __init__(self):
        self.s = requests.Session()
        self.tok = gescom._token(self.s)

    def get(self, ruta, params):
        for intento in range(3):
            try:
                r = self.s.get(gescom.API + "/data/cmd/" + ruta, params=params, timeout=180,
                               headers={"Authorization": "Bearer " + self.tok, "Accept": "application/json"})
                if r.status_code < 500:
                    break
            except requests.ConnectionError:
                if intento == 2:
                    raise
            time.sleep(10 * (intento + 1))
        r.raise_for_status()
        d = r.json()
        return d if isinstance(d, list) else (d.get("data") or [])


def stock_ahora(api):
    """Unidades libres (sin reservas) por articulo, depositos 0 y 10."""
    stock = {}
    for s in api.get("inventario/api/v1/get-stock", {}):
        c = cod(s.get("codigoItem"))
        u = sum((x.get("cantidad") or 0) for x in s.get("stock") or []
                if cod(x.get("codigoDeposito")) in DEPOSITOS)
        stock[c] = stock.get(c, 0) + u
    return stock


def compras(api, desde, hasta):
    todas, pagina = [], 0
    while True:
        lote = api.get("compras/api/v1/get", {
            "fechadesde": desde.isoformat(), "fechahasta": hasta.isoformat() + "T23:59:59",
            "proveedores": PROVEEDOR, "pagesize": 500, "pagestoskip": pagina})
        todas.extend(lote)
        if len(lote) < 500 or pagina >= 20:
            return todas
        pagina += 1
        time.sleep(2)


# ---------------------------------------------------------------- cuentas

def kilos_estimados(desc, upb):
    """Kilos por bulto a partir de los gramos de la descripcion (X 100GR, 24X80 GR, 3.4K)."""
    m = re.findall(r"(\d+(?:[.,]\d+)?)\s*(KG|K|GRS?|G)\b", desc.upper())
    if not m or not upb:
        return None
    n, u = m[-1]
    n = float(n.replace(",", "."))
    return round(n * upb / 1000 if u.startswith("G") else n * upb, 3)


def remitos(crudo, articulos, kilos):
    """Remitos de Georgalos -> [fecha carga, numero, fecha comprobante, comentario, items, tipo]."""
    salida = []
    for c in crudo:
        tipo = (c.get("codigoTipoDeComprobante") or "").upper()
        if tipo not in REMITOS or cod(c.get("codigoProveedor")) not in ("", PROVEEDOR):
            continue
        items = []
        for it in c.get("items") or []:
            k = cod(it.get("codigoItem"))
            cant = (it.get("cantidad") or 0) * (it.get("unidadFactor") or 1)   # unidades segun Gescom
            if not k or cant <= 0:
                continue
            a = articulos.get(k) or {}
            upb_gescom = a.get("upbGescom") or it.get("unidadFactor") or 1
            bultos = round(cant / upb_gescom, 2)
            kg = round(bultos * (kilos.get(k) or [0])[0], 1)
            neto = (it.get("importeTotal") or 0) / (1 + IVA.get(a.get("iva"), 0.21))
            items.append([k, bultos, "bultos", kg, round(neto, 2)])
        if items:
            salida.append([(c.get("fechaCarga") or "")[:10], c.get("numeroComprobante"),
                           (c.get("fechaComprobante") or "")[:10], (c.get("comentario") or "").strip(),
                           items, tipo])
    return sorted(salida, key=lambda r: (r[0], r[1] or 0))


def main():
    faltan = [k for k in ("BASE_CLAVE", "GESCOM_REALM", "GESCOM_CLIENT_ID", "GESCOM_USERNAME", "GESCOM_PASSWORD")
              if not os.environ.get(k, "").strip()]
    if faltan:
        sys.exit("Faltan los secretos %s: no se actualiza nada." % ", ".join(faltan))

    tablas = json.loads((DIR / "tablas.json").read_text(encoding="utf-8"))
    recod = sin_guion_bajo(tablas["recodificados"])
    excluidos = set(sin_guion_bajo(tablas["clientesExcluidos"]))
    upb_real = sin_guion_bajo(tablas["unidadesPorBulto"])
    kilos = sin_guion_bajo(tablas["kilosPorBulto"])
    sc = sin_guion_bajo(tablas["codigoGeorgalos"])

    ahora = datetime.now(AR)
    fin = ahora.date() - timedelta(days=1)
    d28, d14 = fin - timedelta(days=27), fin - timedelta(days=13)

    # Articulos de Georgalos (cada codigo esta en una sola empresa)
    arts = {}
    for a in base_get("/api/catalogo/articulos"):
        if cod(a.get("codigoProveedor")) != PROVEEDOR:
            continue
        k = cod(a.get("codigo"))
        upb = a.get("unidadesPorBulto") or 1
        arts[k] = {"e": cod(a.get("codigoEmpresa")), "desc": re.sub(r"\s+", " ", a.get("descripcion") or "").strip(),
                   "cb": a.get("precioCosto") or 0, "upbGescom": upb, "upb": upb_real.get(k, upb),
                   "iva": a.get("codigoAlicuotaIva")}
    print("articulos Georgalos: %d" % len(arts))
    # Kilos por bulto: los de la planilla y, si no estan, estimados por los gramos de la descripcion
    for k, a in arts.items():
        if k not in kilos:
            e = kilos_estimados(a["desc"], a["upb"])
            if e:
                kilos[k] = [e, "e"]

    # Venta de los ultimos 28 dias
    venta = {}
    lineas = base_get("/api/lineas-proveedor", {"proveedor": PROVEEDOR, "desde": d28.isoformat(),
                                                "hasta": fin.isoformat(), "por": "pedido"})
    for l in lineas:
        if l.get("tipo") != "VEN" or cod(l.get("cli")) in excluidos:
            continue
        k = recod.get(cod(l.get("item")), cod(l.get("item")))
        v = venta.setdefault(k, {"u28": 0, "u14": 0, "cli": set(), "f1": None, "f2": None})
        u, fp = l.get("cant") or 0, l.get("fp") or ""
        v["u28"] += u
        if fp >= d14.isoformat():
            v["u14"] += u
        v["cli"].add(cod(l.get("cli")))
        v["f1"] = min(v["f1"] or fp, fp)
        v["f2"] = max(v["f2"] or fp, fp)
    print("renglones de venta %s a %s: %d" % (d28, fin, len(lineas)))

    api = Gescom()
    stock = stock_ahora(api)
    for viejo, nuevo in recod.items():
        stock[nuevo] = stock.get(nuevo, 0) + stock.pop(viejo, 0)

    # Remitos: se vuelven a pedir desde el mes anterior; lo de antes queda como estaba
    previo = {}
    try:
        previo = json.loads((DIR / "datos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    desde = max(INICIO_REMITOS, (fin.replace(day=1) - timedelta(days=1)).replace(day=1))
    if not previo.get("remitos"):
        desde = INICIO_REMITOS
    nuevos = remitos(compras(api, desde, ahora.date()), arts, kilos)
    rec = [r for r in previo.get("remitos", []) if r[0] < desde.isoformat()] + nuevos
    print("remitos desde %s: %d (en total %d)" % (desde, len(nuevos), len(rec)))

    # Filas del sugerido: articulos con stock o con venta en el periodo
    filas, kg_out, sc_out, upb_fix, desc = [], {}, {}, {}, {}
    for k, a in arts.items():
        if k in recod:
            continue
        v, st = venta.get(k), round(stock.get(k, 0), 2)
        if st <= 0 and not v:
            continue
        fila = [k, a["e"], a["desc"], a["cb"], a["upb"], st]
        fila += [round(v["u28"], 2), round(v["u14"], 2), len(v["cli"]), v["f1"], v["f2"]] if v else [0, 0, 0]
        if k in recod.values():
            fila += [None] * (11 - len(fila)) + [1]
        filas.append(fila)
    filas.sort(key=lambda f: -f[6])
    codigos = {f[0] for f in filas} | {i[0] for r in rec for i in r[4]}
    for k in sorted(codigos, key=lambda x: int(x) if x.isdigit() else 0):
        a = arts.get(k) or {}
        if k in kilos:
            kg_out[k] = kilos[k]
        if k in sc:
            sc_out[k] = sc[k]
        if a and a["upb"] != a["upbGescom"]:
            upb_fix[k] = "Gescom dice %s por bulto" % a["upbGescom"]
        if a:
            desc[k] = a["desc"]

    datos = {
        "generado": ahora.strftime("%Y-%m-%dT%H:%M%z"),
        "stock": ahora.strftime("%Y-%m-%d %H:%M"),
        "periodo": {"desde28": d28.isoformat(), "desde14": d14.isoformat(), "fin": fin.isoformat()},
        "objetivos": sin_guion_bajo(tablas["objetivos"]),
        "excluidos": sin_guion_bajo(tablas["clientesExcluidos"]),
        "articulos": filas,
        "remitos": rec,
        "kilos": kg_out,
        "codigoGeorgalos": sc_out,
        "upbFix": upb_fix,
        "desc": desc,
    }
    (DIR / "datos.json").write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")) + "\n",
                                    encoding="utf-8", newline="\n")
    (DIR / "fecha.txt").write_text("Ultima actualizacion: %s\n" % ahora.date().isoformat(),
                                   encoding="utf-8", newline="\n")
    print("listo: %d articulos, %d remitos, stock de las %s" % (len(filas), len(rec), datos["stock"]))


if __name__ == "__main__":
    main()
