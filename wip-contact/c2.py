from c import *
E_=2e5
def push(m,X,sel,t):
    f={}
    for q in sel: fem.add_forces(f,fem.consistent_nodal_forces(m.tris[q],m.nodes,t))
    return f
# different-size, non matching blocks: friction stick & slip; separation
w,m,X=model("Box(1)={0,0,0,30,20,5};Box(2)={8,5,5,10,10,5};\nMesh.MeshSizeMax=2.5;Mesh.MeshSizeMin=1;")
reg=lambda r:(lambda t:0)
S=tri_where(m,X,lambda p:abs(p[2]-5)<1e-6,2); M=tri_where(m,X,lambda p:abs(p[2]-5)<1e-6,1); top=tri_where(m,X,lambda p:abs(p[2]-10)<1e-6)
print(len(m.tets),len(S),len(M))
fx={i for i in range(len(X)) if X[i][2]<1e-6}; corner=[i for i in range(len(X)) if abs(X[i][2]-10)<1e-6]
def case(name,t,mu=0,held=(),grav=None,**k):
    b=fem.Boundary(fixed=fx,forces=push(m,X,top,t),held={i:set(held) for i in corner} if held else {})
    r=run(w,m,b,fem.Material(E_,0.3),[(S,M)],mu=mu,typ="MORTAR",limit=60,stick=k.pop("stick",E_*10),**k)
    if "err" in r: print(name,r["err"],r.get("s"),[l for l in r.get("log","").splitlines() if "onverg" in l or "diverg" in l][-2:]); return
    u=np.mean([r["u"][i] for i in corner],axis=0); p=[v[3] for v in r["c"].values()]; tt=[math.hypot(v[4],v[5]) for v in r["c"].values()]
    print(name,"s",r["s"],"u",u.round(6),"tot",np.round(r["tot"][-2:],3).tolist(),"p",round(min(p),2),round(max(p),2),"tau",round(max(tt),3))
case("push only, lateral held",(0,0,-10.),held=(1,2))
case("friction .3, tangential .2 of N (stick)",(2.,0,-10.),mu=.3)
case("friction .3, tangential .29",(2.9,0,-10.),mu=.3)
case("friction .3, tangential .4 (slides)",(4.,0,-10.),mu=.3)
case("frictionless tangential held y",(0.5,0,-10.),held=(2,))
case("pull",(0,0,10.),held=(1,2))
case("friction no lateral supports, straight push",(0,0,-10.),mu=.3)
