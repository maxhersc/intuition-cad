from pk import *; import lab, tempfile, numpy as np, time, resource, sys
w=tempfile.mkdtemp(dir=".")
m=fem.parse_msh2(lab.gmsh("Box(1)={-20,-20,0,40,40,20};Box(2)={0,-5,20,100,10,10};\nMesh.MeshSizeMax=4;Mesh.MeshSizeMin=1;",w)); X=m.nodes
reg=lambda r:{n for e,t in zip(m.regions,m.tets) if e==r for n in t}
R={r:reg(r) for r in (1,2)}
tr=lambda r,z:[t for t in m.tris if all(abs(X[n][2]-z)<1e-6 and n in R[r] for n in t)]
p=(20,0,20); A,B_=tr(2,20),tr(1,20); print(len(A),len(B_),len(m.tets))
fx={i for i in range(len(X)) if abs(X[i][2])<1e-6}; tip=[i for i in range(len(X)) if X[i][0]>100-1e-6]
for n in (40,90,150):
    fj.MAX_NODES=n
    t=fj.make_tie("j",fj.side(A,X,p),fj.side(B_,X,p),p,(0,1,0),["tied"]*6)
    b=fem.Boundary(fixed=fx,forces={i:(0,0,-100/len(tip)) for i in tip},ties=[t])
    r0=resource.getrusage(resource.RUSAGE_CHILDREN); t0=time.time(); f=fem.solve(m,b,fem.Material(2e5,.3),w,100); r1=resource.getrusage(resource.RUSAGE_CHILDREN)
    print(n,len(t.moving.nodes),len(t.fixed.nodes),"wall",round(time.time()-t0,2),"cpu",round(r1.ru_utime-r0.ru_utime,2),f.reaction[2],f.joint_loads[0][4])
