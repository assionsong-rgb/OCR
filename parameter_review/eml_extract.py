"""Offline RFC822/MIME mail extraction; never render HTML or open attachments."""
import argparse
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
import hashlib
from pathlib import Path
import re
import sys
from result_json import dumps_result


class TextHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in {'script','style','head'}:self.hidden+=1
        if not self.hidden and tag in {'br','p','div','tr','li','h1','h2','h3'}:self.output.append('\n')
        if not self.hidden and tag in {'td','th'}:self.output.append('\t')
    def handle_endtag(self,tag):
        if tag in {'script','style','head'} and self.hidden:self.hidden-=1
        if not self.hidden and tag in {'p','div','tr','li'}:self.output.append('\n')
    def handle_data(self,data):
        if not self.hidden:self.output.append(data)
    def text(self):
        return '\n'.join(line.strip() for line in ''.join(self.output).splitlines() if line.strip())


def extract_eml(source, output):
    source,output=Path(source),Path(output)
    if source.stat().st_size>64*1024*1024:raise ValueError('邮件超过64MiB')
    raw=source.read_bytes();document_id=hashlib.sha256(raw).hexdigest()
    mail=BytesParser(policy=policy.default).parsebytes(raw)
    if not any(mail.get(h) for h in ('From','To','Subject','Date','Message-ID','MIME-Version')):
        raise ValueError('不是可识别的邮件文件')
    warnings=[];attachments=[];pages=[];part_count=0
    def decode(part):
        data=part.get_payload(decode=True)
        if data is None:return str(part.get_payload())
        charset=part.get_content_charset()
        candidates=[charset] if charset else []
        candidates+=['utf-8','gb18030','big5']
        for encoding in dict.fromkeys(candidates):
            try:
                result=data.decode(encoding)
                if encoding!=charset and not (charset is None and encoding=='utf-8'):
                    warnings.append('正文使用备用编码解码，请核对中文及特殊符号')
                return result
            except (LookupError,UnicodeError):pass
        warnings.append('正文存在无法解码的字节，已用替换字符标记')
        return data.decode('utf-8',errors='replace')
    def walk(part,locator='1',depth=0):
        nonlocal part_count
        part_count+=1
        if part_count>2000 or depth>30:raise ValueError('邮件嵌套或分段数量超出限制')
        warnings.extend('邮件格式缺陷：'+type(d).__name__ for d in part.defects)
        content_type=part.get_content_type()
        if part.get_content_disposition()=='attachment' or part.get_filename() or content_type=='message/rfc822':
            payload=part.get_payload(decode=True)
            attachments.append({'attachment_name':part.get_filename() or '未命名附件',
                'content_type':content_type,'mime_part':locator,'byte_count':len(payload) if payload is not None else None,
                'status':'未解析附件内容'})
            return
        if part.is_multipart():
            children=list(part.iter_parts())
            if part.get_content_subtype()=='alternative':
                # Alternative bodies express the same message; choose one to avoid duplication.
                preferred=next((i for i,p in enumerate(children) if p.get_content_type()=='text/plain' and not p.get_filename()),None)
                if preferred is None:preferred=next((i for i,p in enumerate(children) if p.get_content_type()=='text/html' and not p.get_filename()),0)
                warnings.append('多种正文版本只提取优先文本版本，未合并重复正文')
                walk(children[preferred],locator+'.'+str(preferred+1),depth+1)
            else:
                for i,child in enumerate(children):walk(child,locator+'.'+str(i+1),depth+1)
            return
        if content_type not in {'text/plain','text/html'}:
            attachments.append({'attachment_name':'内嵌资源','content_type':content_type,'mime_part':locator,
                'byte_count':None,'status':'未解析附件内容'})
            return
        text=decode(part)
        if content_type=='text/html':
            parser=TextHTML();parser.feed(text);parser.close();text=parser.text()
        segments=[{'id':i,'text':line,'confidence':None,'bbox':None,'locator':'mime:'+locator+'/line:'+str(i+1)}
                  for i,line in enumerate(text.splitlines()) if line.strip()]
        if segments:
            pages.append({'page':len(pages)+1,'method':'native','coordinate_system':'mail_text_lines',
                          'mime_part':locator,'content_type':content_type,'segments':segments})
    walk(mail)
    if attachments:warnings.append('存在附件或内嵌图片，本结果不包含其文字；请在本地另行提交附件进行识别')
    if not pages:warnings.append('未提取到邮件正文，请核对附件、加密内容或邮件格式')
    metadata={key:[str(v) for v in mail.get_all(header,[])] for key,header in [
        ('subject','Subject'),('sender','From'),('recipients','To'),('cc','Cc'),('mail_date','Date'),('message_id','Message-ID')]}
    result={'schema_version':'eml-extraction-0.1','document_id':document_id,'status':'needs_review',
        'mail_headers':metadata,'pages':pages,'attachments':attachments,'warnings':list(dict.fromkeys(warnings)),
        'parameter_candidates':[], 'limitations':['邮件页码表示正文分段，不是打印分页；边界框为空',
            '未加载远程图片、链接或脚本，HTML转纯文本可能丢失版式',
            '未打开、解压或识别附件及内嵌图片；未解密邮件',
            '邮件头是源文件声明信息，未验证发件人身份；历史引用正文未自动分离']}
    output.mkdir(parents=True,exist_ok=False)
    (output/'extraction.json').write_text(dumps_result(result),encoding='utf-8')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    for arg in ('mode','dpi','device','model-root'):parser.add_argument('--'+arg)
    args=parser.parse_args()
    def audit(event,args):
        if event in {'socket.connect','socket.getaddrinfo','socket.sendto','socket.sendmsg'}:
            raise RuntimeError('Network disabled')
    sys.addaudithook(audit)
    try:
        result=extract_eml(args.input,args.output)
    except Exception as exc:
        print('EML extraction failed:',type(exc).__name__,file=sys.stderr);return 1
    print('Completed:',len(result['pages']),'body parts;',len(result['attachments']),'unprocessed attachments')
    return 0


if __name__=='__main__':raise SystemExit(main())
