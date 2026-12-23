"""Read text DAT without OCR; reject binary containers and route CAM elsewhere."""
import argparse
import hashlib
from pathlib import Path
import sys
from result_json import dumps_result


def decode_text(raw):
    if not raw:raise ValueError('DAT 文件为空')
    if raw.startswith((b'\x78\x9f\x3e\x22',b'PK\x03\x04',b'%PDF-',b'\x89PNG',b'\xff\xd8\xff',b'\xd0\xcf\x11\xe0')):
        raise ValueError('DAT 是封装或二进制文件，不是文本；需要确认实际格式')
    if raw.startswith((b'\xff\xfe\x00\x00',b'\x00\x00\xfe\xff')):
        encodings=['utf-32']
    elif raw.startswith((b'\xff\xfe',b'\xfe\xff')):
        encodings=['utf-16']
    elif raw.startswith(b'\xef\xbb\xbf'):
        encodings=['utf-8-sig']
    else:
        encodings=['utf-8','gb18030','big5']
    for encoding in encodings:
        try:text=raw.decode(encoding,errors='strict')
        except (UnicodeError,LookupError):continue
        if any((ord(c)<32 and c not in '\t\r\n\f') or (127<=ord(c)<160) for c in text):continue
        if not text.strip():raise ValueError('DAT 没有可见文字')
        return text,encoding
    raise ValueError('DAT 不是已支持的文本编码，或包含二进制控制字节')


def extract_dat(source,output):
    source,output=Path(source),Path(output)
    if source.stat().st_size>64*1024*1024:raise ValueError('DAT 超过64MiB')
    raw=source.read_bytes()
    from gerber_extract import detect
    if detect(raw[:65536],source.name) in {'gerber','excellon'}:
        raise ValueError('DAT 包含图形或钻孔指令，请用网页自动分流或 Gerber 提取入口')
    text,encoding=decode_text(raw)
    segments=[]
    for line_number,line in enumerate(text.splitlines(),1):
        if line.strip():
            segments.append({'id':len(segments),'line_number':line_number,'text':line,
                'confidence':None,'bbox':None,'locator':'line:'+str(line_number)})
    warnings=['直接读取文本，未执行OCR；未推断字段含义或单位',
              '未按空格、制表符拆分表格，原文间隔保留在文字字段中']
    if encoding in {'gb18030','big5'}:warnings.append('编码由程序推测，请用记事本核对中文、数字及特殊符号')
    result={'schema_version':'dat-text-extraction-0.1','document_id':hashlib.sha256(raw).hexdigest(),
        'status':'needs_review','text_encoding':encoding,'pages':[{'page':1,'method':'native',
        'coordinate_system':'text_file_lines','segments':segments}], 'warnings':warnings,
        'parameter_candidates':[],'limitations':['页码为逻辑分组，不是打印分页；边界框与置信度为空',
        '仅支持文本DAT，不自动解包winmail.dat、压缩包或专有二进制格式']}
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
        if event in {'socket.connect','socket.getaddrinfo','socket.sendto','socket.sendmsg'}:raise RuntimeError('Network disabled')
    sys.addaudithook(audit)
    try:result=extract_dat(args.input,args.output)
    except Exception as exc:
        print('DAT extraction failed:',str(exc),file=sys.stderr);return 1
    print('Completed:',len(result['pages'][0]['segments']),'text lines')
    return 0


if __name__=='__main__':raise SystemExit(main())
