from result_json import loads_result
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import ThreadingHTTPServer
from local_test_server import App, handler_for
from test_gerber_extract import GERBER, DRILL

class HTTPTests(unittest.TestCase):
    def test_local_auth_zip_and_download(self):
        with tempfile.TemporaryDirectory() as temp:
            app=App(Path(temp)/'data')
            server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(app))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def request(method,path,body=None,auth=True,extra=None):
                conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=15)
                headers={'X-Local-Token':app.token} if auth else {}
                headers.update(extra or {})
                if isinstance(body,dict): body=json.dumps(body)
                conn.request(method,path,body,headers)
                result=conn.getresponse();code=result.status;data=result.read();conn.close()
                return code,data
            try:
                self.assertEqual(request('GET','/')[0],200)
                self.assertEqual(request('GET','/app.js')[0],200)
                self.assertEqual(request('POST','/api/create',{},False)[0],400)
                self.assertEqual(request('GET','/',extra={'Host':'attacker.example'})[0],400)
                code,data=request('POST','/api/create',{'mode':'native','dpi':300,'device':'cpu','model_root':''})
                self.assertEqual(code,200);key=json.loads(data)['id']
                buf=io.BytesIO()
                with zipfile.ZipFile(buf,'w') as z:
                    z.writestr('sample/top.gbr',GERBER)
                    z.writestr('sample/holes.drl',DRILL)
                self.assertEqual(request('POST',f'/api/upload?id={key}&name=synthetic.zip',buf.getvalue())[0],200)
                self.assertEqual(request('POST','/api/start',{'id':key})[0],200)
                for _ in range(100):
                    result=json.loads(request('GET','/api/status?id='+key)[1])
                    if result['status'] not in {'排队中','处理中'}:break
                    time.sleep(.1)
                self.assertEqual(result['status'],'完成',result)
                self.assertEqual(len(result['results']),2)
                raw_download=json.loads(request('GET',f'/api/download?id={key}&index=0')[1])
                self.assertEqual(raw_download['字段语言'],'中文')
                self.assertNotIn('files',raw_download)
                downloaded=loads_result(json.dumps(raw_download))
                self.assertEqual(downloaded['schema_version'],'gerber-extraction-0.1')
                exported=json.loads(request('POST','/api/export',{'id':key})[1])
                self.assertTrue(exported['ok'])
                code,blob=request('GET',exported['url'])
                self.assertEqual(code,200)
                with zipfile.ZipFile(io.BytesIO(blob)) as z:
                    manifest=loads_result(z.read('manifest.json'))
                    self.assertEqual(len(manifest['entries']),2)
                    self.assertTrue(all(e['export_status']=='exported' for e in manifest['entries']))
                    self.assertIn('gerber/top.gbr/top.gbr.json',z.namelist())
                    self.assertFalse(any(n.endswith('.log') for n in z.namelist()))
                self.assertEqual(request('GET',exported['url'],auth=False)[0],400)
                # Retest on same content/config replaces the managed CAM result directory.
                code,data=request('POST','/api/create',{'mode':'native','dpi':300,'device':'cpu','model_root':'','overwrite':True})
                key2=json.loads(data)['id']
                request('POST',f'/api/upload?id={key2}&name=renamed.zip',buf.getvalue())
                request('POST','/api/start',{'id':key2})
                for _ in range(100):
                    next_result=json.loads(request('GET','/api/status?id='+key2)[1])
                    if next_result['status'] not in {'排队中','处理中'}:break
                    time.sleep(.1)
                self.assertEqual(next_result['status'],'完成',next_result)
                self.assertTrue(all(r['status']=='完成（已覆盖上次结果）' for r in next_result['results']))
                self.assertEqual(next_result['results'][0]['path'],result['results'][0]['path'])
            finally:
                server.shutdown();server.server_close();app.queue.shutdown(wait=True)

if __name__=='__main__':unittest.main()
