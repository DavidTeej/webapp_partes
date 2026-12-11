"""Visor local de partes. Solo lectura; utiliza la base creada por el Notebook."""
from pathlib import Path
import argparse
from collections import defaultdict, deque
import json
import math
import re
import sqlite3
import threading
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent
import importlib.util
_product_spec=importlib.util.spec_from_file_location('campos_productos',ROOT/'productos.py')
_productos=importlib.util.module_from_spec(_product_spec)
_product_spec.loader.exec_module(_productos)


def connect(path):
    con = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con

def part(con, code):
    row = con.execute('SELECT * FROM partes WHERE codigo=?', (code,)).fetchone()
    if row is None:
        return None
    compact='datos_json' in row.keys()
    attrs = None if compact else con.execute('SELECT datos_json FROM atributos_catalogo WHERE codigo=?', (code,)).fetchone()
    data = json.loads(row['datos_json']) if compact else json.loads(attrs[0]) if attrs else {}
    data.update({'Código':row['codigo'], 'Descripción':row['descripcion'],
                 'Ancho (m)':row['ancho_m'], 'Largo (m)':row['largo_m'],
                 'Alto (m)':row['alto_m'], 'Peso (kg)':row['peso_kg'],
                 'Modelos asociados':data.get('Modelos asociados','') if compact else row['modelos'],
                 'Reemplazado por':data.get('Reemplazado por','') if compact else row['reemplazado_por'],
                 'Reemplaza a':data.get('Reemplaza a','') if compact else row['reemplaza_a']})
    dims=[data.get(k) for k in ['Ancho (m)','Largo (m)','Alto (m)']]
    if data.get('Volumen calculado (m³)') is None:data['Volumen calculado (m³)']=dims[0]*dims[1]*dims[2] if all(isinstance(v,(int,float)) and v>0 for v in dims) else None
    return {'codigo':row['codigo'], 'descripcion':row['descripcion'], 'datos':_productos.completar_datos(data)}

def chain(con, code):
    item = part(con, code)
    if item is None:
        return {'encontrado':False, 'codigo':code}
    table='cadenas' if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cadenas'").fetchone() else 'reemplazos'
    pending = deque([code]); seen=set(); edges={}; partial=False
    while pending:
        if len(seen)>=150 or len(edges)>=500:
            partial=True; break
        node=pending.popleft()
        if node in seen: continue
        seen.add(node)
        rows=con.execute(f'SELECT * FROM {table} WHERE antigua=? OR nueva=? LIMIT 501', (node,node)).fetchall()
        if len(rows)>500:partial=True
        for r in rows:
            e={k:r[k] for k in ['antigua','nueva','modelo','codigo_modelo','tipo','cantidad_antigua','cantidad_nueva','pcil','cadena_top']}
            key=tuple(e.values())
            if key not in edges and len(edges)>=500:
                partial=True; continue
            edges[key]=e
            for neighbor in (r['antigua'],r['nueva']):
                if neighbor not in seen:pending.append(neighbor)
    forward=defaultdict(set)
    for e in edges.values():
        if e['antigua']!=e['nueva']: forward[e['antigua']].add(e['nueva'])
    paths=[]; destinations=set(); cycle=False
    def walk(node, path):
        nonlocal cycle, partial
        if len(paths)>=30 or len(path)>80:
            partial=True; return
        if node in path:
            cycle=True;paths.append({'codigos':path+[node], 'ciclo':True});return
        if not forward[node]:
            destinations.add(node);paths.append({'codigos':path+[node],'ciclo':False});return
        for target in sorted(forward[node]):walk(target,path+[node])
    walk(code,[])
    codes={code}
    for e in edges.values():codes.update([e['antigua'],e['nueva'],e['cadena_top']])
    descriptions={}
    for c in codes:
        if c:
            r=con.execute('SELECT descripcion FROM partes WHERE codigo=?',(c,)).fetchone()
            descriptions[c]=r[0] if r else ''
    for e in edges.values():
        e['descripcion_antigua']=descriptions.get(e['antigua'],'')
        e['descripcion_nueva']=descriptions.get(e['nueva'],'')
    actual_changes=any(e['antigua']!=e['nueva'] for e in edges.values())
    # Un ciclo mutuo no prueba un error: puede representar intercambiabilidad.
    status='revisar' if cycle or partial or len(destinations)>1 else 'destino_documentado' if forward[code] else 'sin_cambio_posterior'
    return {'encontrado':True,'codigo':code,'descripcion':item['descripcion'],
            'destinos':sorted(destinations),'estado':status,'ciclo':cycle,'parcial':partial,
            'hay_cambios':actual_changes,'caminos':paths,
            'top_declarados':sorted({e['cadena_top'] for e in edges.values() if e['cadena_top']}),
            'relaciones':sorted(edges.values(),key=lambda e:(e['nueva'] not in destinations,e['antigua'],e['modelo'],e['pcil']))}

def normalized_search(value):
    text = str(value).strip().lower() if value is not None else ''
    if text.isascii():
        return text
    decomposed = unicodedata.normalize('NFD', text)
    return ''.join(char for char in decomposed if not unicodedata.category(char).startswith('M'))


NUMERIC_COLUMNS = {
    'peso': ('peso_kg', 'Peso'),
    'profundidad': ('largo_m', 'Profundidad'),
    'alto': ('alto_m', 'Alto'),
    'ancho': ('ancho_m', 'Ancho'),
    'volumen': ('volumen', 'Volumen'),
}
TEXT_COLUMNS = ('descripcion', 'modelo', 'familia', 'subfamilia', 'categoria', 'sbu')
DECIMAL = r'[+-]?(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)'
NUMBER_FILTER = re.compile(rf'(<=|>=|[=<>])?\s*({DECIMAL})')
NUMBER_RANGE = re.compile(rf'({DECIMAL})\s*\.\.\s*({DECIMAL})')


class NumericFilterError(ValueError):
    pass


def numeric_predicate(field, value):
    column, label = NUMERIC_COLUMNS[field]
    sql_column = f'p.{column}'
    bounds = NUMBER_RANGE.fullmatch(value)
    if bounds:
        lower, upper = (float(number.replace(',', '.')) for number in bounds.groups())
        if math.isfinite(lower) and math.isfinite(upper) and lower <= upper:
            return f'{sql_column} BETWEEN ? AND ?', [lower, upper]
    else:
        comparison = NUMBER_FILTER.fullmatch(value)
        if comparison:
            operator, limit = comparison.groups()
            limit = float(limit.replace(',', '.'))
            if math.isfinite(limit):
                if operator in (None, '='):
                    return f'abs({sql_column} - ?) <= 5e-13', [limit]
                return f'{sql_column} {operator} ?', [limit]

    raise NumericFilterError(f'Revisá el filtro de {label}. Usá un número, una comparación como >=0,08 o un rango como 0,01..0,05.')


def catalog_volume(explicit, declared, calculated, width, depth, height):
    for value in (explicit, declared, calculated):
        volume = _productos.numero_positivo(value)
        if volume is not None:
            return volume
    if _productos.disponible(calculated):
        return None
    dimensions = [_productos.numero_positivo(value) for value in (width, depth, height)]
    if all(value is not None for value in dimensions):
        return _productos.numero_positivo(math.prod(dimensions))
    return None


def volume_expression(attributes):
    def value(key):
        path = f'$."{key}"'
        # No interpretar los booleanos de JSON como números.
        return f"CASE WHEN json_type({attributes}, '{path}') IN ('true','false') THEN NULL ELSE json_extract({attributes}, '{path}') END"

    fields = ', '.join(value(key) for key in ('Volumen', 'Volumen declarado (m³)', 'Volumen calculado (m³)'))
    return f'volumen_catalogo({fields}, p.ancho_m, p.largo_m, p.alto_m)'


def catalog_page(con, compact, catalog_total, arg):
    def int_arg(name, default):
        raw = arg(name, str(default)).strip()
        if not re.fullmatch(r'[+-]?[0-9]+', raw):
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    def search_arg(name):
        return arg(name).strip()[:128].strip()

    def where_clause(predicates):
        return ' WHERE ' + ' AND '.join(predicates) if predicates else ''

    def prefix_args(value):
        prefix = value.upper()
        return [prefix, prefix + chr(0x10ffff)]

    requested_size = arg('por_pagina').strip()
    size = int(requested_size) if requested_size in ('20', '40', '100') else 40
    term = search_arg('q')
    prefix_condition = 'p.codigo >= ? AND p.codigo < ?'
    sort_key = arg('orden').strip()
    direction = 'DESC' if arg('direccion').strip() == 'desc' else 'ASC'
    if sort_key not in ('codigo', *TEXT_COLUMNS, *NUMERIC_COLUMNS):
        sort_key, direction = 'codigo', 'ASC'

    numeric_filters = [numeric_predicate(field, raw) for field in NUMERIC_COLUMNS
                       if (raw := search_arg(field))]
    volume_select = ''
    if sort_key == 'volumen' or search_arg('volumen'):
        con.create_function('volumen_catalogo', 6, catalog_volume, deterministic=True)
        attributes = 'p.datos_json' if compact else 'a.datos_json'
        volume_select = f', {volume_expression(attributes)} AS volumen'

    if compact:
        source = f"""SELECT codigo, descripcion, ancho_m, largo_m, alto_m, peso_kg,
                            marca, modelo, familia, subfamilia, sbu,
                            json_extract(datos_json, '$."Modelos asociados"') AS modelos,
                            json_extract(datos_json, '$."Categoría"') AS categoria
                            {volume_select}
                     FROM partes p"""
    else:
        source = f"""SELECT p.codigo, p.descripcion, p.ancho_m, p.largo_m, p.alto_m, p.peso_kg,
                            p.modelos,
                            json_extract(a.datos_json, '$.Marca') AS marca,
                            json_extract(a.datos_json, '$.Modelo') AS modelo,
                            json_extract(a.datos_json, '$.Familia') AS familia,
                            json_extract(a.datos_json, '$.Subfamilia') AS subfamilia,
                            json_extract(a.datos_json, '$.SBU') AS sbu,
                            json_extract(a.datos_json, '$."Categoría"') AS categoria
                            {volume_select}
                     FROM partes p LEFT JOIN atributos_catalogo a ON a.codigo = p.codigo"""
    cte = f'WITH fichas AS ({source}) '
    predicates, params = [], []
    code = search_arg('codigo')
    if code:
        predicates.append(prefix_condition)
        params.extend(prefix_args(code))
    con.create_function('normalizar', 1, normalized_search, deterministic=True)
    for field in ('descripcion', 'modelo', 'familia', 'subfamilia', 'categoria'):
        value = normalized_search(search_arg(field))
        if value:
            predicates.append(f'instr(normalizar(p.{field}), ?) > 0')
            params.append(value)
    sbu = normalized_search(search_arg('sbu'))
    if sbu:
        predicates.append('normalizar(p.sbu) = ?')
        params.append(sbu)

    for predicate, values in numeric_filters:
        predicates.append(predicate)
        params.extend(values)

    count_prefix = None
    if term:
        # Preservar la prioridad de códigos dentro de los filtros activos.
        prefix_predicates = predicates + [prefix_condition]
        prefix_params = params + prefix_args(term)
        count_sql = cte + 'SELECT COUNT(*) FROM fichas p' + where_clause(prefix_predicates)
        count_prefix = con.execute(count_sql, prefix_params).fetchone()[0]
        if count_prefix:
            predicates, params = prefix_predicates, prefix_params
        else:
            value = normalized_search(term)
            if value:
                fields = ('descripcion', 'modelo', 'familia', 'modelos', 'subfamilia', 'categoria')
                predicates.append('(' + ' OR '.join(f'instr(normalizar(p.{field}), ?) > 0' for field in fields) + ')')
                params.extend([value] * len(fields))

    where = where_clause(predicates)
    if count_prefix:
        matched = count_prefix
    elif predicates:
        matched = con.execute(cte + 'SELECT COUNT(*) FROM fichas p' + where, params).fetchone()[0]
    else:
        matched = catalog_total
    pages = (matched + size - 1) // size
    page = max(1, min(int_arg('pagina', 1), pages))
    rows = []
    if matched:
        if sort_key == 'codigo':
            order = f'p.codigo {direction}'
        else:
            column = (f'p.{NUMERIC_COLUMNS[sort_key][0]}' if sort_key in NUMERIC_COLUMNS
                      else f"NULLIF(normalizar(p.{sort_key}), '')")
            order = f'{column} {direction} NULLS LAST, p.codigo ASC'
        pagination = where + f' ORDER BY {order} LIMIT ? OFFSET ?'
        args = [*params, size, (page - 1) * size]
        if sort_key == 'codigo':
            rows = con.execute(cte + 'SELECT p.* FROM fichas p' + pagination, args).fetchall()
        else:
            # Ordenar los c?digos y recuperar los dem?s atributos solo para esta p?gina.
            codes = [row[0] for row in con.execute(cte + 'SELECT p.codigo FROM fichas p' + pagination, args)]
            placeholders = ','.join('?' for _ in codes)
            sql = cte + f'SELECT p.* FROM fichas p WHERE p.codigo IN ({placeholders})'
            by_code = {row['codigo']: row for row in con.execute(sql, codes)}
            rows = [by_code[code] for code in codes]
    return {
        'total': matched,
        'paginas': pages,
        'por_pagina': size,
        'pagina': page,
        'mas': page < pages,
        'filas': [{**dict(row), 'datos': part(con, row['codigo'])['datos']} for row in rows],
    }


def launch(database=None, port=8765):
    if database is None:
        candidates=list((ROOT.parent/'unificado').glob('*/partes.sqlite'))+list((ROOT.parent/'actualizaciones'/'preparadas').glob('*/catalogo.sqlite'))
        if (ROOT.parent/'base'/'catalogo.sqlite').exists():candidates.append(ROOT.parent/'base'/'catalogo.sqlite')
        candidates.sort(key=lambda p:p.stat().st_mtime)
        if not candidates:raise FileNotFoundError('Primero ejecutá el Notebook para crear el catálogo.')
        database=candidates[-1]
    database=Path(database).resolve()
    with connect(database) as con:
        total=con.execute('SELECT COUNT(*) FROM partes').fetchone()[0]
        compact=any(r[1]=='datos_json' for r in con.execute('PRAGMA table_info(partes)'))
        if not compact:con.execute('SELECT 1 FROM atributos_catalogo LIMIT 1')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send_json(self,data,status=200):
            b=json.dumps(data,ensure_ascii=False).encode('utf-8')
            self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
        def do_GET(self):
            if self.headers.get('Host') not in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}:
                self.send_json({'error':'Dirección no válida.'},403);return
            url=urlparse(self.path);query=parse_qs(url.query)
            def arg(k,default=''):return query.get(k,[default])[0]
            try:
                if url.path=='/':
                    b=(ROOT/'index.html').read_bytes();self.send_response(200)
                    self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)))
                    self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(b);return
                with connect(database) as con:
                    if url.path=='/api/meta':self.send_json({'total':total,'version':database.parent.name,'campos':list(next((part(con,r[0])['datos'].keys() for r in con.execute("SELECT codigo FROM partes ORDER BY codigo LIMIT 1")),[])),'campos_productos':_productos.CAMPOS});return
                    if url.path in {'/api/parte','/api/cadena'}:
                        code=arg('codigo').strip().upper()
                        if not code or len(code)>512:self.send_json({'error':'Ingresá un código válido.'},400);return
                        result=part(con,code) if url.path=='/api/parte' else chain(con,code)
                        self.send_json(result or {'encontrado':False,'codigo':code});return
                    if url.path=='/api/catalogo':
                        self.send_json(catalog_page(con, compact, total, arg))
                        return
                self.send_json({'error':'No se encontró esa página.'},404)
            except NumericFilterError as error:self.send_json({'error':str(error)},400)
            except ValueError:self.send_json({'error':'Revisá los datos de búsqueda.'},400)
            except (sqlite3.Error,OSError):self.send_json({'error':'No se pudo leer el catálogo. Revisá que la base de esta ejecución esté disponible.'},500)
    try: server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    except OSError:server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.daemon_threads=True
    threading.Thread(target=server.serve_forever,daemon=True).start()
    server.viewer_url=f'http://127.0.0.1:{server.server_port}/'
    return server

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--base');parser.add_argument('--puerto',type=int,default=8765);parser.add_argument('--abrir',action='store_true')
    args=parser.parse_args();server=launch(args.base,args.puerto)
    if args.abrir:
        import webbrowser
        webbrowser.open(server.viewer_url)
    print('VISOR DE PARTES\nAbrí esta dirección en tu navegador: '+server.viewer_url+'\nPara cerrar el visor, cerrá esta ventana o presioná Ctrl+C.',flush=True)
    try:threading.Event().wait()
    except KeyboardInterrupt:server.shutdown();server.server_close()
