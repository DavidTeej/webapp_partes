"""Prepara el catálogo completo para la web compartida, sin publicar originales ni auditoría."""
import json,sqlite3,pathlib,hashlib,datetime,argparse,shutil
from collections import defaultdict
ROOT=pathlib.Path(__file__).resolve().parent
SOURCE=ROOT if (ROOT/'unificado').exists() or (ROOT/'actualizaciones').exists() or (ROOT/'base').exists() else ROOT.parent
parser=argparse.ArgumentParser(description='Exporta el sitio estático sin publicar nada.')
parser.add_argument('--base',type=pathlib.Path);parser.add_argument('--salida',type=pathlib.Path)
args=parser.parse_args()
DESTINO=args.salida.resolve() if args.salida else ROOT/'dist'
OUT=DESTINO/'datos'
DESTINO.mkdir(parents=True,exist_ok=True)
if DESTINO.resolve()!=(ROOT/'dist').resolve():
    for name in ['index.html','catalog-worker.js','data-client.js']:shutil.copyfile(ROOT/'dist'/name,DESTINO/name)
(DESTINO/'.nojekyll').touch()
def bucket(code):
    h=2166136261
    for b in code.encode('utf-8'):h=((h^b)*16777619)&0xffffffff
    return f'{h%256:02x}'
def save(name,data):
    path=OUT/name;path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    assert path.stat().st_size<24_000_000,(name,path.stat().st_size)
bases=list(SOURCE.glob('unificado/*/partes.sqlite'))+list(SOURCE.glob('actualizaciones/preparadas/*/catalogo.sqlite'))
if (SOURCE/'base/catalogo.sqlite').exists():bases.append(SOURCE/'base/catalogo.sqlite')
dbfile=args.base or max(bases,key=lambda p:p.stat().st_mtime)
db=sqlite3.connect(dbfile);db.row_factory=sqlite3.Row
OUT.mkdir(parents=True,exist_ok=True)
files={};summaries=[];index_files=[];models=defaultdict(list);total=0;field_ids={}
try:
    compact=any(r[1]=='datos_json' for r in db.execute('PRAGMA table_info(partes)'))
    query='SELECT p.* FROM partes p ORDER BY p.codigo' if compact else 'SELECT p.*,a.datos_json FROM partes p LEFT JOIN atributos_catalogo a ON a.codigo=p.codigo ORDER BY p.codigo'
    for p in db.execute(query):
        code=p['codigo'];attrs=json.loads(p['datos_json']) if p['datos_json'] else {}
        associated=attrs.get('Modelos asociados','') if compact else p['modelos']
        attrs.update({'Código':code,'Descripción':p['descripcion'],'Ancho (m)':p['ancho_m'],'Largo (m)':p['largo_m'],'Alto (m)':p['alto_m'],'Peso (kg)':p['peso_kg'],'Modelos asociados':associated,'Reemplazado por':attrs.get('Reemplazado por','') if compact else p['reemplazado_por'],'Reemplaza a':attrs.get('Reemplaza a','') if compact else p['reemplaza_a']})
        attrs['Volumen calculado (m³)']=p['ancho_m']*p['largo_m']*p['alto_m'] if all(p[k] is not None and p[k]>0 for k in ['ancho_m','largo_m','alto_m']) else None
        key=bucket(code)
        if key not in files:
            path=OUT/'fichas'/f'{key}.json';path.parent.mkdir(exist_ok=True)
            files[key]=path.open('w',encoding='utf-8');files[key].write('{')
        f=files[key]
        if f.tell()>1:f.write(',')
        # Un diccionario compartido evita repetir los títulos de las columnas
        # en cientos de miles de fichas. Se conservan íntegros sus valores.
        packed=[]
        for field,value in attrs.items():
            if field in {'Código','Descripción'} or value is None or value=='':continue
            if field not in field_ids:field_ids[field]=len(field_ids)
            packed.extend([field_ids[field],value])
        f.write(json.dumps(code,ensure_ascii=False)+':'+json.dumps([p['descripcion'],packed],ensure_ascii=False,separators=(',',':')))
        grid_fields = ['Subfamilia', 'Ancho (m)', 'Largo (m)', 'Alto (m)', 'Volumen declarado (m³)', 'Volumen calculado (m³)', 'Categoría', 'Kishu', 'País de origen', 'Estado', 'Nivel de embalaje']
        summaries.append([code,p['descripcion'],attrs.get('Marca'),attrs.get('Modelo'),attrs.get('Familia'),attrs.get('SBU'),p['peso_kg']])
        summaries[-1].extend(attrs.get(k) for k in grid_fields)
        labels=set(associated.split(' | '))|{attrs.get('Modelo','')}
        for model in labels:
            if model:models[model].append(total)
        total+=1
        if len(summaries)>=12000:
            name=f'indice/{len(index_files):03}.json';save(name,summaries);index_files.append(name);summaries=[]
    if summaries:
        name=f'indice/{len(index_files):03}.json';save(name,summaries);index_files.append(name)
finally:
    for f in files.values():f.write('}');f.close()
save('modelos.json',list(models.items()))
edges=defaultdict(lambda:defaultdict(list));unique=set()
chain_table='cadenas' if compact else 'reemplazos'
for r in db.execute(f'SELECT antigua,nueva,modelo,codigo_modelo,tipo,cantidad_antigua,cantidad_nueva,pcil,cadena_top FROM {chain_table}'):
    values=tuple(r)
    if values in unique:continue
    unique.add(values)
    for code in set(values[:2]):edges[bucket(code)][code].append(values)
for key in [f'{i:02x}' for i in range(256)]:save(f'cadenas/{key}.json',edges.get(key,{}))
schema_file=next(p for p in [ROOT/'visor/estructura_productos.json',ROOT.parent/'visor/estructura_productos.json'] if p.exists())
save('estructura_productos.json',json.loads(schema_file.read_text(encoding='utf-8')))
save('manifest.json',{'total':total,'version':dbfile.parent.name,'build':datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d%H%M%S'),'indices':index_files,'modelos':'modelos.json','campos':list(field_ids),'resumen_campos':grid_fields})
assert total==db.execute('SELECT COUNT(*) FROM partes').fetchone()[0]
for path in (OUT/'fichas').glob('*.json'):assert path.stat().st_size<24_000_000
print(f'Exportados {total} códigos completos y {len(unique)} relaciones; {len(index_files)} bloques de búsqueda.',flush=True)
print('Tamaño total MB:',round(sum(p.stat().st_size for p in OUT.rglob('*.json'))/1e6,1))
db.close()
