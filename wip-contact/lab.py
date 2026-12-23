"""scratch: drive ccx/gmsh through the repo's fem.py with the bundle's python"""
import sys, os, math, subprocess, tempfile, time, importlib.util
import numpy as np
W="/private/tmp/claude-502/s/921590318035/scratchpad/wt-sim/kernel/athena_kernel/"
B="/Users/Max/Library/Application Support/Athena/kernel/FreeCAD-1.1.4/FreeCAD.app/Contents/Resources/bin/"
os.environ["AI_CAD_GMSH"]=B+"gmsh"; os.environ["AI_CAD_CCX"]=B+"ccx"
s=importlib.util.spec_from_file_location("fem",W+"fem.py"); fem=importlib.util.module_from_spec(s); sys.modules["fem"]=fem; s.loader.exec_module(fem)
def gmsh(geo, work, order=2, opts=""):
    open(work+"/g.geo","w").write('SetFactory("OpenCASCADE");\n'+geo+f"\nMesh.MshFileVersion=2.2;Mesh.SaveAll=1;Mesh.ElementOrder={order};\n"+opts)
    r=subprocess.run([B+"gmsh",work+"/g.geo","-3","-o",work+"/g.msh","-format","msh2","-v","1"],capture_output=True,text=True)
    t=open(work+"/g.msh").read()
    return t
def ccx(deck, work, limit=300):
    open(work+"/job.inp","w").write(deck)
    t=time.time(); env=dict(os.environ,OMP_NUM_THREADS="4")
    r=subprocess.run([B+"ccx","-i","job"],cwd=work,capture_output=True,text=True,timeout=limit,env=env)
    return r, time.time()-t
