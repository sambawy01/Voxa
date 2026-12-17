"""Private original-audio transfer. Never accept provider tokens, arbitrary URLs or local paths."""
import base64
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from urllib.parse import urlsplit

CHUNK = 3 * 1024**2
LIMIT = 100 * 1024**2


def transfer(db, user, body):
    db.execute("""CREATE TABLE IF NOT EXISTS originals(
        owner TEXT, digest TEXT, title TEXT, mime TEXT, data BLOB, PRIMARY KEY(owner,digest))""")
    db.execute("""CREATE TABLE IF NOT EXISTS parts(
        owner TEXT, digest TEXT, idx INTEGER, data BLOB, at REAL, PRIMARY KEY(owner,digest,idx))""")
    db.execute("DELETE FROM parts WHERE at < ?", (time.time()-86400,))
    action = body.get("action")
    if action == "list":
        rows = db.execute("SELECT digest,title,mime,length(data) FROM originals WHERE owner=? ORDER BY rowid DESC", (user,))
        return {"tracks":[dict(id=i,title=t,mime=m,size=n) for i,t,m,n in rows]}
    digest = body.get("id")
    if not isinstance(digest,str) or not re.fullmatch("[a-f0-9]{64}",digest):
        raise ValueError("Invalid content hash")
    idx = body.get("index")
    if type(idx) is not int or not 0 <= idx <= LIMIT//CHUNK:
        raise ValueError("Invalid block")
    if action == "get":
        row = db.execute("SELECT substr(data,?,?) FROM originals WHERE owner=? AND digest=?",
                         (idx*CHUNK+1,CHUNK,user,digest)).fetchone()
        if not row or not row[0]:
            raise ValueError("Unavailable recording")
        return {"audio": base64.b64encode(row[0]).decode()}
    if action != "put" or not isinstance(body.get("audio"),str):
        raise ValueError("Unknown action")
    data=base64.b64decode(body["audio"],validate=True)
    if not data or len(data)>CHUNK or (not body.get("last") and len(data)!=CHUNK) or idx*CHUNK+len(data)>LIMIT:
        raise ValueError("Invalid audio size")
    if db.execute("SELECT 1 FROM originals WHERE owner=? AND digest=?",(user,digest)).fetchone():
        return {"saved":True}
    used=sum(db.execute("SELECT coalesce(sum(length(data)),0) FROM "+table+" WHERE owner=?",(user,)).fetchone()[0]
             for table in ("parts","originals"))
    if used+len(data)>int(os.getenv("FORGE_LIBRARY_BYTES","268435456")):
        raise ValueError("Account library full")
    db.execute("INSERT OR REPLACE INTO parts VALUES(?,?,?,?,?)",(user,digest,idx,data,time.time()))
    if not body.get("last"):
        return {"saved":False}
    raw=b"".join(row[0] for row in db.execute("SELECT data FROM parts WHERE owner=? AND digest=? ORDER BY idx",(user,digest)))
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("Incomplete transfer")
    if raw[:4]==b"RIFF" and raw[8:12]==b"WAVE":
        mime="audio/wav"
    elif raw[:3]==b"ID3" or (len(raw)>2 and raw[0]==255 and raw[1]&224==224):
        mime="audio/mpeg"
    else:
        raise ValueError("Sync requires WAV or MP3")
    title=re.sub(r'[<>\x00-\x1f]', '', str(body.get('title','')))[:100].strip() or 'Untitled'
    db.execute("INSERT INTO originals VALUES(?,?,?,?,?)",(user,digest,title,mime,raw))
    db.execute("DELETE FROM parts WHERE owner=? AND digest=?",(user,digest))
    return {"saved":True}


def serve(h,folder):
    def reply(code,data):
        return h._send(code,data,extra={"Cache-Control":"private, no-store"})
    user=h._identity().user
    if not user:
        return reply(401,{"error":"Sign in to Voxa to sync."})
    origin=urlsplit(h.headers.get("Origin",""))
    if (origin.netloc!=h.headers.get("Host") or origin.scheme!="https" and origin.hostname not in ("localhost","127.0.0.1")
            or h.headers.get_content_type()!="application/json"):
        return reply(403,{"error":"Same-origin request required."})
    body=h._small_json(5*1024**2)
    try:
        with closing(sqlite3.connect(os.path.join(folder,"forge-library.sqlite"))) as db, db:
            result=transfer(db,str(user),body)
        return reply(200,result)
    except ValueError as exc:
        return reply(400,{"error":str(exc)})
