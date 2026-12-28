import os,tempfile,unittest
from fastapi.testclient import TestClient
import backend as b
from clip import norm,find
from scan import next_scan,datetime,TZ

class Checks(unittest.TestCase):
    def test_schedule(self):
        for hour,minute,expected in [(0,0,'00:05'),(1,59,'02:00'),(2,0,'02:10'),(4,0,'04:15'),(6,0,'06:30'),(12,0,'13:00'),(23,55,'00:00')]:
            self.assertEqual(next_scan(datetime(2026,12,28,hour,minute,tzinfo=TZ)).strftime('%H:%M'),expected)
    def test_variants(self):
        self.assertEqual(norm('إلهيئـة_العامّه'),norm('الهيئة العامة'))
        self.assertTrue(list(find([[0]*4+[s] for s in ['Food','security,']],'food security')))
    def test_rss(self):
        with tempfile.TemporaryDirectory() as d:
            os.environ['PULSE_DB']=d+'/test.db'
            blob=b'<rss><channel><item><title>TEST ONLY</title><link>https://kuwaittimes.com/test</link><pubDate>Sun, 27 Dec 2026 12:29:00 +0300</pubDate></item></channel></rss>'
            for _ in range(2):b.ingest(0,blob)
            client=TestClient(b.app)
            self.assertEqual(len(client.get('/api/news').json()['articles']),1)
            self.assertEqual(client.get('/desk/').status_code,200)
            self.assertEqual(client.get('/api/editions').json(),[])
            with self.assertRaises(ValueError):b.parse(1,blob)
            with self.assertRaises(ValueError):b.parse(0,b'<rss/>')
            del os.environ['PULSE_DB']
if __name__=='__main__':unittest.main()
