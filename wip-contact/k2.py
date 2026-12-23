from k1 import *
def column(L,h,r=2,rp=2):
    fresh()
    ok(f"""
bar=Part.makeBox({L}+16,{h},{h},V(-8,-{h}/2,-{h}/2))
for x in (0,{L}): bar=bar.cut(Part.makeCylinder({r},{h}+2,V(x,-{h}/2-1,0),V(0,1,0)))
add_body('Bar',bar)
add_body('PinA',Part.makeCylinder({rp},{h}+4,V(0,-{h}/2-2,0),V(0,1,0)))
add_body('PinB',Part.makeCylinder({rp},{h}+4,V({L},-{h}/2-2,0),V(0,1,0)))
"""+part("Ground","PinA",1)+part("BarP","Bar")+part("Head","PinB")+joint("JA","BarP","Ground",(0,0,0))+joint("JB","Head","BarP",(L,0,0)))
ends='PinB:faces(at="min y")','PinB:faces(at="max y")'
args=lambda F,mesh:dict(body="Bar",bodies=["PinA","PinB"],fixed=['PinA:faces(at="min y")','PinA:faces(at="max y")'],supports=[{"faces":list(ends),"directions":"yz"}],loads=[{"faces":list(ends),"force_n":[-F,0,0]}],mesh_mm=mesh)
for L,h,mesh in ((200,10,4),(400,10,4),(400,10,3)):
    column(L,h); P=math.pi**2*2e5*h**4/12/L**2
    m=ask("buckling",**args(1000,mesh),joints={"JA":"free","JB":"free"})
    print("== euler",P, m.get("critical_load_n",0)/P-1, [round(x["critical_load_n"]/P,3) for x in m.get("modes",[])])
m=ask("buckling",**args(1000,4)); print("welded ratio",m["critical_load_n"]/P)
m=ask("buckling",**args(1000,4),joints={"JA":"free","JB":"held"}); print("fixed-pinned ratio 2.0457",m["critical_load_n"]/P)
m=ask("stress",**args(1000,4),joints={"JA":"free","JB":"free"}); print(json.dumps(m["joints"],indent=1)); print(m["reaction_n"],m["bodies"],m["seconds"])
