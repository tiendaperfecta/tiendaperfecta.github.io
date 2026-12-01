"""Extractos cargados en Control de Transferencias, para la recaudacion del flujo.

Los extractos que se suben a mano en https://transferencias.tienda-perfecta.workers.dev
viven en el KV "EXTRACTOS" de Cloudflare (una entrada por banco/cuenta). Se leen con
wrangler, que en esta PC ya tiene la sesion iniciada.

El KV solo guarda 45 dias, asi que lo leido se acumula en tools/extractos-ct.secret
(no se sube: es plata de clientes) y de ahi sale la historia.

Devuelve, por dia, los creditos agrupados como [cuenta, concepto, importe, movimientos],
el mismo formato de los extractos de Descargas. Lo que NO es cobranza queda con un
concepto que el filtro del panel ya destilda: depositos en efectivo (ya estan en la caja),
transferencias de cuenta propia y entre Tienda Perfecta y Rambla, cheques rechazados,
prestamos, rescates, devoluciones.
"""
import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

AQUI = Path(__file__).resolve().parent
KV = "aee2aa98f6bc43b183a2fd0e3a97ccd2"
GUARDADO = AQUI / "extractos-ct.secret"
CUIT_GRUPO = {"30716909782", "30717679578"}  # Tienda Perfecta S.A., Rambla de los Lobos S.A.
GRUPO = re.compile(r"TIENDA PERFECTA|TIENDA PE\b|RAMBLA DE LOS LOBOS")
NO_COBRANZA = re.compile(r"PRESTAMO|RESCATE|DESCUENTO DOCUMENTO|ANULACION|DEVOLUCION")
NOMBRES = {  # clave del KV -> como se ve en el panel
    "galicia-cc986071223": "Galicia TP (CC 98607)",
    "galicia-cc1029731221": "Galicia RL (CC 102973)",
    "nacion": "Nacion",
    "provincia-tienda-perfecta-sa": "Provincia TP",
    "provincia-rambla-de-los-lobos-sa": "Provincia RL",
}


def norm(s):
    return unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().upper()


def concepto(m):
    det, nom = norm(m.get("detalle")), norm(m.get("nombre"))
    if (m.get("cuit") or "") in CUIT_GRUPO or GRUPO.search(nom) or GRUPO.search(det) \
            or re.search(r"CUENTA PROPIA|MISMA TITULARIDAD", det):
        return "Transferencia de cuenta propia (entre TP y RL)"
    if re.search(r"DEP\.? ?EFVO|EFECTIVO", det):
        return "Deposito En Efectivo"
    if "RECHAZ" in det:
        return "Cheque rechazado (vuelve la plata, no es cobranza)"
    x = NO_COBRANZA.search(det)
    if x:
        return x.group(0).capitalize() + " (no es cobranza)"
    if re.search(r"ECHEQ|CHEQUE", det):
        return "Cheques y e-cheqs depositados"
    if "PROVEEDORES" in det:
        return "Pago a proveedores (clientes que pagan por su banco)"
    if "DEBIN" in det:
        return "DEBIN"
    return "Transferencias recibidas"


def wrangler(*args):
    exe = shutil.which("wrangler") or shutil.which("wrangler.cmd")
    if not exe:
        raise RuntimeError("no esta instalado wrangler")
    # corre en la carpeta temporal para que wrangler no deje su cache (.wrangler) en el repo
    r = subprocess.run([exe, "kv", "key", *args, "--namespace-id", KV, "--remote"],
                       capture_output=True, text=True, encoding="utf-8", timeout=180,
                       cwd=tempfile.gettempdir())
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return json.loads(r.stdout)


def fecha_art(iso):
    """subidoEl viene en UTC; el dia que importa es el de Argentina."""
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return (t - dt.timedelta(hours=3)).date()
    except Exception:
        return None


def leer():
    guardado = {}
    if GUARDADO.exists():
        guardado = json.loads(GUARDADO.read_text(encoding="utf-8"))
    cuentas = guardado.get("cuentas", {})
    error = None
    try:
        claves = [k["name"] for k in wrangler("list") if k["name"].startswith("extracto:")]
        for clave in claves:
            e = wrangler("get", clave)
            k = clave.split(":", 1)[1]
            movs = e.get("movimientos") or []
            dias = {}
            for m in movs:
                f, imp = m.get("fecha"), m.get("importe") or 0
                if not f or imp <= 0:
                    continue
                g = dias.setdefault(f, {}).setdefault(concepto(m), [0.0, 0])
                g[0] += imp
                g[1] += 1
            nuevo = {f: [[c, round(i, 2), n] for c, (i, n) in gs.items()] for f, gs in dias.items()}
            c = cuentas.setdefault(k, {"dias": {}})
            desde, hasta = e.get("desde") or min(nuevo, default=None), e.get("hasta") or max(nuevo, default=None)
            if desde and hasta:
                # lo que trae el KV manda en su periodo (un dia sin creditos queda en 0);
                # lo de antes de ese periodo se conserva aunque el KV ya lo haya tirado
                c["dias"] = {f: v for f, v in c["dias"].items() if not (desde <= f <= hasta)}
                c["dias"].update(nuevo)
                c["desde"] = min(c.get("desde") or desde, desde)
                c["hasta"] = hasta
            c["banco"] = NOMBRES.get(k) or e.get("banco") or k
            c["subidoEl"] = e.get("subidoEl") or c.get("subidoEl")
        guardado = {"leido": dt.datetime.now().isoformat(timespec="seconds"), "cuentas": cuentas}
        GUARDADO.write_text(json.dumps(guardado, ensure_ascii=False), encoding="utf-8")
    except Exception as ex:  # sin sesion de wrangler o sin internet: se usa lo ultimo guardado
        error = str(ex)
        print("extractos del Control: no se pudieron leer (%s); se usa lo guardado" % error)

    bancos, info = {}, []
    for k, c in sorted(cuentas.items()):
        if not c.get("desde"):
            continue
        for f, gs in c["dias"].items():
            for con, imp, n in gs:
                bancos.setdefault(f, []).append([c["banco"], con, imp, n])
        # un dia esta completo recien en el extracto bajado al dia siguiente: si se subio hoy,
        # cubre hasta ayer (aunque la cuenta haya estado quieta y su ultimo credito sea viejo;
        # lo de hoy cuenta, pero como parcial)
        sub = fecha_art(c.get("subidoEl") or "")
        fin = (sub - dt.timedelta(days=1)).isoformat() if sub else c["hasta"]
        info.append({"banco": c["banco"], "desde": c["desde"], "hasta": c["hasta"], "cubre": fin,
                     "subidoEl": c.get("subidoEl")})
    cob = None
    if info:
        cob = {"desde": max(i["desde"] for i in info), "hasta": min(i["cubre"] for i in info),
               "cuentas": info, "leido": guardado.get("leido"), "error": error}
    return bancos, cob


if __name__ == "__main__":
    b, c = leer()
    print(json.dumps(c, ensure_ascii=False, indent=1))
    print(len(b), "dias")
