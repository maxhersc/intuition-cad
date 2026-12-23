from k1 import *
exec(open("k5.py").read().split('print("--- rotation")')[0].split("\n",1)[1])
exec("fE="+open("k5.py").read().split("fE=")[1].split("m=ask")[0])
import cProfile
m=ask("stress",body="Link1",bodies=["Link2","Base"],fixed='Base:faces(at="min z")',gravity=True,mesh_mm=4,pose=P,density_g_cm3=7.85,density_source=SRC,joints={"Elbow":{"as":"held","faces":fE},"Shoulder":{"as":"held","faces":fS}})
print(m["mesh"])
if 0: m=ask("stress",body="Link1",bodies=["Link2","Base"],fixed=['Base:faces(at="min z")','faces(at="min x")'],gravity=True,mesh_mm=4,pose=P,density_g_cm3=7.85,density_source=SRC)
print(m["mesh"])
