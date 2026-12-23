from pk import *; import lab, tempfile, time, numpy as np
fem.SIGN=1.0
w=tempfile.mkdtemp(dir=".")
m=fem.parse_msh2(lab.gmsh("Box(1)={0,0,0,50,10,10};Box(2)={51,0,0,49,10,10};\nMesh.MeshSizeMax=4;Mesh.MeshSizeMin=2;",w)); X=m.nodes
tr=lambda x:[t for t in m.tris if all(abs(X[n][0]-x)<1e-6 for n in t)]
p=(50.5,5,5)
mk=lambda st: fj.make_tie("j",fj.side(tr(51),X,p),fj.side(tr(50),X,p),p,(0,0,1),st)
tip=[i for i in range(len(X)) if X[i][0]>100-1e-6]; fx={i for i in range(len(X)) if X[i][0]<1e-6}
for st in (["tied"]*6,["tied"]*5+[5e5]):
    t=mk(st); b=fem.Boundary(fixed=fx,forces={i:(0,-10/len(tip),3/len(tip)) for i in tip},ties=[t])
    f=fem.solve(m,b,fem.Material(2e5,.3),w,60)
    print(t.frame,[round(v,4) for v in f.joint_loads[0]],f.reaction, f.u[tip[0]], fj.relative(t,f.u)[5])
