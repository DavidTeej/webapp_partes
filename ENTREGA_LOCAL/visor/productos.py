"""Campos de productos y exportación de una sola hoja. Conserva los faltantes como vacíos."""
from pathlib import Path
import json,math,re

ESTRUCTURA=json.loads(Path(__file__).with_name('estructura_productos.json').read_text(encoding='utf-8'))
CAMPOS=ESTRUCTURA['columnas']

def disponible(value):
    return value is not None and value!=''

def numero_positivo(value):
    if isinstance(value,bool):return None
    if isinstance(value,str):
        value=value.strip()
        if not re.fullmatch(r'\d+(?:[.,]\d+)?',value):return None
        value=float(value.replace(',','.'))
    return value if isinstance(value,(int,float)) and math.isfinite(value) and value>0 else None

def completar_datos(datos):
    result=dict(datos)
    if 'Estado del ítem' not in result and disponible(result.get('Estado')):result['Estado del ítem']=result['Estado']
    result['Estado']=result.get('Estado Producto')
    dims=[numero_positivo(result.get(k)) for k in ['Ancho (m)','Largo (m)','Alto (m)']]
    if not disponible(result.get('Volumen calculado (m³)')):
        result['Volumen calculado (m³)']=math.prod(dims) if all(x is not None for x in dims) else None
    for campo in CAMPOS:
        name=campo['nombre'];value=None
        for source in [name]+campo['fuentes']:
            candidate=result.get(source)
            if not disponible(candidate):continue
            if name=='Volumen':
                candidate=numero_positivo(candidate)
                if candidate is None:continue
            if name=='Código Sustituto' and source=='Reemplazado por' and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]*',str(candidate)):
                continue
            value=candidate;break
        result[name]=value
    return result

def recorrer_catalogo(con):
    compact=any(r[1]=='datos_json' for r in con.execute('PRAGMA table_info(partes)'))
    query='SELECT p.* FROM partes p ORDER BY p.codigo' if compact else 'SELECT p.*,a.datos_json FROM partes p LEFT JOIN atributos_catalogo a ON a.codigo=p.codigo ORDER BY p.codigo'
    cur=con.execute(query);keys=[c[0] for c in cur.description]
    for values in cur:
        row=dict(zip(keys,values));data=json.loads(row['datos_json']) if row['datos_json'] else {}
        data.update({'Código':row['codigo'],'Descripción':row['descripcion'],'Ancho (m)':row['ancho_m'],'Largo (m)':row['largo_m'],'Alto (m)':row['alto_m'],'Peso (kg)':row['peso_kg'],'Modelos asociados':data.get('Modelos asociados','') if compact else row['modelos'],'Reemplazado por':data.get('Reemplazado por','') if compact else row['reemplazado_por'],'Reemplaza a':data.get('Reemplaza a','') if compact else row['reemplaza_a']})
        yield completar_datos(data)

def titulo(campo):
    return campo['nombre']+(f" ({campo['unidad']})" if campo['unidad'] else '')

def exportar_productos(con,destino):
    import openpyxl
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font,PatternFill
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    destino=Path(destino);destino.parent.mkdir(parents=True,exist_ok=True)
    temporal=destino.with_name(destino.stem+'_en_preparacion.xlsx')
    book=openpyxl.Workbook(write_only=True);sheet=book.create_sheet('Productos');sheet.freeze_panes='C2'
    titles=[titulo(f) for f in CAMPOS]
    for i,campo in enumerate(CAMPOS,1):sheet.column_dimensions[openpyxl.utils.get_column_letter(i)].width=60 if campo['nombre'] in ['Nombre','Observaciones','Motivo Rechazo'] else 24
    header=[]
    for title in titles:
        cell=WriteOnlyCell(sheet,value=title);cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='24567A');header.append(cell)
    sheet.append(header);count=0
    for data in recorrer_catalogo(con):
        row=[]
        for campo in CAMPOS:
            value=data.get(campo['nombre'])
            if isinstance(value,str):
                value=ILLEGAL_CHARACTERS_RE.sub(' ',value)
                if len(value)>32767:raise ValueError(f"El campo {campo['nombre']} del código {data.get('Código')} supera el límite de Excel. Se conserva en la base; no se recorta.")
                cell=WriteOnlyCell(sheet,value=value);cell.data_type='s';row.append(cell)
            else:row.append(value)
        sheet.append(row);count+=1
    expected=con.execute('SELECT COUNT(*) FROM partes').fetchone()[0]
    if count!=expected:raise ValueError('El listado de productos no contiene todos los códigos.')
    sheet.auto_filter.ref=f'A1:{openpyxl.utils.get_column_letter(len(CAMPOS))}{count+1}'
    book.save(temporal);temporal.replace(destino)
    print(f'Productos: {count:,} códigos, una hoja y {len(CAMPOS)} columnas; campos sin información en blanco.',flush=True)
    print(destino,flush=True)
    return count
