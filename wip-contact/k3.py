from k1 import *
def toggle(L,h,r):
    fresh()
    ok(f"""
def bar(x0):
    b=Part.makeBox({L}+2*{h},{h},{h},V(x0-{h},-{h}/2,-{h}/2))
    for x in (x0,x0+{L}): b=b.cut(Part.makeCylinder({r},{h}+2,V(x,-{h}/2-1,0),V(0,1,0)))
    return b
pin=lambda x: Part.makeCylinder({r},{h}+4,V(x,-{h}/2-2,0),V(0,1,0))
add_body('Bar1',bar(0)); add_body('Bar2',bar({L}))
add_body('PinA',pin(0)); add_body('Apex',pin({L})); add_body('PinB',pin(2*{L}))
"""+part("Ground","PinA",1)+part("One","Bar1,Apex")+part("Two","Bar2")+part("Slide","PinB")
+joint("J1","One","Ground",(0,0,0))+joint("J2","Two","One",(L,0,0))+joint("J3","Slide","Two",(2*L,0,0))
+f"ops.joint_limit(joint_name='J1', min_angle_deg=-60, max_angle_deg=60)\n")
L,h=200,8
toggle(L,h,2)
E=lambda b:[f'{b}:faces(at="min y")',f'{b}:faces(at="max y")']
N=math.pi**2*2e5*h**4/12/L**2
for a in (0,20,40):
    F=2*math.sin(math.radians(a))*N
    A=dict(body="Bar1",bodies=["Bar2","PinA","Apex","PinB"],fixed=E("PinA")+E("PinB"),loads=[{"faces":E("Apex"),"force_n":[0,0,-1000]}],mesh_mm=4,pose={"J1":-a,"J2":2*a,"J3":-a},joints={"J1":"free","J2":"free","J3":"free"})
    m=ask("stress",**A)
    if m.get("measured"):
        for j in m["joints"]: print(j["joint"],j["force_n"],math.hypot(*j["force_n"]),"want",500/math.sin(math.radians(a)),j["turned_deg"])
        print(m["pose"],m["as_built_places"],m["seconds"])
    m=ask("buckling",**A)
    if m.get("measured"): print("== crit",m["critical_load_n"],"euler",F,m["critical_load_n"]/F-1,[x["factor"] for x in m["modes"]],m["seconds"])
print("--- refused"); ask("stress",**{**A,"pose":{"J1":80}}); ask("modal",**{**A,"loads":None,"pose":{"J1":80}} if 0 else dict(body="Bar1",pose={"J1":80},density_g_cm3=7.85,source=SRC)); ask("buckling",**{**A,"pose":{"J1":80}}); ask("buckling",**{**A,"joints":{"nope":"free"}})
print('--- one free only'); ask("stress",**{**A,"joints":{"J1":"free","J2":"free"}})
print('--- pose, one bar'); ask("stress",body="Bar1",fixed='faces(at="min x")',loads=[{"faces":'faces(at="max x")',"force_n":[0,0,-10]}],pose={"J1":-30})
