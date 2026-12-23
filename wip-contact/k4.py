from k1 import *
import json
print("--- hinge at a butt joint")
L,h=200,10; I=h**4/12; w=1.0*h  # 1 MPa on top
fresh(); ok(f"""
add_body('Base',Part.makeBox(20,{h},{h},V(-20,-5,-5))); add_body('Bar',Part.makeBox({L},{h},{h},V(0,-5,-5))); add_body('End',Part.makeBox(20,{h},{h},V({L},-5,-5)))
"""+part("BaseP","Base",1)+part("BarP","Bar")+part("EndP","End")+joint("A","BarP","BaseP",(0,0,0))+joint("B","EndP","BarP",(L,0,0)))
G=2e5/2.6; shear=w*L*L/(8*(5/6)*G*h*h)
fA=['Base:faces(at="max x")','Bar:faces(at="min x")']; fB=['Bar:faces(at="max x")','End:faces(at="min x")']
A=dict(body="Bar",bodies=["Base","End"],fixed=['Base:faces()','End:faces()'][:1],supports=[{"faces":'End:faces(at="max x")',"directions":"yz"}],loads=[{"faces":'Bar:faces(at="max z")',"pressure_mpa":1.0}],probes=[{"point":[L/2,0,0]}],mesh_mm=4)
A["fixed"]=['Base:faces(at="min x")','Base:faces(at="min z")']; A["supports"]=[{"faces":['End:faces(at="min z")'],"directions":"yz"}]
pp=5*w*L**4/(384*2e5*I)+shear; ff=w*L**4/(384*2e5*I)+shear
for J in ({"A":{"as":"free","faces":fA},"B":{"as":"free","faces":fB}},{"A":"welded","B":"welded"},{"A":{"as":"held","faces":fA},"B":{"as":"held","faces":fB}},{"A":{"stiffness_nm_per_rad":2000,"faces":fA},"B":{"as":"free","faces":fB}}):
    m=ask("stress",**A,joints=J); d=-m["probes"][0]["displacement_mm"][2]; print("mid",d,"pp",pp,d/pp-1,"ff",ff,d/ff-1, [ (j.get("torque_about_axis_nm"),j.get("force_n"),j.get("turned_deg")) for j in m["joints"]])
k=2e6; # propped with spring at A: M = k th ; th0=wL3/24EI ; th = th0 - M L/3EI
th=(w*L**3/(24*2e5*I))/(1+k*L/(3*2e5*I)); print("spring moment hand Nm",k*th/1000, "fixed wL2/12", w*L*L/12/1000)
print("--- auto faces refused"); ask("stress",**A,joints={"A":"free","B":"free"})
print("--- modal")
D=dict(density_g_cm3=7.85,density_source=SRC,mesh_mm=4,modes=3)
rA=2e5*I/(7.85e-9*h*h)
f=lambda b: b*b/(2*math.pi*L*L)*math.sqrt(rA)
B=dict(body="Bar",bodies=["Base"],fixed=['Base:faces()'])
m=ask("modal",**B,**D,joints={"A":{"as":"free","faces":fA}}); print("pinned-free",f(3.926602),m["modes"][0]["frequency_hz"]/f(3.926602)-1,[r["frequency_hz"] for r in m["modes"]],m["rigid_body_modes"]["count"],m["rigid_body_modes"]["frequencies_hz"])
for kk in (10,100):
    m=ask("modal",**B,**D,joints={"A":{"stiffness_nm_per_rad":kk,"stiffness_source":"guess","faces":fA}})
    M=7.85e-9*h*h*L; J=M*(L*L/3+h*h/12); want=math.sqrt(kk*1000/J)/2/math.pi; print("spring",want,m["first_frequency_hz"]/want-1, m["estimates"])
m=ask("modal",body="Bar",bodies=["Base","End"],fixed=['Base:faces()'],supports=[{"faces":'End:faces(at="min z")',"directions":"yz"}],**D,joints={"A":{"as":"free","faces":fA},"B":{"as":"free","faces":fB}}); print("pp",f(math.pi),m["first_frequency_hz"]/f(math.pi)-1,m["rigid_body_modes"]["count"],[r["frequency_hz"] for r in m["modes"]])
m=ask("modal",**B,**D); print("welded",f(1.8751))
