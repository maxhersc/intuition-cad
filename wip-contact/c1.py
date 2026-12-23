from c import *
# two blocks stacked: bottom fixed, top pushed 1000 N (10 MPa) ; E 200000
w,m,X=model("Box(1)={0,0,0,10,10,5};Box(2)={0,0,5,10,10,5};\nMesh.MeshSizeMax=2.5;Mesh.MeshSizeMin=1;")
S=tri_where(m,X,lambda p:abs(p[2]-5)<1e-6,2); M=tri_where(m,X,lambda p:abs(p[2]-5)<1e-6,1); top=tri_where(m,X,lambda p:abs(p[2]-10)<1e-6)
print(len(m.tets),len(S),len(M))
fx={i for i in range(len(X)) if X[i][2]<1e-6}
def loads(t):
    f={}
    for q in top: fem.add_forces(f,fem.consistent_nodal_forces(m.tris[q],m.nodes,t))
    return f
corner=[i for i in range(len(X)) if abs(X[i][2]-10)<1e-6]
b=fem.Boundary(fixed=fx,forces=loads((0,0,-10.)),held={i:{1,2} for i in corner})
E_=2e5
want=-10*10/E_
for typ,k in (("SURFACE TO SURFACE",50),("SURFACE TO SURFACE",5),("NODE TO SURFACE",50),("MORTAR",0),("LINMORTAR",0),("PGLINMORTAR",0)):
    r=run(w,m,b,fem.Material(E_,0.0),[(S,M)],K=k*E_,typ=typ,limit=60)
    if "err" in r: print(typ,k,r["err"],r.get("s")); continue
    uz=np.mean([r["u"][i][2] for i in corner]); c=r.get("c",{}); p=[v[3] for v in c.values()]
    ph=[r["s6"][i][2] for i in {n for t in S for n in m.tris[t]}]
    print(typ,k,"s",r["s"],"uz/want",uz/want,"react",r["tot"],"p",(min(p),max(p)) if p else None,"szz",min(ph),max(ph)); 
print(r.get("cf")); print(r["dat"][:1500] if "dat" in r else "")
