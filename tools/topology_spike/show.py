import sys, numpy as np, time; sys.path.insert(0,'.')
import simp
case=sys.argv[1]
if case=='cantilever':
    dims=(64,32,32); F,fixed=simp.cantilever(*dims); vol=0.12
else:  # bridge: supported at both bottom ends, load at top middle
    dims=(96,24,32); g=simp.Grid(*dims); nx,ny,nz=dims
    a=g.nid[0:3,:,0].ravel(); b=g.nid[nx-2:nx+1,:,0].ravel()
    fixed=np.concatenate([(3*a[:,None]+np.arange(3)).ravel(),(3*b[:,None]+np.array([1,2])).ravel()])
    F=np.zeros(g.ndof); top=g.nid[nx//2-2:nx//2+3,:,nz].ravel(); F[3*top+2]=-1/len(top); vol=0.10
log=open(f'{case}.log','w')
xp,h,t=simp.solve_simp(*dims,vol,F,fixed,rmin=2.0,maxit=150,verbose=True,log=log)
np.save(f'{case}.npy',xp); log.write(f"DONE {len(h)} its {t:.0f}s c {h[-1]['c']:.4f} grey {h[-1]['grey']:.3f}\n")
