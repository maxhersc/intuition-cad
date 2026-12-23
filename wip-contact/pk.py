import importlib, importlib.util, sys, os
ROOT="/private/tmp/claude-502/s/921590318035/scratchpad/wt-sim/kernel/athena_kernel/"
B="/Users/Max/Library/Application Support/Athena/kernel/FreeCAD-1.1.4/FreeCAD.app/Contents/Resources/bin/"
os.environ["AI_CAD_GMSH"]=B+"gmsh"; os.environ["AI_CAD_CCX"]=B+"ccx"
sp=importlib.util.spec_from_file_location("athena_kernel",ROOT+"__init__.py",submodule_search_locations=[ROOT]); m=importlib.util.module_from_spec(sp); sys.modules["athena_kernel"]=m; sp.loader.exec_module(m)
fem=importlib.import_module("athena_kernel.fem"); fj=importlib.import_module("athena_kernel.fem_joints")
