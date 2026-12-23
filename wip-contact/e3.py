from pk import *; import lab, tempfile, numpy as np, re
w=tempfile.mkdtemp(dir=".")
m=fem.parse_msh2(lab.gmsh("Box(1)={0,0,0,20,10,10};Box(2)={21,0,0,79,10,10};\nMesh.MeshSizeMax=4;Mesh.MeshSizeMin=2;",w)); X=m.nodes
tr=lambda x:[t for t in m.tris if all(abs(X[n][0]-x)<1e-6 for n in t)]
p=(20.5,5,5)
t=fj.make_tie("j",fj.side(tr(21),X,p),fj.side(tr(20),X,p),p,(0,0,1),["tied"]*6)
fx={i for i in range(len(X)) if X[i][0]<1e-6 or (X[i][0]<20.1 and X[i][2]<1e-6)}
tip=[i for i in range(len(X)) if X[i][0]>100-1e-6]
b=fem.Boundary(fixed=fx,forces={i:(0,0,-100/len(tip)) for i in tip},ties=[t])
f=fem.solve(m,b,fem.Material(2e5,.3),w,60); print(f.reaction,f.joint_loads)
d=open(w+"/job.inp").read().replace("*NODE PRINT, NSET=NFIX, TOTALS=ONLY","*NODE PRINT, NSET=NFIX, TOTALS=YES")
lab.ccx(d,w); dat=open(w+"/job.dat").read()
rows=[l.split() for l in dat.splitlines()]; R={int(r[0]):[float(v) for v in r[1:]] for r in rows if len(r)==4 and r[0].isdigit() and int(r[0])<=len(X)}
face=set(t.fixed.nodes); 
print("sum printed",sum(v[2] for v in R.values()), "on tie nodes",sum(v[2] for n,v in R.items() if n-1 in face), sum(1 for n in R if n-1 in face))
# tie force on those nodes: lambda * row
lam=f.joint_loads[0]; 
tot=sum(-lam[c]*row.get((n,3),0) for c,row in t.rows for n in fx)
print("tie force on fixed nodes z", tot, len(b.equations),[e[0] for e in b.equations])
