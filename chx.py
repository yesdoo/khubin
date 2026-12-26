import glob,os,re
for root in glob.glob(r"C:\Windows\SystemApps\Microsoft.Windows.AppRep*"):
    for d,_,fs in os.walk(root):
        for f in fs:
            p=os.path.join(d,f); print("FILE",p,os.path.getsize(p))
P=[p for r in (r"C:\Windows\SystemApps\Microsoft.Windows.AppRep*",r"C:\Windows\SystemResources\*AppRep*",r"C:\Windows\SystemResources\*mart*creen*") for d in glob.glob(r) for a,_,fs in os.walk(d) for p in (os.path.join(a,f) for f in fs) if p.lower().endswith(".pri")]
for p in P:
    b=open(p,"rb").read(); print("PRI",p,len(b))
    for enc,rx in (("utf-16-le",re.compile(rb"(?:[\x20-\x7e]\x00|[\x01-\x5b]\x0e|\x26\x20|[\x18-\x1d]\x20){4,}")),("utf-8",re.compile(rb"(?:[\x20-\x7e]|\xe0[\xb8\xb9][\x80-\xbf]){6,}"))):
        for m in rx.findall(b): print("STR",enc,m.decode(enc,"replace")[:200])
