#!/usr/bin/env python3
"""
panel_pepsico_datos.py — Datos del Panel PepsiCo (disponibilidad/) sin depender de la PC de Mariano.

El panel es la copia de la web de Mariano (marianozeballos-tp/panel-pepsico). Sus datos los
publicaba solo una tarea en la PC de Mariano; si la PC no corria, el panel quedaba viejo. Este
script arma en la central, con las mismas cuentas, los dos archivos que salen de Gescom:

    disponibilidad/datos/pedido.json    pedido sugerido (pestaña Pedido sugerido, y el stock y
                                        los bultos que muestra Disponibilidad)
    disponibilidad/datos/recibido.json  remitos de ingreso de PepsiCo por mes y articulo
                                        (pestañas Objetivo de compra y Disponibilidad)

Lo que Mariano carga a mano en su panel de claude.ai (objetivo del mes, articulos activos,
camiones en camino y negados) se sigue leyendo de su web: ver disponibilidad/claude-shim.js.

Fuentes:

    base propia  /api/catalogo/articulos           articulos (descripcion, bulto, costo, peso)
                 /gescom/.../get-stock             la foto de stock de las 04:30
                 /api/estado                       de que dia es esa foto
                 /api/lineas-proveedor             renglones de venta de PepsiCo, 28 dias
    Gescom       compras/api/v1/get                compras del proveedor 100 con sus
                                                   renglones (la base no guarda los renglones)

Cuentas, copiadas de los scripts de Mariano:

    pedido    pedido-pepsico.sql: 14 dias de stock en el deposito 0, entrega en el dia, venta
              promedio de los 28 dias anteriores al ultimo dia con pedidos, y a la foto de stock
              se le descuenta la venta estimada de los dias que pasaron desde que se saco.
    recibido  recibido-pepsico.ps1: remitos REMI-I por fecha del comprobante (las facturas
              repiten los renglones y no se suman), con la factura que les corresponde.

Secretos: BASE_CLAVE, GESCOM_REALM, GESCOM_CLIENT_ID, GESCOM_USERNAME y GESCOM_PASSWORD.
Cada archivo se escribe solo si su parte salio bien: si una falla, queda publicado el anterior
y el script termina con error para que se vea en Actions.
"""
import json
import math
import os
import sys
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gescom  # noqa: E402  (login directo a Gescom; NO se llama a usar_base)

DIR = Path(__file__).resolve().parent.parent / "disponibilidad" / "datos"
BASE = "https://base.tienda-perfecta.workers.dev"
PROVEEDOR = "100"
EMPRESA = "1"
COBERTURA = 14          # dias de stock objetivo
PLAZO = 0               # dias hasta la entrega
INICIO_RECIBIDO = "2026-08-01"
AR = timezone(timedelta(hours=-3))


def cod(v):
    return str(v if v is not None else "").strip()


def num(x):
    """Como los devuelve la base (numeros de JavaScript): 12.0 se escribe 12."""
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, float) and x.is_integer():
        return int(x)
    return x


def redondear(x, n=0):
    """ROUND de SQLite: redondea el valor binario exacto (64.35 es en realidad 64.3499..., da 64.3)
    y una mitad exacta va lejos del cero (2.5 da 3)."""
    if x is None:
        return None
    d = Decimal(float(x)).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP)
    return num(float(d))


def redondear_ps(x, n):
    """[math]::Round de PowerShell (el de recibido-pepsico.ps1): multiplica, y la mitad va al par
    (316.05 da 316, 285.95 da 286)."""
    p = 10 ** n
    return num(round(x * p) / p)


def guardar(nombre, doc):
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / nombre).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n",
                              encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- lecturas

def base_get(ruta, params=None):
    for intento in range(3):
        try:
            r = requests.get(BASE + ruta, params=params, timeout=90,
                             headers={"Authorization": "Bearer " + os.environ["BASE_CLAVE"].strip()})
            if r.status_code < 500:
                break
        except (requests.ConnectionError, requests.Timeout):  # la base a veces tarda en contestar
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
                r = self.s.get(gescom.API + "/data/cmd/" + ruta, params=params, timeout=90,
                               headers={"Authorization": "Bearer " + self.tok, "Accept": "application/json"})
                if r.status_code < 500:
                    break
            except (requests.ConnectionError, requests.Timeout):  # Gescom a veces tarda en contestar
                if intento == 2:
                    raise
            time.sleep(10 * (intento + 1))
        r.raise_for_status()
        d = r.json()
        return d if isinstance(d, list) else (d.get("data") or [])


def aplanar(lista):
    # Algunas respuestas de Gescom vienen envueltas: [[...]] en vez de [...].
    if lista and all(isinstance(x, list) for x in lista):
        return [y for x in lista for y in x]
    return lista


# ---------------------------------------------------------------- pedido sugerido

def fecha_de_la_foto():
    """Dia de la foto de stock. La base la saca a las 04:30 en la misma corrida que las compras
    y las deudas, y /api/estado da la hora en que terminaron: la ultima de las dos."""
    est = base_get("/api/estado")
    horas = [c.get("actualizado") or "" for c in est.get("cursores") or []
             if c.get("clave") in ("ok-compras", "ok-deudas")]
    if not horas or not max(horas):
        raise RuntimeError("la base no dice cuando saco la ultima foto de stock")
    return max(horas)[:10]


def pedido(articulos, hoy):
    # Articulos de PepsiCo de la empresa 1, sin el rubro pepsico-1 (envases, pallets, exhibidores).
    # Como en el SQL, un articulo sin rubro tampoco entra.
    art = {}
    for a in articulos:
        rubro = a.get("codigoRubro")
        if (cod(a.get("codigoProveedor")) != PROVEEDOR or cod(a.get("codigoEmpresa")) != EMPRESA
                or rubro is None or rubro == "pepsico-1"):
            continue
        art[cod(a.get("codigo"))] = a

    foto = aplanar(base_get("/gescom/data/cmd/inventario/api/v1/get-stock"))
    fecha_stock = fecha_de_la_foto()
    dep0 = {}
    for e in foto:
        k = cod(e.get("codigoItem"))
        dep0[k] = dep0.get(k, 0) + sum((s.get("cantidad") or 0) for s in e.get("stock") or []
                                       if cod(s.get("codigoDeposito")) == "0")

    # La venta: los 28 dias anteriores al ultimo dia con pedidos cargados. Se pide en dos tramos
    # (como pepsico_ventas.py, la base contesta mejor con menos de un mes por vez).
    lineas = []
    for desde, hasta in ((40, 21), (20, 0)):
        lineas += base_get("/api/lineas-proveedor", {"proveedor": PROVEEDOR, "por": "pedido",
                                                     "desde": (hoy - timedelta(days=desde)).isoformat(),
                                                     "hasta": (hoy - timedelta(days=hasta)).isoformat()})
    if not lineas:
        raise RuntimeError("la base no devolvio ventas de PepsiCo de las ultimas semanas")
    ref = date.fromisoformat(max(l.get("fp") or "" for l in lineas))
    corte = [(ref - timedelta(days=d)).isoformat() for d in (28, 21, 14, 7, 0)]
    venta = {}
    for l in lineas:
        k, fp = cod(l.get("item")), l.get("fp") or ""
        if l.get("tipo") != "VEN" or k not in art or not (corte[0] <= fp < corte[4]):
            continue
        u = l.get("cant") or 0
        v = venta.setdefault(k, [0, 0, 0, 0, 0])
        v[0] += u
        v[1 + sum(fp >= c for c in corte[1:4])] += u

    dias_foto = max(0, (hoy - date.fromisoformat(fecha_stock)).days)
    filas = []
    for k, a in art.items():
        v = venta.get(k, [0, 0, 0, 0, 0])
        st = dep0.get(k, 0)
        if not (v[0] > 0 or st > 0):
            continue
        upb, costo, gramos = a.get("unidadesPorBulto"), a.get("precioCosto"), a.get("factorPeso")
        diario = v[0] / 28.0
        stock_hoy = max(0, st - diario * dias_foto)
        objetivo = diario * (COBERTURA + PLAZO)
        faltante = max(0, objetivo - stock_hoy)
        if faltante <= 0:
            bultos = 0
        elif not upb:
            bultos = None
        else:
            q = faltante / upb
            bultos = int(q) + (1 if q > int(q) else 0)
        tags = a.get("tags")
        tags = json.dumps(tags, ensure_ascii=False, separators=(",", ":")) if isinstance(tags, list) else cod(tags)
        cob = stock_hoy / diario if diario > 0 else None
        estado = ("Sin venta" if diario == 0 else "Quiebre" if cob < 3 else "Pedir" if cob < COBERTURA
                  else "Exceso" if cob > 2 * COBERTURA else "OK")
        prod = bultos * costo if bultos is not None and costo is not None else None
        filas.append({
            "codigo": k,
            "articulo": a.get("descripcion"),
            "portafolio": "P01" if "*P01" in tags.upper() else "P02" if "*P02" in tags.upper() else "",
            "upb": num(upb),
            "bloqueado": num(a.get("bloqueado")),
            "venta_diaria": redondear(diario, 1),
            "venta_28d": num(v[0]), "sem1": num(v[1]), "sem2": num(v[2]), "sem3": num(v[3]), "sem4": num(v[4]),
            "dep0": num(st),
            "stock_foto": num(st),
            "stock_hoy": redondear(stock_hoy),
            "dias_cobertura": redondear(cob, 1),
            "stock_objetivo": redondear(objetivo),
            "bultos": bultos,
            "kg_pedido": (redondear(bultos * upb * gramos / 1000.0, 1)
                          if None not in (bultos, upb, gramos) else None),
            "costo_bulto": redondear(costo, 2),
            "costo_pedido": redondear(prod),
            "estado": estado,
            "fecha_stock": fecha_stock,
            "dias_desde_foto": dias_foto,
            "ventas_desde": corte[0],
            "ventas_hasta": (ref - timedelta(days=1)).isoformat(),
            "_orden": (prod is None, -(prod or 0), -v[0]),
        })
    if not filas:
        raise RuntimeError("el pedido salio sin articulos")
    filas.sort(key=lambda f: f.pop("_orden"))
    print("pedido: %d articulos, stock del %s (%d dias), venta %s a %s"
          % (len(filas), fecha_stock, dias_foto, corte[0], filas[0]["ventas_hasta"]))
    return {
        "generado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cobertura": COBERTURA, "plazo": PLAZO, "descontar": True,
        "recortado": False,
        "datos": filas,
    }


# ---------------------------------------------------------------- recibido

def compras_pepsico(api, hoy):
    # fechahasta filtra por fecha de carga y no incluye ese dia: se pide hasta mañana.
    todas, pagina = [], 0
    while True:
        lote = api.get("compras/api/v1/get", {
            "fechadesde": INICIO_RECIBIDO, "fechahasta": (hoy + timedelta(days=1)).isoformat(),
            "proveedores": PROVEEDOR, "pagesize": 500, "pagestoskip": pagina})
        todas.extend(aplanar(lote))
        if len(lote) < 500:
            return todas
        pagina += 1
        if pagina >= 10:
            raise RuntimeError("Gescom devolvio mas de 5000 compras de PepsiCo: se corta")
        time.sleep(2)


def recibido(articulos, hoy):
    arts = {cod(a.get("codigo")): a for a in articulos if cod(a.get("codigoEmpresa")) == EMPRESA}
    compras = compras_pepsico(Gescom(), hoy)

    def nro(c):
        return "%s-%s" % (c.get("codigoPuntoVenta"), c.get("numeroComprobante"))

    def firma(c):
        return "|".join(sorted("%s:%r" % (i.get("codigoItem"), float(i.get("cantidad") or 0))
                               for i in c.get("items") or []))

    def carga(c):
        return datetime.fromisoformat((c.get("fechaCarga") or "")[:19])

    # Factura de cada remito. Gescom no los vincula: la factura (FAC-*) se carga uno o dos segundos
    # despues que su remito. Se toma la factura cargada hasta 60 s despues; si no hay, la que tiene
    # exactamente los mismos renglones y no se uso para otro remito, la de carga mas cercana.
    facturas = [{"n": nro(c), "t": carga(c), "prov": c.get("codigoProveedor"), "firma": firma(c)}
                for c in compras if (c.get("codigoTipoDeComprobante") or "").startswith("FAC")]
    remitos = [c for c in compras if c.get("codigoTipoDeComprobante") == "REMI-I"]
    usadas, factura_de = set(), {}
    for c in sorted(remitos, key=lambda c: c.get("fechaCarga") or ""):
        t, fr = carga(c), firma(c)
        libres = [f for f in facturas if f["prov"] == c.get("codigoProveedor") and f["n"] not in usadas]
        cand = sorted((f for f in libres if 0 <= (f["t"] - t).total_seconds() <= 60),
                      key=lambda f: (f["t"] - t).total_seconds())
        if not cand:
            cand = sorted((f for f in libres if f["firma"] == fr),
                          key=lambda f: abs((f["t"] - t).total_seconds()))
        if cand:
            usadas.add(cand[0]["n"])
            factura_de[nro(c)] = cand[0]["n"]

    # Un renglon por articulo de cada remito, con la fecha del comprobante (aunque se haya cargado
    # tarde en Gescom: asi lo pidio el usuario de Mariano el 24/11/2026).
    filas = []
    for c in remitos:
        fecha = (c.get("fechaComprobante") or "")[:10]
        for i in c.get("items") or []:
            a = arts.get(cod(i.get("codigoItem")))
            gramos = float((a or {}).get("factorPeso") or 0)
            bultos = float(i.get("cantidad") or 0)
            unidades = bultos * float(i.get("unidadFactor") or 0)
            filas.append({"mes": fecha[:7], "fecha": fecha, "carga": (c.get("fechaCarga") or "")[:10],
                          "remito": nro(c), "codigo": cod(i.get("codigoItem")), "bultos": bultos,
                          "kg": redondear_ps(unidades * gramos / 1000, 3)})

    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    salida = {}
    for mes in sorted({f["mes"] for f in filas}):
        del_mes = [f for f in filas if f["mes"] == mes]
        por_remito, por_art = {}, {}
        for f in del_mes:
            por_remito.setdefault(f["remito"], []).append(f)
            por_art.setdefault(f["codigo"], []).append(f)
        rem = [{"remito": n, "factura": factura_de.get(n), "fecha": g[0]["fecha"], "fecha_carga": g[0]["carga"],
                "bultos": num(sum(x["bultos"] for x in g)), "kg": redondear_ps(math.fsum(x["kg"] for x in g), 1)}
               for n, g in por_remito.items()]
        art = [{"codigo": k, "bultos": num(sum(x["bultos"] for x in g)),
                "kg": redondear_ps(math.fsum(x["kg"] for x in g), 1),
                "primera": min(x["fecha"] for x in g), "ultima": max(x["fecha"] for x in g)}
               for k, g in por_art.items()]
        salida[mes] = {
            "mes": mes,
            "kg_total": redondear_ps(math.fsum(x["kg"] for x in del_mes), 1),
            "remitos": sorted(rem, key=lambda r: r["fecha"]),
            "articulos": sorted(art, key=lambda r: r["codigo"]),
            "ultimo_cargado": max(x["carga"] for x in del_mes),
            "actualizado": ahora,
        }
    if not salida:
        raise RuntimeError("Gescom no devolvio remitos de PepsiCo desde %s" % INICIO_RECIBIDO)
    print("recibido: %d remitos en %d renglones; %s"
          % (len(remitos), len(filas), ", ".join("%s %.1f t" % (m, d["kg_total"] / 1000) for m, d in salida.items())))
    return salida


# ---------------------------------------------------------------- main

def main():
    faltan = [k for k in ("BASE_CLAVE", "GESCOM_REALM", "GESCOM_CLIENT_ID", "GESCOM_USERNAME", "GESCOM_PASSWORD")
              if not os.environ.get(k, "").strip()]
    if faltan:
        sys.exit("Faltan los secretos %s: no se actualiza nada." % ", ".join(faltan))

    hoy = datetime.now(AR).date()
    articulos = base_get("/api/catalogo/articulos")
    print("articulos en la base: %d" % len(articulos))
    fallas = []
    for nombre, parte in (("pedido.json", pedido), ("recibido.json", recibido)):
        try:
            guardar(nombre, parte(articulos, hoy))
        except Exception:  # noqa: BLE001  (la otra parte igual se publica)
            traceback.print_exc()
            fallas.append(nombre)
    if fallas:
        sys.exit("No se actualizo %s: queda publicado el anterior." % " ni ".join(fallas))


if __name__ == "__main__":
    main()
