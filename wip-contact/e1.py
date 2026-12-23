from lab import *
# bar y? two boxes with a 1 mm gap at x=50..51, tie the two end faces by equations; free about z
w=tempfile.mkdtemp(dir=".")
t=gmsh("Box(1)={0,0,0,50,10,10};Box(2)={51,0,0,49,10,10};\nMesh.MeshSizeMax=4;Mesh.MeshSizeMin=2;",w)
m=fem.parse_msh2(t); X=np.array(m.nodes)
print(len(m.nodes),set(m.regions))
def tris(x): return [tr for tr in m.tris if all(abs(X[n][0]-x)<1e-6 for n in tr)]
p=np.array([50.5,5,5])
def rows(tr):
    W={}  # node->weight,
    for t6 in tr:
        for N,a in fem.tri_weights(t6,m.nodes):
            pt=sum(N[i]*X[n] for i,n in enumerate(t6))
            for i,n in enumerate(t6):
                v=W.setdefault(n,np.zeros(4)); v[0]+=N[i]*a; v[1:]+=N[i]*a*(pt-p)
    A=sum(v[0] for v in W.values()); 
    ns=sorted(W); D=np.zeros((6,3*len(ns)))
    for k,n in enumerate(ns):
        a,r=W[n][0],W[n][1:]
        D[0:3,3*k:3*k+3]=a*np.eye(3)
        # r x u
        D[3:6,3*k:3*k+3]=np.array([[0,-r[2],r[1]],[r[2],0,-r[0]],[-r[1],r[0],0]])
    # relation: D u = M [U,theta] for rigid motion
    G=np.zeros((3*len(ns),6))
    for k,n in enumerate(ns):
        q=X[n]-p; G[3*k:3*k+3,:3]=np.eye(3)
        G[3*k:3*k+3,3:]=np.array([[0,q[2],-q[1]],[-q[2],0,q[0]],[q[1],-q[0],0]])
    return ns,np.linalg.solve(D@G,D)
na,Ra=rows(tris(50)); nb,Rb=rows(tris(51))
def deck(proc,state,modes=8,load=(0,-10,0),fixboth=True):
    n=len(m.nodes)
    cols=[(k,d) for k in na for d in (1,2,3)]+[(k,d) for k in nb for d in (1,2,3)]
    M=np.hstack([-Ra,Rb]);  # moving minus fixed
    keep=[c for c in range(6) if state[c]!="free"]
    aux=[(n+1+c) for c in keep]
    M=np.hstack([M[keep],-np.eye(len(keep))])
    piv=[]
    for r in range(len(keep)):
        c=int(np.argmax(abs(M[r,:len(cols)]))); piv.append(c)
        M[r]/=M[r,c]
        for q in range(len(keep)):
            if q!=r: M[q]-=M[q,c]*M[r]
    b=fem.Boundary(fixed={i for i in range(n) if X[i][0]<1e-6 or (fixboth and X[i][0]>100-1e-6)})
    if proc!="frequency":
        tip=[i for i in range(n) if abs(X[i][0]-51)<1e-6]
        for i in tip: b.forces[i]=tuple(c/len(tip) for c in load)
    d=fem.write_inp(m,b,fem.Material(200000,.3,7.85e-9),proc,modes)
    L=["*NODE, NSET=NJOINT"]+[f"{a}, {p[0]}, {p[1]}, {p[2]}" for a in aux]
    allc=[(k+1,dd) for k,dd in cols]+[(a,1) for a in aux]
    for r in range(len(keep)):
        idx=[piv[r]]+[c for c in np.flatnonzero(abs(M[r])>1e-13) if c!=piv[r]]
        L+=["*EQUATION",str(len(idx))]
        L+=[", ".join(f"{allc[c][0]}, {allc[c][1]}, {M[r,c]:.12g}" for c in idx[i:i+4]) for i in range(0,len(idx),4)]
    sp=[(a,state[c]) for a,c in zip(aux,keep) if state[c]!="tied"]
    tied=[a for a,c in zip(aux,keep) if state[c]=="tied"]
    L+=["*BOUNDARY"]+[f"{a}, 1, 1" for a in tied]+[f"{a}, 2, 3" for a in aux]
    for a,k in sp:
        L+=[f"*ELEMENT, TYPE=SPRING1, ELSET=SP{a}",f"{len(m.tets)+a}, {a}",f"*SPRING, ELSET=SP{a}","1",f"{k}"]
    d=d.replace("*STEP","\n".join(L)+"\n*STEP",1)
    if proc=="static": d=d.replace("*END STEP","*NODE PRINT, NSET=NJOINT\nRF, U\n*END STEP")
    return d
if __name__=="__main__":
    for nm,st in (("tied",["tied"]*6),("hinge z",["tied"]*5+["free"]),("spring z",["tied"]*5+[5e6])):
        for pr in ("static","frequency","buckle"):
            r,s=ccx(deck(pr,st,load=(-1000,0,0) if pr=="buckle" else (0,-10,0)),w)
            dat=open(w+"/job.dat").read()
            print("=====",nm,pr,r.returncode,round(s,2),[l for l in r.stdout.splitlines() if "ERROR" in l or "WARN" in l][:4]); print(dat[:1100] if pr=="static" else "\n".join(dat.splitlines()[5:14]))
            if pr=="static":
                u,_=fem.parse_frd(open(w+"/job.frd").read(),len(m.nodes)); print("uy",[round(u[i][1],6) for i in range(len(X)) if abs(X[i][0]-50)<1e-6][:3], [round(u[i][1],6) for i in range(len(X)) if abs(X[i][0]-51)<1e-6][:3])
