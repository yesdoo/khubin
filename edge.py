import glob,struct,sys,collections
import brotli
def pak(p):
    b=open(p,"rb").read(); v=struct.unpack_from("<I",b)[0]; enc,n,al=struct.unpack_from("<BxxxHH",b,4); print(p[-30:],"v",v,"enc",enc,"n",n,"al",al,b[:40].hex())
    e=[struct.unpack_from("<HI",b,12+6*i) for i in range(n+1)]; out={}; bad=0
    for i in range(n):
        d=b[e[i][1]:e[i+1][1]]
        if d[:2]==b"\x1e\x9b":
            try: d=brotli.decompress(d[8:])
            except Exception: bad+=1; continue
        for c in ("utf-8","utf-16-le"):
            try: out[e[i][0]]=d.decode(c); break
            except UnicodeDecodeError: pass
    print(len(out),"bad",bad,list(out.items())[:4]); return out
for d in glob.glob(r"C:\Program Files (x86)\Microsoft\Edge\Application\*\Locales"):
    en,th=pak(d+r"\en-US.pak"),pak(d+r"\th.pak")
    for i,t in en.items():
        l=t.lower().replace("&","").strip()
        if "commonly downloaded" in l or "make sure you trust" in l or (len(l)<40 and ("keep" in l or "show more" in l or "more actions" in l)): print("EDGE",i,repr(t),repr(th.get(i)))
