"""Offline source comparison for native documents."""
from email import policy
from email.parser import BytesParser
from html import escape
from review_preview import HEAD, digest

STYLE = """<style>
body{margin:12px;background:#f5f8f7}h2{font-size:18px}main{display:grid;grid-template-columns:55% 45%;gap:6px}
section{overflow:auto;height:73vh;background:white;border:1px solid #dae4df}
h3{position:sticky;top:0;background:#e5f2ee;padding:10px;margin:0;z-index:2;font-size:15px}
article,td,th{padding:9px;border:1px solid #e0e6e4;white-space:pre-wrap;overflow-wrap:anywhere}
table{border-collapse:collapse}td{min-width:100px;max-width:350px}th{background:#eef4f2}
[data-key]{cursor:pointer} [data-key]:hover{background:#edf7fb}.active{background:#ffe5a6!important;outline:2px solid #df8915;outline-offset:-2px}
small{display:block;color:#356556}.missing{background:#fff1e5}p{font-size:14px}
</style>"""
JS = """<script>
const groups=new Map();
for(const el of document.querySelectorAll('[data-key]')){
 const key=el.dataset.key;
 if(!groups.has(key))groups.set(key,[]);
 groups.get(key).push(el);
 el.onclick=()=>{
 document.querySelectorAll('.active').forEach(x=>x.classList.remove('active'));
 for(const x of groups.get(key)){x.classList.add('active');if(x!==el)x.scrollIntoView({block:'center',inline:'center'})}
 };
}
</script></html>"""

def esc(x):
    return escape(str(x))

def item(key,label,value,missing=False):
    return f'<article class="{"missing" if missing else ""}" data-key="{esc(key)}"><small>{esc(label)}</small>{esc(value)}</article>'

def layout(title,left,right,notes):
    return (HEAD+STYLE+'<h2>'+esc(title)+'</h2><p>'+esc(notes)+'</p><main><section><h3>原文件内容</h3>'+
            (left or '<p>无内容</p>')+'</section><section><h3>JSON 提取结果</h3>'+
            (right or '<p>无文本块</p>')+'</section></main>'+JS)

def email_view(source,data):
    from eml_extract import TextHTML
    mail=BytesParser(policy=policy.default).parsebytes(source.read_bytes())
    left=[]; right=[]
    for key,header,label in [('subject','Subject','主题'),('sender','From','发件人'),('recipients','To','收件人'),
                             ('cc','Cc','抄送'),('mail_date','Date','时间'),('message_id','Message-ID','邮件标识')]:
        raw=[str(v) for v in mail.get_all(header,[])]
        got=data['mail_headers'].get(key,[])
        if raw or got:
            left.append(item(key,label,'\n'.join(raw),raw!=got))
            right.append(item(key,label,'\n'.join(got),raw!=got))
    blocks={s['locator']:s for pg in data['pages'] for s in pg['segments']}
    def walk(part,loc):
        kind=part.get_content_type()
        if part.get_filename() or part.get_content_disposition()=='attachment' or kind=='message/rfc822':
            left.append(item(loc,'附件 · '+loc,part.get_filename() or '未命名附件'))
        elif part.is_multipart():
            for i,child in enumerate(part.iter_parts(),1):
                walk(child,loc+'.'+str(i))
        elif kind in ('text/plain','text/html'):
            raw=part.get_payload(decode=True) or b''
            for enc in (part.get_content_charset(),'utf-8','gb18030','big5'):
                if not enc:continue
                try:
                    text=raw.decode(enc)
                    break
                except (LookupError,UnicodeError):continue
            else:text=raw.decode('utf8','replace')
            if kind=='text/html':
                parser=TextHTML();parser.feed(text);parser.close();text=parser.text()
            left.append('<h4>'+esc(loc+' · '+kind)+'</h4>')
            for n,line in enumerate(text.splitlines(),1):
                if not line.strip():continue
                k=f'mime:{loc}/line:{n}'
                left.append(item(k,f'第 {n} 行'+(' · 未选用或未提取' if k not in blocks else ''),line,k not in blocks or blocks[k]['text']!=line))
        else:left.append(item(loc,'内嵌资源',kind))
    walk(mail,'1')
    for pg in data['pages']:
        for s in pg['segments']:
            right.append(item(s['locator'],f"分段 {pg['page']} · JSON 编号 {s['id']}",s['text']))
    for a in data['attachments']:
        right.append(item(a['mime_part'],'附件 · '+a['status'],a['attachment_name']))
    return layout(source.name,''.join(left),''.join(right),'点击两侧条目联动。HTML 仅显示纯文字，浅橙色可能是未选用的备用正文或差异。'+' '.join(data['warnings']))

def sheet_view(sheet,pg,legacy):
    from openpyxl.utils import get_column_letter
    values={}
    if legacy:
        import xlrd
        for r in range(sheet.nrows):
            for c,cell in enumerate(sheet.row(r)):
                if cell.ctype in (0,6):continue
                v=cell.value
                if cell.ctype==4:v='TRUE' if v else 'FALSE'
                elif cell.ctype==5:v=xlrd.error_text_from_code.get(v,'#ERROR')
                elif cell.ctype==3:
                    try:v=xlrd.xldate_as_datetime(v,sheet.book.datemode).isoformat()
                    except (ValueError,OverflowError):pass
                elif isinstance(v,float) and v.is_integer():v=int(v)
                values[r+1,c+1]=str(v)
        merges=[(a+1,b,c+1,d) for a,b,c,d in sheet.merged_cells]
        title=sheet.name
    else:
        title=sheet.title
        for cell in sheet._cells.values():
            v=cell.value
            if v is not None:
                values[cell.row,cell.column]=str(getattr(v,'text',v))
        merges=[(m.min_row,m.max_row,m.min_col,m.max_col) for m in sheet.merged_cells.ranges]
    blocks={(s['row'],s['column']):s for s in pg['segments']}
    points=set(values)|set(blocks)
    for a,b,c,d in merges:points.update([(a,c),(b,d)])
    rows=sorted({r for r,c in points});cols=sorted({c for r,c in points})
    dense=len(rows)*len(cols)<=60000
    spans={};covered=set()
    if dense:
        for a,b,c,d in merges:
            rr=[r for r in rows if a<=r<=b];cc=[col for col in cols if c<=col<=d]
            spans[a,c]=f' rowspan="{len(rr)}" colspan="{len(cc)}"'
            covered.update((r,col) for r in rr for col in cc if (r,col)!=(a,c))
    left=[];right=[]
    if dense:
        left.append('<table><tr><th></th>'+''.join('<th>'+get_column_letter(c)+'</th>' for c in cols)+'</tr>')
    grouped={}
    for r,c in sorted(points):grouped.setdefault(r,[]).append(c)
    for r in rows:
        if dense:left.append(f'<tr><th>{r}</th>')
        for c in (cols if dense else grouped[r]):
            if (r,c) in covered:continue
            code=get_column_letter(c)+str(r)
            value=values.get((r,c),'')
            missing=(r,c) not in blocks and bool(value.strip())
            if dense:
                left.append(f'<td data-key="{code}" class="{"missing" if missing else ""}"{spans.get((r,c),"")}>{esc(value)}</td>')
            else:left.append(item(code,code,value,missing))
        if dense:left.append('</tr>')
    if dense:left.append('</table>')
    for s in pg['segments']:
        label=f"{s['cell']} · JSON 编号 {s['id']}"
        if s.get('formula'):label+=' · 公式 '+s['formula']
        if s.get('warnings'):label+=' · '+' '.join(s['warnings'])
        right.append(item(s['cell'],label,s['text'],(s['row'],s['column']) not in values))
    note='点击单元格或文本块联动。浅橙色表示位置未匹配。空白行列已压缩，保留原行列号。'
    if not dense:note+='大表按单元格地址列表展示。'
    if pg.get('sheet_visibility'):note+='当前为隐藏工作表。'
    return layout(title,''.join(left),''.join(right),note+'只核对单元格内容，不执行公式，不还原图片和显示格式。')

def render(source,data,page):
    if digest(source)!=data['document_id']:raise ValueError('原文件与识别结果不匹配')
    if source.suffix.lower()=='.eml':return {'mail.html':email_view(source,data)}
    legacy=source.suffix.lower()=='.xls'
    if legacy:
        import xlrd
        book=xlrd.open_workbook(file_contents=source.read_bytes(),formatting_info=True,on_demand=True,ragged_rows=True)
    else:
        import openpyxl
        book=openpyxl.load_workbook(source,keep_links=False,data_only=False)
    try:
        out={}
        for pg in data['pages']:
            n=pg['page']
            if page is not None and n!=page:continue
            sheet=book.sheet_by_name(pg['sheet_name']) if legacy else book[pg['sheet_name']]
            out[f'sheet_{n:04d}.html']=sheet_view(sheet,pg,legacy)
        return out
    finally:
        if legacy:book.release_resources()
        else:book.close()
