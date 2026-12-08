const worker=new Worker(new URL('./catalog-worker.js',import.meta.url),{type:'module'});
let id=0;const pending=new Map();
worker.onmessage=({data})=>{if(data.progress){const box=document.getElementById('catalogStatus');if(box)box.textContent=data.progress;return}const task=pending.get(data.id);if(!task)return;pending.delete(data.id);data.error?task.reject(new Error(data.error)):task.resolve(data.result)};
worker.onerror=()=>{for(const p of pending.values())p.reject(new Error('No se pudo cargar el catálogo. Volvé a abrir la página.'));pending.clear()};
window.catalogAPI=path=>new Promise((resolve,reject)=>{const req=++id;pending.set(req,{resolve,reject});worker.postMessage({id:req,path})});
