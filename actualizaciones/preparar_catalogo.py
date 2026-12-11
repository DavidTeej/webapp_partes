"""Prepara una base nueva, sin activar servicios ni modificar la web publicada."""
from pathlib import Path
import argparse,csv,datetime,hashlib,json,math,os,sqlite3,sys,unicodedata

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'.deps'))

def texto(v):
    if v is None:return ''
    if isinstance(v,float) and v.is_integer():return str(int(v))
    return str(v).strip()

def normal(v):
    return ''.join(c for c in unicodedata.normalize('NFD',texto(v).lower()) if unicodedata.category(c)!='Mn').replace('_',' ').strip()

def medida(v):
    if not texto(v):return None
    try:n=float(texto(v).replace(',','.'))
    except ValueError:raise ValueError(f'Medida no válida: {v!r}. Usar metros y kilos.')
    if not math.isfinite(n) or n<=0:raise ValueError(f'Medida no positiva: {v!r}. Dejá vacío si no se conoce.')
    return n

def registros(datos):
    code=texto(datos.get('Código')).upper()
    return (code,texto(datos.get('Descripción')),texto(datos.get('Marca')),texto(datos.get('Modelo')),
            texto(datos.get('Familia')),texto(datos.get('Subfamilia')),texto(datos.get('SBU')),
            *[datos.get(k) for k in ['Ancho (m)','Largo (m)','Alto (m)','Peso (kg)']],json.dumps(datos,ensure_ascii=False,default=str))

def preparar(base,excel=None,salida=None):
    base=Path(base).resolve()
    destino=Path(salida or ROOT/'actualizaciones'/'preparadas')/datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    destino.mkdir(parents=True)
    temporal=destino/'catalogo_en_preparacion.sqlite';final=destino/'catalogo.sqlite'
    source=sqlite3.connect(base);source.row_factory=sqlite3.Row
    db=sqlite3.connect(temporal)
    db.executescript('''CREATE TABLE partes(codigo TEXT PRIMARY KEY,descripcion TEXT,marca TEXT,modelo TEXT,
      familia TEXT,subfamilia TEXT,sbu TEXT,ancho_m REAL,largo_m REAL,alto_m REAL,peso_kg REAL,datos_json TEXT NOT NULL);
      CREATE TABLE cadenas(antigua TEXT,nueva TEXT,modelo TEXT,codigo_modelo TEXT,tipo TEXT,
      cantidad_antigua TEXT,cantidad_nueva TEXT,pcil TEXT,cadena_top TEXT);
      CREATE TABLE metadatos(clave TEXT PRIMARY KEY,valor TEXT);''')
    insert='INSERT OR REPLACE INTO partes VALUES('+','.join('?' for _ in range(12))+')'
    stats={'codigos_base':0,'filas_excel':0,'codigos_actualizados':0,'codigos_nuevos_excel':0,'duplicados_identicos':0}
    try:
        print('Preparando la base de trabajo; la web actual sigue funcionando.',flush=True)
        compact=any(r[1]=='datos_json' for r in source.execute('PRAGMA table_info(partes)'))
        query='SELECT p.*,p.datos_json AS atributos FROM partes p' if compact else 'SELECT p.*,a.datos_json AS atributos FROM partes p LEFT JOIN atributos_catalogo a ON a.codigo=p.codigo'
        for row in source.execute(query):
            data=json.loads(row['atributos']) if row['atributos'] else {}
            data.update({'Código':row['codigo'],'Descripción':row['descripcion'],'Ancho (m)':row['ancho_m'],
                         'Largo (m)':row['largo_m'],'Alto (m)':row['alto_m'],'Peso (kg)':row['peso_kg'],
                         'Modelos asociados':data.get('Modelos asociados','') if compact else row['modelos'],
                         'Reemplazado por':data.get('Reemplazado por','') if compact else row['reemplazado_por'],
                         'Reemplaza a':data.get('Reemplaza a','') if compact else row['reemplaza_a']})
            db.execute(insert,registros(data));stats['codigos_base']+=1
        db.execute('CREATE UNIQUE INDEX uq_cadenas ON cadenas(antigua,nueva,modelo,codigo_modelo,tipo,cantidad_antigua,cantidad_nueva,pcil,cadena_top)')
        table='cadenas' if compact else 'reemplazos'
        for r in source.execute(f'SELECT DISTINCT antigua,nueva,modelo,codigo_modelo,tipo,cantidad_antigua,cantidad_nueva,pcil,cadena_top FROM {table}'):
            db.execute('INSERT OR IGNORE INTO cadenas VALUES(?,?,?,?,?,?,?,?,?)',tuple(r))
        refs={}
        reference=ROOT/'referencias/clasificacion_modelos.csv'
        if reference.exists():
            with reference.open(encoding='utf-8-sig',newline='') as f:
                refs={''.join(r['MODELO'].upper().split()):r for r in csv.DictReader(f)}
        if excel:
            import openpyxl
            wb=openpyxl.load_workbook(excel,read_only=True,data_only=True)
            if len(wb.worksheets)!=1:raise ValueError('Usar el Excel completo de una sola hoja. El archivo tiene varias hojas.')
            rows=wb.active.iter_rows(values_only=True);headers=[texto(x) for x in next(rows)]
            aliases={'codigo':'Código','pn':'Código','part number':'Código','partnumber':'Código','descripcion':'Descripción',
                     'marca':'Marca','modelo':'Modelo','familia':'Familia','subfamilia':'Subfamilia','sub familia':'Subfamilia',
                     'sbu':'SBU','ancho (m)':'Ancho (m)','largo (m)':'Largo (m)','alto (m)':'Alto (m)','peso (kg)':'Peso (kg)',
                     'reemplazado por':'Reemplazado por','reemplaza a':'Reemplaza a'}
            schema_path=ROOT/'visor/estructura_productos.json'
            core={'Nombre':'Descripción','Peso Neto':'Peso (kg)','Profundidad':'Largo (m)','Ancho':'Ancho (m)','Alto':'Alto (m)','Volumen':'Volumen declarado (m³)','Código Kishu':'Kishu','Código Sustituto':'Reemplazado por','Estado':'Estado Producto'}
            if schema_path.exists():
                for field in json.loads(schema_path.read_text(encoding='utf-8'))['columnas']:
                    for header in [field['nombre'],field['nombre']+(f" ({field['unidad']})" if field['unidad'] else '')]:
                        aliases[normal(header)]=core.get(field['nombre'],field['nombre'])
            headers=[aliases.get(normal(h),h) for h in headers]
            if 'Código' not in headers:raise ValueError('Falta una columna llamada Código o PN.')
            if len([h for h in headers if h])!=len(set(h for h in headers if h)):raise ValueError('Hay títulos de columnas repetidos.')
            seen={}
            try:
                for rowno,values in enumerate(rows,2):
                    if not any(texto(v) for v in values):continue
                    incoming={h:v for h,v in zip(headers,values) if h and texto(v)}
                    code=texto(incoming.get('Código')).upper()
                    if not code:raise ValueError(f'Fila {rowno}: hay datos pero falta el código.')
                    incoming['Código']=code
                    for k in ['Ancho (m)','Largo (m)','Alto (m)','Peso (kg)']:
                        if k in incoming:incoming[k]=medida(incoming[k])
                    signature=json.dumps(incoming,sort_keys=True,default=str,ensure_ascii=False)
                    if code in seen:
                        if seen[code]!=signature:raise ValueError(f'Código {code}: filas duplicadas con datos distintos. Revisar el Excel.')
                        stats['duplicados_identicos']+=1;continue
                    seen[code]=signature;stats['filas_excel']+=1
                    previous=db.execute('SELECT datos_json FROM partes WHERE codigo=?',(code,)).fetchone()
                    data=json.loads(previous[0]) if previous else {'Código':code}
                    data.update(incoming)
                    ref=refs.get(''.join(texto(data.get('Modelo')).upper().split()))
                    if ref:
                        for old,new in [('MARCA','Marca'),('FAMILIA','Familia'),('SUB FAMILIA','Subfamilia'),('MODELO','Modelo'),('SBU','SBU')]:
                            if texto(ref[old]):data[new]=texto(ref[old])
                    db.execute(insert,registros(data));stats['codigos_actualizados' if previous else 'codigos_nuevos_excel']+=1
                    for field,direction in [('Reemplazado por',True),('Reemplaza a',False)]:
                        if field not in incoming:continue
                        for target in texto(incoming[field]).split(' | '):
                            target=target.strip().upper()
                            if not target or target==code:continue
                            if not db.execute('SELECT 1 FROM partes WHERE codigo=?',(target,)).fetchone():db.execute(insert,registros({'Código':target}))
                            old,new=(code,target) if direction else (target,code)
                            db.execute('INSERT OR IGNORE INTO cadenas VALUES(?,?,?,?,?,?,?,?,?)',(old,new,texto(data.get('Modelo')),'','Informado en Excel','','','',''))
            finally:wb.close()
        db.executescript('''CREATE INDEX ix_modelo ON partes(modelo); CREATE INDEX ix_familia ON partes(familia);
          CREATE INDEX ix_cadena_antigua ON cadenas(antigua); CREATE INDEX ix_cadena_nueva ON cadenas(nueva);''')
        stats['codigos_totales']=db.execute('SELECT COUNT(*) FROM partes').fetchone()[0]
        stats['relaciones_cadena']=db.execute('SELECT COUNT(*) FROM cadenas').fetchone()[0]
        assert stats['codigos_totales']>=stats['codigos_base']
        db.execute('INSERT INTO metadatos VALUES(?,?)',('preparacion',json.dumps(stats)))
        db.commit();assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        db.close();source.close();os.replace(temporal,final)
        digest=hashlib.sha256()
        with final.open('rb') as f:
            for block in iter(lambda:f.read(1048576),b''):digest.update(block)
        stats.update(archivo='catalogo.sqlite',tamano_mb=round(final.stat().st_size/1e6,1),sha256=digest.hexdigest(),estado='preparado_localmente_no_publicado')
        (destino/'resumen.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(stats,ensure_ascii=False,indent=2),flush=True)
        print('Preparación terminada. No se ha activado ni actualizado ningún servicio externo.',flush=True)
        return final,stats
    except Exception:
        db.rollback();db.close();source.close();raise

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Prepara una actualización sin cambiar la web publicada.')
    parser.add_argument('--excel',type=Path);parser.add_argument('--base',type=Path);parser.add_argument('--salida',type=Path)
    args=parser.parse_args()
    bases=list(ROOT.glob('unificado/*/partes.sqlite'))+list(ROOT.glob('actualizaciones/preparadas/*/catalogo.sqlite'))
    if (ROOT/'base/catalogo.sqlite').exists():bases.append(ROOT/'base/catalogo.sqlite')
    base=args.base or max(bases,key=lambda p:p.stat().st_mtime)
    preparar(base,args.excel,args.salida)
