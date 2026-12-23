'use strict';
const $=id=>document.getElementById(id), token=location.hash.slice(1)||sessionStorage.getItem('localToken')||'';
if(token)sessionStorage.setItem('localToken',token);
history.replaceState(null,'',location.pathname);
let selected=[], current=null, busy=false;
function error(e){$('error').textContent=e.message||String(e)}
async function api(path,body,raw=false){const res=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'X-Local-Token':token,...(raw?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:raw?body:JSON.stringify(body)});const data=await res.json();if(!res.ok)throw Error(data.error||'请求失败');return data}
function renderFiles(){ $('count').textContent=`${selected.length} 个文件`; $('size').textContent=(selected.reduce((s,x)=>s+x.file.size,0)/1048576).toFixed(1)+' MB'; $('filelist').replaceChildren();selected.forEach((x,i)=>{const li=document.createElement('li'),span=document.createElement('span'),btn=document.createElement('button');span.textContent=x.name;btn.textContent='×';btn.disabled=busy;btn.onclick=()=>{selected.splice(i,1);renderFiles()};li.append(span,btn);$('filelist').append(li)}) }
function add(items){if(busy)return;selected.push(...items);renderFiles()}
async function walk(entry,prefix=''){if(entry.isFile)return [{file:await new Promise((ok,no)=>entry.file(ok,no)),name:prefix+entry.name}];if(entry.isDirectory){const reader=entry.createReader();let out=[],batch;do{batch=await new Promise((ok,no)=>reader.readEntries(ok,no));for(const child of batch)out.push(...await walk(child,prefix+entry.name+'/'))}while(batch.length);return out}return []}
$('pick').onclick=()=>$('files').click();$('pickdir').onclick=()=>$('folder').click();
for(const id of ['files','folder'])$(id).onchange=e=>{add([...e.target.files].map(file=>({file,name:file.webkitRelativePath||file.name})));e.target.value=''};
$('clear').onclick=()=>{if(!busy){selected=[];renderFiles()}};
$('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('over')};$('drop').ondragleave=()=>$('drop').classList.remove('over');
$('drop').ondrop=async e=>{e.preventDefault();$('drop').classList.remove('over');if(busy)return;try{const entries=[...e.dataTransfer.items].map(i=>i.webkitGetAsEntry?.()).filter(Boolean);if(entries.length){for(const entry of entries)add(await walk(entry))}else add([...e.dataTransfer.files].map(file=>({file,name:file.name})))}catch(e){error(e)}};
function setBusy(value){busy=value;$('handoff').disabled=value||!current;for(const id of ['start','pick','pickdir','clear','model','mode','dpi','device','retest','overwrite'])$(id).disabled=value;renderFiles()}
function renderResults(data){$('status').textContent=data.status;$('message').textContent=data.message;$('progress').max=Math.max(data.total,1);$('progress').value=data.completed;$('resultlist').replaceChildren();data.results.forEach((r,i)=>{const row=document.createElement('div');row.className='result';const info=document.createElement('div'),name=document.createElement('strong'),state=document.createElement('small');name.textContent=r.label;state.textContent=r.status;info.append(name,state);row.append(info);if(r.path){const actions=document.createElement('div');actions.className='buttons';if(r.can_preview){const preview=document.createElement('button');preview.textContent='预览对照';preview.disabled=['排队中','处理中'].includes(data.status);preview.onclick=()=>openPreview(i);actions.append(preview);}const open=document.createElement('button');open.className='secondary';open.textContent=r.path.endsWith('.html')?'打开对照':'打开 JSON';open.onclick=()=>api('/api/open',{id:current,index:i}).catch(error);actions.append(open);if(r.path.endsWith('.json')){const download=document.createElement('button');download.textContent='下载 JSON';download.onclick=async()=>{try{const data=await api(`/api/download?id=${current}&index=${i}`);const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=r.path.split(/[\\/]/).pop();a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){error(e)}};actions.append(download)}row.append(actions)}$('resultlist').append(row)})}
async function poll(){try{sessionStorage.setItem('currentTask',current);const j=await api('/api/status?id='+current);renderResults(j);if(['排队中','处理中'].includes(j.status))setTimeout(poll,1200);else setBusy(false)}catch(e){sessionStorage.removeItem('currentTask');error(e);setBusy(false)}}
$('start').onclick=async()=>{try{$('error').textContent='';if(!selected.length)throw Error('请先添加文件或文件夹');if(selected.length>5000||selected.some(x=>x.file.size>64*1048576)||selected.reduce((s,x)=>s+x.file.size,0)>512*1048576)throw Error('超过限制：最多5000个文件，单文件64 MiB，总计512 MiB');setBusy(true);$('resultlist').replaceChildren();const j=await api('/api/create',{model_root:$('model').value.trim(),mode:$('mode').value,dpi:Number($('dpi').value),device:$('device').value,retest:$('retest').checked,overwrite:$('overwrite').checked});current=j.id;for(let i=0;i<selected.length;i++){const x=selected[i];$('status').textContent='正在导入本机';$('message').textContent=`${i+1}/${selected.length} · ${x.name}`;await api(`/api/upload?id=${current}&name=${encodeURIComponent(x.name)}`,x.file,true)}await api('/api/start',{id:current});$('openfolder').disabled=false;$('openlog').disabled=false;poll()}catch(e){error(e);setBusy(false)}};
$('openfolder').onclick=()=>api('/api/open',{id:current,target:'folder'}).catch(error);$('openlog').onclick=()=>api('/api/open',{id:current,target:'log'}).catch(error);
if(!token){error(Error('请通过“启动测试页面”入口打开页面；不要直接打开 HTML 文件。'));$('start').disabled=true}
if(token&&sessionStorage.getItem('currentTask')){current=sessionStorage.getItem('currentTask');$('openfolder').disabled=false;$('openlog').disabled=false;setBusy(true);poll()}

$('handoff').onclick=async()=>{
  $('handoff').disabled=true;
  try {
    $('exportmessage').textContent='正在本地生成交接包…';
    const result=await api('/api/export',{id:current});
    const response=await fetch(result.url,{headers:{'X-Local-Token':token}});
    if(!response.ok)throw Error('交接包下载失败，可在任务文件夹中查看 handoff.zip');
    const url=URL.createObjectURL(await response.blob());
    const a=document.createElement('a');a.href=url;a.download=result.filename;a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
    $('exportmessage').textContent='交接包已保存到任务目录 handoff.zip，并已请求浏览器下载。请先检查包内 manifest.json 的失败和未处理项。';
  } catch(e){error(e);$('exportmessage').textContent='导出未完成，请检查错误提示。'}
  finally{$('handoff').disabled=busy||!current;}
};

let previewIndex=null;
async function loadPreview(page=1){
  $('previewnote').textContent='正在生成当前页，不重新识别…';
  const result=await api('/api/preview',{id:current,index:previewIndex,page});
  $('previewpage').replaceChildren(...result.pages.map(n=>{const o=document.createElement('option');o.value=n;o.textContent=result.labels?.[n]||'第 '+n+' 页';return o}));
  $('previewpage').value=page;
  $('previewframe').src=result.url;
  $('previewnote').textContent=result.labels?.[page]?'点击左右条目联动核对。仅在点击保存时生成对照包。':'临时预览不保存对照文件；切换页码前请导出需要保留的核对记录。';
}
async function openPreview(index){
  $('previewpage').replaceChildren();
  previewIndex=index;$('previewdialog').showModal();
  try{await loadPreview()}catch(e){$('previewnote').textContent=e.message}
}
$('previewpage').onchange=()=>loadPreview(Number($('previewpage').value)).catch(e=>$('previewnote').textContent=e.message);
$('previewclose').onclick=()=>$('previewdialog').close();
$('previewdialog').onclose=()=>{$('previewframe').src='about:blank'};
$('previewsave').onclick=async()=>{
  $('previewsave').disabled=true;
  try{const r=await api('/api/preview',{id:current,index:previewIndex,page:Number($('previewpage').value)||1,save:true});$('previewnote').textContent='已保存全部页面：'+r.path}
  catch(e){$('previewnote').textContent=e.message}
  finally{$('previewsave').disabled=false}
};
