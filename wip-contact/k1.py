import os,sys,math,time,json
sys.path[:0]=["/private/tmp/claude-502/s/921590318035/scratchpad/wt-sim/tests","/private/tmp/claude-502/s/921590318035/scratchpad/wt-sim"]
os.environ["AI_CAD_BACKEND"]="kernel"
import _harness
from _kernel_harness import K,fresh,ok,run
SRC="brief: steel"
MAT=dict(E_gpa=200,E_source=SRC,poisson=0.3,poisson_source=SRC)
def ask(q,**a):
    t=time.time(); r=K.request("measure",query=q,args={**MAT,**a},timeout=600)
    if r["status"]!="success": print("REFUSED",r["error"].strip().splitlines()[-1]); return {}
    m=r["measurement"]; print(f"[{time.time()-t:.1f}s]",m["summary"][:900]); return m
def part(n,b,g=""): return f"ops.make_component(component_name='{n}', body_names='{b}'"+(", grounded='yes'" if g else "")+")\n"
def joint(n,a,b,o,mo="revolute",ax="y",extra=""): return f"ops.joint(joint_name='{n}', component_one='{a}', component_two='{b}', motion='{mo}', origin_x_mm={o[0]}, origin_y_mm={o[1]}, origin_z_mm={o[2]}, axis='{ax}'{extra})\n"
