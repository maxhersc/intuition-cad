from pk import *; import lab, tempfile, time, math, re, shutil, numpy as np
SW=((1,2,3),(1,4,2),(2,4,3),(3,4,1))
def model(geo, opts="", work=None):
    w=work or tempfile.mkdtemp(dir="."); m=fem.parse_msh2(lab.gmsh(geo,w,opts=opts)); return w,m,np.array(m.nodes)
def facesof(m,tris):
    ef=fem.element_faces(m,tris); return [x for t in tris for x in ef[t]]
def tri_where(m,X,f,region=None):
    own=None
    out=[t for t,tr in enumerate(m.tris) if all(f(X[n]) for n in tr[:3])]
    if region is not None:
        ef=fem.element_faces(m,out); out=[t for t in out if any(m.regions[e]==region for e,_ in ef[t])]
    return out
def run(w,m,b,mat,pairs,mu=0,K=None,stick=None,typ="SURFACE TO SURFACE",behav="LINEAR",limit=300,static="0.25, 1.",extra="",etype=None,nl="",adjust=None,small=False,pre=""):
    n=len(m.nodes); d=fem.write_inp(m,b,mat); L=[]
    if etype: d=d.replace("TYPE=C3D10","TYPE="+etype)
    for i,(s,ms) in enumerate(pairs):
        for nm,fs in (("S",s),("M",ms)):
            L+=[f"*SURFACE, NAME={nm}{i}, TYPE=ELEMENT"]+[f"{e+1}, S{f}" for e,f in facesof(m,fs)]
    L+=["*SURFACE INTERACTION, NAME=SI"]
    if "MORTAR" in typ: L+=["*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=HARD"]
    elif behav=="HARD": L+=["*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=HARD"]
    else: L+=["*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR",f"{K:.8E}"]
    if mu: L+=["*FRICTION",f"{mu}, {stick:.8E}"]
    for i in range(len(pairs)):
        L+=[f"*CONTACT PAIR, INTERACTION=SI, TYPE={typ}"+(f", ADJUST={adjust}" if adjust is not None else ""),f"S{i}, M{i}"]
    d=d.replace("*STEP\n*STATIC","\n".join(L)+"\n"+pre+f"*STEP{nl}\n*STATIC\n{static}",1)
    d=d.replace("*END STEP","*CONTACT FILE\nCDIS, CSTR\n"+"".join(f"*CONTACT PRINT, SLAVE=S{i}, MASTER=M{i}\nCF\n" for i in range(len(pairs)))+extra+"*END STEP")
    t=time.time()
    try: r,s=lab.ccx(d,w,limit)
    except Exception as e: return {"err":"timeout"}
    out={"rc":r.returncode,"s":round(time.time()-t,1),"log":r.stdout}
    if r.returncode: out["err"]=[l.strip() for l in r.stdout.splitlines() if "ERROR" in l or "error" in l][-4:]; return out
    frd=open(w+"/job.frd").read().split("    1PSTEP")
    try: out["u"],out["s6"]=fem.parse_frd([x for x in frd if " DISP " in x][-1]+"\n"+[x for x in frd if " STRESS " in x][-1],n)
    except Exception as e: out["err"]=str(e); return out
    c=[x for x in frd if "CONTACT" in x]
    if c: out["c"]=fem._frd_block(c[-1].splitlines(),"CONTACT",6)
    dat=open(w+"/job.dat").read(); out["dat"]=dat
    tot=[tuple(float(x) for x in t.groups()) for t in fem._TOTAL.finditer(dat)]; out["tot"]=tot
    out["cf"]=re.findall(r"statistics for slave.*?\n(?:.*\n){1,12}",dat)[-len(pairs):]
    return out
