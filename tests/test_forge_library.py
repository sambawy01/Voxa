import base64, hashlib, sqlite3, unittest
import forge_library as lib

class Transfers(unittest.TestCase):
    def test_private_sync(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        payload=b"RIFF0000WAVE"+bytes(lib.CHUNK)
        digest=hashlib.sha256(payload).hexdigest()
        def transfer(user,action,**fields):
            return lib.transfer(db,user,dict(action=action,id=digest,**fields))
        self.assertFalse(transfer("a","put",index=0,audio=base64.b64encode(payload[:lib.CHUNK]).decode())["saved"])
        self.assertEqual(transfer("a","list")["tracks"],[])
        last=dict(index=1,last=True,title="Original",audio=base64.b64encode(payload[lib.CHUNK:]).decode())
        self.assertTrue(transfer("a","put",**last)["saved"])
        self.assertTrue(transfer("a","put",**last)["saved"])
        self.assertEqual(len(transfer("a","list")["tracks"]),1)
        self.assertEqual(transfer("b","list")["tracks"],[])
        with self.assertRaises(ValueError):transfer("b","get",index=0)
        out=b"".join(base64.b64decode(transfer("a","get",index=i)["audio"]) for i in (0,1))
        self.assertEqual(payload,out)
        with self.assertRaises(ValueError):transfer("b","put",**last)
