const dataURL=new URL('./datos/',import.meta.url);let manifestPromise,indexPromise;
const chunks=new Map();let schemaPromise;
function schema(){return schemaPromise??=raw("estructura_productos.json")}
async function raw(name){const r=await fetch(new URL(name,dataURL),{cache:['manifest.json','estructura_productos.json'].includes(name)?'no-store':'default'});if(!r.ok)throw Error('No se pudo cargar una parte del catálogo. Intentá de nuevo.');return r.json()}
function manifest(){return manifestPromise??=raw('manifest.json')}
async function asset(name){const m=await manifest();return raw(name+'?v='+m.build)}
function bucket(code){let h=2166136261;for(const b of new TextEncoder().encode(code)){h=Math.imul(h^b,16777619)>>>0}return(h%256).toString(16).padStart(2,'0')}
async function chunk(kind,code){const path=kind+'/'+bucket(code)+'.json';if(!chunks.has(path))chunks.set(path,asset(path).catch(e=>{chunks.delete(path);throw e}));return chunks.get(path)}
function progress(s){if(typeof self!=='undefined')self.postMessage({progress:s})}
async function index(){return indexPromise??=(async()=>{const m=await manifest(),parts=new Array(m.indices.length);let next=0,done=0;await Promise.all(Array.from({length:4},async()=>{while(next<m.indices.length){const i=next++;parts[i]=await asset(m.indices[i]);done++;progress('Preparando búsqueda: '+Math.round(done/m.indices.length*100)+'%')}}));const rows=parts.flat(),byCode=new Map(rows.map((r,i)=>[r[0],i])),models=await asset(m.modelos);if(rows.length!==m.total)throw Error('El catálogo no se cargó completo. Volvé a abrir la página.');progress('Catálogo listo.');return {rows,byCode,models}})().catch(e=>{indexPromise=null;throw e})}
function enrich(data){const dims=['Ancho (m)','Largo (m)','Alto (m)'].map(k=>data[k]);if(data['Volumen calculado (m³)']==null)data['Volumen calculado (m³)']=dims.every(v=>typeof v==='number'&&v>0)?dims.reduce((a,b)=>a*b,1):null;return data}
function positive(v){if(typeof v==='string'){if(!/^\d+(?:[.,]\d+)?$/.test(v.trim()))return null;v=Number(v.replace(',','.'))}return typeof v==='number'&&Number.isFinite(v)&&v>0?v:null}
function productData(data,fields){const result={...data};if(!('Estado del ítem' in result)&&result.Estado!==null&&result.Estado!==undefined&&result.Estado!=='')result['Estado del ítem']=result.Estado;result.Estado=result['Estado Producto']??null;for(const field of fields){let value=null;for(const source of [field.nombre,...field.fuentes]){let v=result[source];if(v===null||v===undefined||v==='')continue;if(field.nombre==='Volumen'){v=positive(v);if(v===null)continue}if(field.nombre==='Código Sustituto'&&source==='Reemplazado por'&&!/^[A-Za-z0-9][A-Za-z0-9._/-]*$/.test(String(v)))continue;value=v;break}result[field.nombre]=value}return result}
async function getPart(code){const c=await chunk('fichas',code),row=c[code];if(!row)return{encontrado:false,codigo:code};const m=await manifest(),data=Object.fromEntries(m.campos.map(k=>[k,null]));data['Código']=code;data['Descripción']=row[0];for(let i=0;i<row[1].length;i+=2)data[m.campos[row[1][i]]]=row[1][i+1];return{codigo:code,descripcion:row[0],datos:productData(enrich(data),(await schema()).columnas)}}
async function getChain(code){const idx=await index();if(!idx.byCode.has(code))return{encontrado:false,codigo:code};
const pending=[code],seen=new Set(),edges=new Map();let partial=false;
while(pending.length){if(seen.size>=150||edges.size>=500){partial=true;break}const node=pending.shift();if(seen.has(node))continue;seen.add(node);const c=await chunk('cadenas',node);for(const e of c[node]??[]){const key=JSON.stringify(e);if(!edges.has(key)&&edges.size>=500){partial=true;continue}edges.set(key,e);for(const n of e.slice(0,2))if(!seen.has(n))pending.push(n)}}
const forward=new Map();for(const e of edges.values())if(e[0]!==e[1]){if(!forward.has(e[0]))forward.set(e[0],new Set());forward.get(e[0]).add(e[1])}
const paths=[],destinations=new Set();let cycle=false;
function walk(n,path){if(paths.length>=30||path.length>80){partial=true;return}if(path.includes(n)){cycle=true;paths.push({codigos:[...path,n],ciclo:true});return}const next=forward.get(n);if(!next?.size){destinations.add(n);paths.push({codigos:[...path,n],ciclo:false});return}for(const t of [...next].sort())walk(t,[...path,n])}walk(code,[]);
const desc=n=>idx.rows[idx.byCode.get(n)]?.[1]??'';
const relations=[...edges.values()].map(e=>({antigua:e[0],nueva:e[1],modelo:e[2],codigo_modelo:e[3],tipo:e[4],cantidad_antigua:e[5],cantidad_nueva:e[6],pcil:e[7],cadena_top:e[8],descripcion_antigua:desc(e[0]),descripcion_nueva:desc(e[1])}));relations.sort((a,b)=>Number(!destinations.has(a.nueva))-Number(!destinations.has(b.nueva))||a.antigua.localeCompare(b.antigua));
return{encontrado:true,codigo:code,descripcion:desc(code),destinos:[...destinations].sort(),estado:cycle||partial||destinations.size>1?'revisar':forward.has(code)?'destino_documentado':'sin_cambio_posterior',ciclo:cycle,parcial:partial,hay_cambios:relations.some(e=>e.antigua!==e.nueva),caminos:paths,top_declarados:[...new Set(relations.map(e=>e.cadena_top).filter(Boolean))].sort(),relaciones:relations}}

const summaryFields=['Código','Descripción','Marca','Modelo','Familia','SBU','Peso (kg)'];
const tableFilters=[
    ['codigo','Código','prefix'],
    ['descripcion','Descripción','contains'],
    ['modelo','Modelo','contains'],
    ['familia','Familia','contains'],
    ['subfamilia','Subfamilia','contains'],
    ['categoria','Categoría','contains'],
    ['sbu','SBU','exact'],
];
const textSearchFields=['Descripción','Modelo','Familia','Subfamilia','Categoría'];
const pageSizes=['20','40','100'];
let lastCatalogMatches;

function normalized(value){
    return String(value??'').trim().normalize('NFD').replace(/\p{M}/gu,'').toLowerCase();
}

function searchParam(args,key){
    return (args.get(key)??'').trim().slice(0,128).trim();
}

function matchesFilter(value,filter){
    if(filter.type==='prefix')return String(value??'').startsWith(filter.term);
    const candidate=normalized(value);
    if(filter.type==='exact')return candidate===filter.term;
    return candidate.includes(filter.term);
}

function matchingRows(index,positions,args){
    const rawQuery=searchParam(args,'q');
    const queryPrefix=rawQuery.toUpperCase();
    const query=normalized(rawQuery);
    const filters=tableFilters.map(([param,field,type])=>({
        column:positions.get(field),type,
        term:type==='prefix'?searchParam(args,param).toUpperCase():normalized(searchParam(args,param))
    })).filter(filter=>filter.term);
    if(!query&&!filters.length)return null;

    // Paging through the same search should reuse its matches.
    const key=JSON.stringify([queryPrefix,query,filters]);
    if(lastCatalogMatches?.key===key)return lastCatalogMatches.hits;

    const preferred=[];
    const remaining=[];
    for(let i=0;i<index.rows.length;i++){
        const row=index.rows[i];
        if(!filters.every(filter=>matchesFilter(row[filter.column],filter)))continue;
        if(!query||row[0].startsWith(queryPrefix))preferred.push(i);
        else remaining.push(i);
    }

    // As in the original search, matching code prefixes take priority.
    // Evaluate that priority only among rows that satisfy the column filters.
    let hits=preferred;
    if(query&&!preferred.length&&remaining.length){
        const modelHits=new Set();
        for(const [label,ids] of index.models){
            if(normalized(label).includes(query))for(const id of ids)modelHits.add(id);
        }
        const textColumns=textSearchFields.map(field=>positions.get(field));
        hits=remaining.filter(i=>modelHits.has(i)||
            textColumns.some(column=>normalized(index.rows[i][column]).includes(query)));
    }
    lastCatalogMatches={key,hits};
    return hits;
}

function summaryRow(row,fields){
    const datos=Object.fromEntries(fields.map((field,i)=>[field,row[i]??null]));
    enrich(datos);
    datos.Volumen=positive(datos['Volumen declarado (m³)'])??positive(datos['Volumen calculado (m³)']);
    return {
        codigo:row[0],descripcion:row[1],marca:row[2],modelo:row[3],familia:row[4],
        sbu:row[5],peso_kg:row[6],datos
    };
}

async function getCatalog(args){
    const indexData=await index();
    const manifestData=await manifest();
    const fields=summaryFields.concat(manifestData.resumen_campos??[]);
    const positions=new Map(fields.map((field,position)=>[field,position]));
    const hits=matchingRows(indexData,positions,args);

    const requestedSize=(args.get('por_pagina')??'').trim();
    const pageSize=pageSizes.includes(requestedSize)?Number(requestedSize):40;
    const total=hits?.length??indexData.rows.length;
    const pages=Math.ceil(total/pageSize);
    const requestedPage=(args.get('pagina')??'').trim();
    const pageNumber=/^[+-]?[0-9]+$/.test(requestedPage)?Number(requestedPage):1;
    const page=Math.max(1,Math.min(Math.max(1,pages),pageNumber));
    const offset=(page-1)*pageSize;
    const pageRows=hits===null
        ?indexData.rows.slice(offset,offset+pageSize)
        :hits.slice(offset,offset+pageSize).map(i=>indexData.rows[i]);

    let rows=pageRows.map(row=>summaryRow(row,fields));
    if(args.get('completo')==='1'){
        rows=await Promise.all(rows.map(async row=>({...row,datos:(await getPart(row.codigo)).datos})));
    }
    return {total,paginas:pages,por_pagina:pageSize,pagina:page,mas:page<pages,filas:rows};
}

export async function handle(path){const url=new URL(path,'https://catalog.invalid'),args=url.searchParams;
if(url.pathname==='/api/meta'){const m=await manifest();return{total:m.total,version:m.version,campos:[...new Set([...m.campos,'Volumen calculado (m³)'])],campos_productos:(await schema()).columnas}}
if(url.pathname==='/api/parte')return getPart((args.get('codigo')??'').trim().toUpperCase());
if(url.pathname==='/api/cadena')return getChain((args.get('codigo')??'').trim().toUpperCase());
if(url.pathname==='/api/catalogo')return getCatalog(args);

throw Error('No se encontró esa consulta.')}
if(typeof self!=='undefined')self.onmessage=async({data})=>{try{self.postMessage({id:data.id,result:await handle(data.path)})}catch(e){self.postMessage({id:data.id,error:e.message})}};
