import xlrd, openpyxl, glob, json, re, os, sys, calendar, datetime as dt, unicodedata
OUT=sys.argv[1]
def norm(s):
    s=unicodedata.normalize('NFD',str(s)).encode('ascii','ignore').decode().upper().strip()
    return re.sub(r'\s+',' ',s)
CANON=[ # key, label, matchers, cheque
 ('sueldos','SUELDOS "A" +B',[r'^SUELDOS'],0),
 ('premios','PREMIOS SEMANALES',[r'^PREMIOS'],0),
 ('horas','HORAS EXTRAS DEPÓSITO',[r'^HORAS EXTRAS'],0),
 ('aportes','IMP + APORTES (931)',[r'APORTES'],0),
 ('viaticos','VIÁTICOS',[r'^VIATICOS'],0),
 ('alquiler','ALQUILER DEPO A+B',[r'^ALQUILER'],0),
 ('fletes','FLETES (SEMANAL)',[r'^FLETES'],0),
 ('garrafas','GARRAFAS',[r'^GARRAFAS'],0),
 ('contenedores','CONTENEDORES',[r'^CONTENEDORES'],0),
 ('sistemas','DIGIP+AXUM+GESCOM+INTERNET',[r'^DIGIP'],0),
 ('comafi','PRÉSTAMO COMAFI',[r'^PRESTAMO COMAFI'],0),
 ('echeqcomafi','ECHEQ COMAFI',[r'^ECHEQ COMAFI'],0),
 ('estudio','ESTUDIO CONTABLE Y LEGAL',[r'^ESTUDIO'],0),
 ('chq_tp','E-CHEQS TP (Tienda Perfecta)',[r'^E-CHEQS (PEPSICO|TP|TIENDA)$'],1),
 ('chq_rl','E-CHEQS RL (Rambla)',[r'^E-CHEQS (RAMBLA|RL)$'],1),
 ('debitos','DÉBITOS AUTOMÁTICOS (Galicia)',[r'^DEBITOS AUTOMATICOS'],0),
 ('despidos','DESPIDOS',[r'^DESPIDOS'],0),
 ('prestamos','PRÉSTAMOS',[r'^PRESTAMOS$'],0),
 ('moratorias','MORATORIAS',[r'^MORATORIAS'],0),
 ('impuestos','IMPUESTOS (IIBB + TASA MUNI)',[r'^IMPUESTOS'],0),
 ('softys','SOFTYS',[r'^SOFTYS'],2),
 ('pepsico','PEPSICO',[r'^PEPSICO$'],2),
 ('georgalos','GEORGALOS',[r'^GEORGALOS'],2),
 ('chacabuco','CHACABUCO',[r'^CHACABUCO'],2),
 ('bimbo','BIMBO',[r'^BIMBO'],2),
 ('ecovita','ECOVITA',[r'^ECOVITA'],2),
 ('entrenuts','ENTRENUTS',[r'^ENTRENUTS'],2),
 ('pilaga','PILAGA/L3N',[r'^PILAGA'],2),
 ('resto','RESTO PROVEEDORES',[r'^RESTO'],2),
]
STOP=re.compile(r'^(TOTAL|RECAUDACION|SALDO|CHEQUES A PAGAR|ECHEQS|%)')
MESES=['ENERO','FEBRERO','MARZO','ABRIL','MAYO','JUNIO','JULIO','AGOSTO','SEPTIEMBRE','OCTUBRE','NOVIEMBRE','DICIEMBRE']
def key_for(h):
    n=norm(h)
    for k,l,ms,ch in CANON:
        if any(re.search(m,n) for m in ms): return k
    return None
data={'columnas':[{'key':k,'nombre':l,'tipo':('cheque' if ch==1 else 'proveedor' if ch==2 else 'gasto')} for k,l,ms,ch in CANON],
      'pagos':{}, 'estimado':{}, 'vencido':{}, 'saldoInicial':{}, 'fuentes':[]}
for f in sorted(glob.glob('W:/FLUJO DE CAJA/*2026*.xls')):
    mes=next(i+1 for i,m in enumerate(MESES) if m in norm(os.path.basename(f)))
    ym=f'2026-{mes:02d}'
    b=xlrd.open_workbook(f); s=b.sheet_by_index(0)
    hr=next(r for r in range(10) if norm(s.cell_value(r,0)).startswith('VENC'))
    cols={}; rec=None; tot=None; sal=None
    for c in range(1,s.ncols):
        h=str(s.cell_value(hr,c)).strip()
        if not h: continue
        n=norm(h)
        if n.startswith('RECAUDACION'): rec=c; continue
        if n.startswith('TOTAL PAGOS'): tot=c; continue
        if n.startswith('SALDO'): sal=c; continue
        if STOP.match(n): continue
        k=key_for(h)
        if not k: print('SIN MAPEO',ym,h); continue
        cols[c]=k
    first=True
    for r in range(hr+1,s.nrows):
        a=s.cell(r,0)
        if a.ctype==3:
            d=xlrd.xldate_as_datetime(a.value,b.datemode).strftime('%Y-%m-%d')
            for c,k in cols.items():
                v=s.cell_value(r,c)
                if isinstance(v,float) and abs(v)>0.004:
                    data['pagos'].setdefault(d,{})
                    data['pagos'][d][k]=round(data['pagos'][d].get(k,0)+v,2)
            if rec is not None:
                v=s.cell_value(r,rec)
                if isinstance(v,float) and v: data['estimado'][d]=round(v,2)
            if first and sal is not None:
                # saldo inicial = saldo - rec + pagos + cheques del primer dia
                sv=s.cell_value(r,sal); 
                if isinstance(sv,float):
                    rv=s.cell_value(r,rec) if rec is not None else 0; rv=rv if isinstance(rv,float) else 0
                    pg=sum(s.cell_value(r,c) for c in cols if isinstance(s.cell_value(r,c),float))
                    vv=s.cell_value(r-1,tot) if tot is not None and isinstance(s.cell_value(r-1,tot),float) else 0
                    data['saldoInicial'][ym]=round(sv-rv+pg+vv,2)
                first=False
        elif norm(a.value).startswith('VENCIDO'):
            row={}
            for c,k in cols.items():
                v=s.cell_value(r,c)
                if isinstance(v,float) and v: row[k]=round(v,2)
            if not row and tot is not None and isinstance(s.cell_value(r,tot),float) and s.cell_value(r,tot):
                row['resto']=round(s.cell_value(r,tot),2)
            if row: data['vencido'][ym]={'texto':str(a.value).strip(),'montos':row}
    data['fuentes'].append(os.path.basename(f))
# --- FLETES: se pagan los JUEVES (pedido de Franco, 14/10/2026). Desde octubre 2026 las planillas
# traen un PROMEDIO ($9 M) copiado en los dias 7, 14, 21 y 28 de cada mes, que caen cualquier dia
# de la semana. Cada monto pasa al jueves de su semana (lunes a domingo; si el jueves es feriado,
# al miercoles) y las semanas sin monto se completan con el promedio anotado en ese mes. Antes de
# octubre se dejan como estan: son los pagos reales.
FLETES_DESDE = dt.date(2026, 10, 1)
FERIADOS_JUEVES = {'2026-01-01', '2026-04-02', '2027-03-25', '2027-04-01'}
def dia_de_pago_fletes(d):
    jue = d + dt.timedelta(days=3 - d.weekday())
    while jue.isoformat() in FERIADOS_JUEVES:
        jue -= dt.timedelta(days=1)
    return jue
def corregir_fletes(pagos):
    montos = {}
    for f in sorted(pagos):
        d = dt.date.fromisoformat(f)
        if d >= FLETES_DESDE and pagos[f].get('fletes'):
            montos[f] = pagos[f].pop('fletes')
            if not pagos[f]:
                del pagos[f]
    if not montos:
        return {}
    promedio = {}
    for f, m in montos.items():
        promedio.setdefault(f[:7], []).append(m)
    promedio = {k: round(sum(v) / len(v), 2) for k, v in promedio.items()}
    por_jueves = {}
    for f, m in montos.items():
        j = dia_de_pago_fletes(dt.date.fromisoformat(f))
        por_jueves[j] = por_jueves.get(j, 0) + m
    notas = {}
    ultimo = max(dt.date.fromisoformat(f) for f in montos)
    fin = dt.date(ultimo.year + (ultimo.month == 12), ultimo.month % 12 + 1, 1) - dt.timedelta(days=1)
    lunes = FLETES_DESDE - dt.timedelta(days=FLETES_DESDE.weekday())
    while lunes <= fin:
        j = dia_de_pago_fletes(lunes)
        if j >= FLETES_DESDE and j <= fin:
            mes = j.isoformat()[:7]
            previos = [k for k in promedio if k <= mes]
            prom = promedio.get(mes) or (promedio[max(previos)] if previos else None)
            if j not in por_jueves and prom:
                por_jueves[j] = prom
            if j in por_jueves:
                pagos.setdefault(j.isoformat(), {})['fletes'] = round(por_jueves[j], 2)
                notas[j.isoformat() + '|fletes'] = 'Fletes: se pagan los jueves. Monto PROMEDIO estimado (de la planilla), no el real.'
        lunes += dt.timedelta(days=7)
    print('fletes: %d montos de la planilla pasados a %d jueves' % (len(montos), len(notas)))
    return notas
data['notas'] = corregir_fletes(data['pagos'])

# --- RECAUDACION ESTIMADA: desde octubre 2026 las planillas la traen copiada de otro mes, sin
# respetar los dias de la semana (en octubre caia los domingos y faltaba los viernes). Se toma el
# valor diario anotado en cada mes y se pone en cada dia HABIL (lunes a viernes, sin feriados).
# Antes de octubre no se toca (y los dias pasados usan la recaudacion real de todos modos).
FERIADOS_2026 = {'2026-01-01','2026-02-16','2026-02-17','2026-03-23','2026-03-24','2026-04-02','2026-04-03',
                 '2026-05-01','2026-05-25','2026-06-15','2026-06-20','2026-07-09','2026-07-10','2026-08-17',
                 '2026-10-12','2026-11-23','2026-12-07','2026-12-08','2026-12-25'}
def corregir_estimado(estimado):
    por_mes = {}
    for f, v in estimado.items():
        if f >= FLETES_DESDE.isoformat() and v:
            por_mes.setdefault(f[:7], []).append(v)
    for mes, vals in por_mes.items():
        diario = max(set(vals), key=vals.count)          # el valor que mas se repite en el mes
        a, m = map(int, mes.split('-'))
        d = dt.date(a, m, 1)
        while d.month == m:
            f = d.isoformat()
            if d.weekday() < 5 and f not in FERIADOS_2026:
                estimado[f] = diario
            else:
                estimado.pop(f, None)
            d += dt.timedelta(days=1)
        print('recaudacion estimada %s: %s por dia habil' % (mes, diario))
corregir_estimado(data['estimado'])

# --- CHEQUES DEL BANCO: desde la fecha de la ultima lectura de Galicia Office Banking (cheques
# electronicos emitidos, pendientes), los E-CHEQS de las planillas se REEMPLAZAN por los del banco
# (pedido de Franco, 4/11/2026: "reemplaza desde hoy"). TP -> chq_tp, RL -> chq_rl. El detalle
# (beneficiarios) vive en tools/cheques-galicia.secret, que NO se sube (el repo es publico);
# aca solo entra cifrado en data.enc.json. Antes de esa fecha quedan los de las planillas.
def cheques_del_banco(pagos, notas):
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cheques-galicia.secret')
    if not os.path.exists(ruta):
        print('cheques del banco: no hay lectura guardada, quedan los de las planillas')
        return None
    snap = json.load(open(ruta, encoding='utf-8'))
    desde = snap['fecha']
    col = {'TP': 'chq_tp', 'RL': 'chq_rl'}
    for f in list(pagos):
        if f >= desde:
            for c in col.values():
                pagos[f].pop(c, None)
            if not pagos[f]:
                del pagos[f]
    por = {}
    for ch in snap['cheques']:
        if ch['pago'] < desde:
            continue
        k = (ch['pago'], col[ch['emp']])
        por.setdefault(k, []).append(ch)
    for (f, c), lista in por.items():
        pagos.setdefault(f, {})[c] = round(sum(x['monto'] for x in lista), 2)
        notas[f + '|' + c] = 'Galicia (lectura del %s): ' % '/'.join(reversed(snap.get('leido', desde).split('-'))) + ' · '.join(
            '%s $%s (n° %s%s)' % (x['benef'], '{:,.0f}'.format(x['monto']).replace(',', '.'), x['nro'],
                                  '' if x['estado'] == 'Aceptado' else ', ' + x['estado'].lower()) for x in lista)
    print('cheques del banco (desde %s): %d cheques en %d dias' % (desde, len(snap['cheques']), len(por)))
    # cada cheque con su estado en Galicia, para separar los ya debitados (cubiertos) de los
    # que pasaron su fecha y todavia no se depositaron: se pueden depositar hasta 30 dias despues
    items = [[ch['emp'], ch['nro'], ch['benef'], ch['pago'], round(ch['monto'], 2), ch['estado']]
             for ch in snap['cheques'] if ch['pago'] >= desde]
    return {'fecha': desde, 'fuente': snap.get('fuente', ''), 'leido': snap.get('leido', desde), 'items': items}
data['chequesBanco'] = cheques_del_banco(data['pagos'], data['notas'])

# --- DEBITOS AUTOMATICOS DE GALICIA (pedido de Franco, 10/12/2026): lo debitado y lo pendiente que
# muestra Office Banking (Pagos > Debito automatico: historial de 30 dias y proximos vencimientos),
# guardado en tools/debitos-galicia.secret (no se sube). Hacia adelante, cada debito del ultimo mes
# se repite el mismo dia de los meses siguientes como estimado. Axum y Gescom (en DIGIP+AXUM+GESCOM)
# y Ministerio de Hacienda (en IMPUESTOS) ya estan en la planilla: quedan en esa columna pero con su
# fecha y monto reales, descontados del monto de la planilla de ese mes. El resto va a 'debitos'.
DEB_COL = {'AXUM SRL': 'sistemas', 'COMPUTACION IDEA': 'sistemas', 'MINISTERIO DE HA': 'impuestos'}
DEB_TXT = {'Ejecutado': 'debitado', 'Pendiente': 'pendiente', 'Estimado': 'estimado, repite el último mes'}
DEB_NOMBRE = {'MINISTERIO DE HA': 'Ministerio de Hacienda', 'FEDERACION PATRO': 'Federación Patronal',
              'COMPUTACION IDEA': 'Gescom (Computación Idea)', 'AXUM SRL': 'Axum', 'AFIP': 'AFIP', 'ARCA': 'ARCA'}
FERIADOS_FIJOS = {'01-01', '03-24', '04-02', '05-01', '05-25', '06-20', '07-09', '12-08', '12-25'}
def debitos_del_banco(pagos, notas):
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'debitos-galicia.secret')
    if not os.path.exists(ruta):
        print('debitos automaticos: no hay lectura guardada')
        return None
    snap = json.load(open(ruta, encoding='utf-8'))
    leido = snap['leido']
    items = [dict(x, col=DEB_COL.get(x['empresa'], 'debitos')) for x in snap['debitos']
             if x['estado'] in ('Ejecutado', 'Pendiente')]
    # uno por empresa y monto (el mas nuevo): la misma poliza cambia de id de factura cada mes
    hace30 = (dt.date.fromisoformat(leido) - dt.timedelta(days=30)).isoformat()
    ult = {}
    for x in sorted(items, key=lambda x: x['venc']):
        if x['venc'] > hace30:
            ult[(x['emp'], x['empresa'], round(x['monto']))] = x
    hasta = (dt.date.fromisoformat(leido) + dt.timedelta(days=183)).isoformat()
    for x in ult.values():
        d0 = dt.date.fromisoformat(x['venc'])
        for k in range(1, 8):
            y, m = divmod(d0.month - 1 + k, 12)
            d = dt.date(d0.year + y, m + 1, min(d0.day, calendar.monthrange(d0.year + y, m + 1)[1]))
            # shortcut: de 2027 solo se saltean los feriados de fecha fija (sin carnaval, semana santa ni trasladables)
            while d.weekday() >= 5 or d.isoformat() in FERIADOS_2026 or d.strftime('%m-%d') in FERIADOS_FIJOS:
                d += dt.timedelta(days=1)
            f = d.isoformat()
            if f > hasta:
                break
            if f > leido:
                items.append(dict(x, venc=f, estado='Estimado'))
    miles = lambda v: '{:,.0f}'.format(v).replace(',', '.')
    def nota(k, txt):
        notas[k] = notas[k] + ' · ' + txt if k in notas else txt
    # lo que la planilla ya traia en esa columna ese mes se achica en lo que se debita
    por_mes = {}
    for x in items:
        if x['col'] != 'debitos':
            por_mes[(x['venc'][:7], x['col'])] = por_mes.get((x['venc'][:7], x['col']), 0) + x['monto']
    for (ym, col), tot in por_mes.items():
        dias = [f for f in pagos if f[:7] == ym and col in pagos[f]]
        if not dias:
            continue
        f = max(dias, key=lambda f: pagos[f][col])
        antes = pagos[f][col]
        pagos[f][col] = round(max(0, antes - tot), 2)
        nota(f + '|' + col, 'Planilla $%s menos $%s de débitos automáticos de Galicia, que van en su fecha real' % (miles(antes), miles(tot)))
    por = {}
    for x in items:
        por.setdefault((x['venc'], x['col']), []).append(x)
    for (f, col), l in por.items():
        p = pagos.setdefault(f, {})
        p[col] = round(p.get(col, 0) + sum(x['monto'] for x in l), 2)
        nota(f + '|' + col, 'Débito automático Galicia: ' + ' · '.join(
            '%s %s $%s (%s)' % (x['emp'], DEB_NOMBRE.get(x['empresa'], x['empresa'].title()), miles(x['monto']),
                                DEB_TXT[x['estado']]) for x in l))
    print('debitos automaticos (lectura del %s): %d reales, %d estimados' % (
        leido, sum(x['estado'] != 'Estimado' for x in items), sum(x['estado'] == 'Estimado' for x in items)))
    return {'leido': leido, 'items': [[x['emp'], x['empresa'], x['venc'], round(x['monto'], 2), x['estado'], x['col']]
                                       for x in sorted(items, key=lambda x: x['venc'])]}
data['debitosBanco'] = debitos_del_banco(data['pagos'], data['notas'])

# --- PRESTAMOS (pedido de Franco, 23/12/2026): cuotas reales de Galicia (Financiaciones > Prestamos) y
# las de Nacion estimadas, en tools/prestamos.secret (no se sube). Desde octubre 2026. La planilla repite
# todos los meses la misma cuota del SGR ('reemplaza'): se saca y va la real, en su fecha.
def prestamos(pagos, notas):
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'prestamos.secret')
    if not os.path.exists(ruta):
        return {}
    snap = json.load(open(ruta, encoding='utf-8'))
    for f in list(pagos):
        if f >= FLETES_DESDE.isoformat() and pagos[f].get('prestamos') == snap['reemplaza']:
            del pagos[f]['prestamos']
            if not pagos[f]:
                del pagos[f]
    pagadas = {}
    for x in snap['cuotas']:
        f, k = x['fecha'], x['fecha'] + '|prestamos'
        p = pagos.setdefault(f, {})
        p['prestamos'] = round(p.get('prestamos', 0) + x['monto'], 2)
        txt = '%s%s $%s (%s)' % (x['nombre'], ' cuota ' + x['cuota'] if x['cuota'] else '',
                                 '{:,.0f}'.format(x['monto']).replace(',', '.'), x['estado'])
        notas[k] = notas[k] + ' · ' + txt if k in notas else txt
        if x['estado'] == 'pagada':
            pagadas[k] = 'ok'
    print('prestamos (lectura del %s): %d cuotas' % (snap['leido'], len(snap['cuotas'])))
    return pagadas
prestamos_pagados = prestamos(data['pagos'], data['notas'])

# --- PAGOS HECHOS (pedido de Franco, 11/12/2026): celdas de la planilla ya revisadas contra las
# transferencias de Galicia y las facturas impagas de Gescom, en tools/pagos-hechos.secret (no se sube):
# {"AAAA-MM-DD|columna": ["ok" pagado | "pend" pagado en parte, "de donde sale"]}. El panel las marca
# una sola vez: si despues se cambia la marca a mano, manda la mano.
def pagos_hechos(pagos, notas):
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pagos-hechos.secret')
    if not os.path.exists(ruta):
        return {}
    marcas = json.load(open(ruta, encoding='utf-8'))
    for k, (st, txt, *monto) in marcas.items():
        assert st in ('ok', 'pend'), k
        if monto:  # pago que no estaba en la planilla: se suma
            f, col = k.split('|')
            p = pagos.setdefault(f, {})
            p[col] = round(p.get(col, 0) + monto[0], 2)
        notas[k] = notas[k] + ' · ' + txt if k in notas else txt
    print('pagos hechos: %d marcas' % len(marcas))
    return {k: v[0] for k, v in marcas.items()}
data['marcas'] = {**prestamos_pagados, **pagos_hechos(data['pagos'], data['notas'])}
# --- caja tesoreria
def caja_file(mes):
    c=[p for p in glob.glob('W:/Tesoreria/Finanzas_Diarias_*.xlsx') if MESES[mes-1][:4] in norm(os.path.basename(p))]
    c.sort(key=os.path.getmtime); return c[-1] if c else None
caja={}
for mes in range(1,13):
    p=caja_file(mes)
    if not p: continue
    ws=openpyxl.load_workbook(p,read_only=True,data_only=True)['Movimientos']
    n=0
    for i,row in enumerate(ws.iter_rows(values_only=True)):
        if i==0 or not row or not row[0]: continue
        fecha,tipo,cat,sub,desc=row[0],row[1],row[2],row[3],row[4]
        imp=row[10]
        if not isinstance(fecha,(dt.date,dt.datetime)) or str(tipo).strip().lower()!='ingreso': continue
        try: imp=float(imp)
        except: continue
        if not imp: continue
        d=fecha.strftime('%Y-%m-%d')
        if not d.startswith(f'2026-{mes:02d}'): continue
        caja.setdefault(d,[]).append([str(desc or '').strip(), str(cat or '').strip(), round(imp,2)])
        n+=1
    data['fuentes'].append(f'{os.path.basename(p)} ({n} ingresos)')
data['caja']=caja
json.dump(data,open(OUT,'w',encoding='utf-8'),ensure_ascii=False,separators=(',',':'))
print('ok', len(data['pagos']), len(caja), data['saldoInicial'], {k:v['texto'] for k,v in data['vencido'].items()})
