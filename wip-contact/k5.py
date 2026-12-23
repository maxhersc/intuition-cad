from k1 import *
sys.path.insert(0,"/private/tmp/claude-502/s/921590318035/scratchpad/wt-sim/tests")
import _arm_fixture as F
fresh(); ok(F.ARM)
print("--- rotation")
S=dict(body="Link1",fixed='faces(at="min x")',mesh_mm=3,probes=[{"point":[50,0,30],"label":"top"}])
a=ask("stress",**S,loads=[{"faces":'faces(at="max x")',"force_n":[0,0,-100]}])
for th in (30,90):
    c,s=math.cos(math.radians(th)),math.sin(math.radians(th))
    b=ask("stress",**S,loads=[{"faces":'faces(at="max x")',"force_n":[-100*s,0,-100*c]}],pose={"Shoulder":th})
    for k in ("max_von_mises_mpa","max_displacement_mm"): print(k,a[k],b[k],b[k]/a[k]-1)
    print(a["peak_away_from_constraints"],b["peak_away_from_constraints"],b["as_built_places"]); print(a["probes"][0]["von_mises_mpa"],b["probes"][0])
print("--- held vs statics")
fE=['Link1:faces(at="max x")','Link2:faces(at="min x")']; fS=['Base:faces(at="max z")','Link1:faces(at="min z")']
P={"Shoulder":-30,"Elbow":45}
m=ask("stress",body="Link1",bodies=["Link2","Base"],fixed='Base:faces(at="min z")',gravity=True,mesh_mm=4,pose=P,density_g_cm3=7.85,density_source=SRC,joints={"Elbow":{"as":"held","faces":fE},"Shoulder":{"as":"held","faces":fS}})
for j in m["joints"]: print(j["joint"],j["torque_about_axis_nm"],j["force_n"],j["moment_nm"])
r=K.request("measure",query="statics",args=dict(pose=P))["measurement"]; print(json.dumps([{k:v for k,v in j.items() if k in("joint","load","torque_nm","value","hold_nm","needs")} for j in r["joints"]])[:600] if isinstance(r["joints"],list) else str(r["joints"])[:600]); print(r["summary"][:400])
print("--- welded default at pose"); ask("stress",body="Link1",bodies=["Link2"],fixed='faces(at="min x")',gravity=True,mesh_mm=4,density_g_cm3=7.85,density_source=SRC,pose=P)
print("--- print axis")
PF=dict(build_axis="x",E_across_gpa=100,E_across_source=SRC,interlayer_mpa=20,interlayer_source=SRC)
T=dict(body="Link1",fixed='faces(at="min x")',mesh_mm=4,print_frame=PF)
a=ask("stress",**T,loads=[{"faces":'faces(at="max x")',"force_n":[1000,0,0]}]); b=ask("stress",**T,loads=[{"faces":'faces(at="max x")',"force_n":[0,0,-1000]}],pose={"Shoulder":90})
for m in(a,b): print(m["max_displacement_mm"],m["print"]["across_layers"]["tension_across_layers"],m["print"]["build_axis"])
