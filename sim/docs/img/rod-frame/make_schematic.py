import sys
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, Polygon, FancyArrowPatch
plt.rcParams['font.family']='Apple SD Gothic Neo'; plt.rcParams['font.size']=9
OUT=sys.argv[1]
BLUE='#1a38c7'; AL='#b9c0c8'; RED='#d81b1b'; GREY='#666'; MEAS='#d81b1b'; CALC='#2b6cb0'
def dim(ax,p,q,txt,col,off=(0,0),fs=9,rot=0):
    ax.annotate('',xy=q,xytext=p,arrowprops=dict(arrowstyle='<->',color=col,lw=1))
    ax.text((p[0]+q[0])/2+off[0],(p[1]+q[1])/2+off[1],txt,color=col,ha='center',va='center',fontsize=fs,rotation=rot,
            bbox=dict(fc='white',ec='none',pad=0.5))
fig=plt.figure(figsize=(15,6.4))
# ---- 1. 끝단 옆모습 (끝단 좌표, mm): 가로 = -z(뻗는 방향), 세로 = x
ax=fig.add_axes([0.02,0.08,0.36,0.82]); ax.set_title('① 막대 끝단 (끝단 좌표, mm) — 빨강 = 사용자 실측, 파랑 = 계산',fontsize=10,loc='left')
ax.add_patch(Rectangle((-20,-28),20,56,fc=BLUE,alpha=.35,ec=BLUE)); ax.text(-10,-34,'손목 회전\n서보',ha='center',va='top',fontsize=8,color=BLUE)
ax.plot([0,0],[-30,60],color=GREY,lw=.8,ls='--'); ax.text(1,62,'혼 면 (z=0)',fontsize=8,color=GREY)
ax.plot([-20,230],[0,0],color=GREY,lw=.6,ls=':'); ax.text(228,-4,'손목 회전축',fontsize=8,color=GREY,ha='right',va='top')
ax.add_patch(Rectangle((23.05,15),55,20,fc=BLUE,alpha=.5,ec=BLUE)); ax.text(50,25,'옛 레이저 기둥 20×20',ha='center',va='center',fontsize=7.5,color='w')
ax.add_patch(Rectangle((60.25,12.3),42.8,25.4,fc='#222',alpha=.85,ec='k')); ax.text(81.6,40,'캡 (STL)\n25.4각·홈 20.4각 깊이 17.8',ha='center',va='bottom',fontsize=7.5)
ax.add_patch(Rectangle((103.05,23.4),104,3.2,fc='#cfd3d8',ec='#888'))
ax.add_patch(plt.Circle((207.05,25),3.2,color=RED)); ax.text(207,31,'빨간 끝',color=RED,ha='center',fontsize=8)
ax.add_patch(Rectangle((62,64),26,22,fc='#2a5',alpha=.5,ec='#174')); ax.add_patch(Rectangle((88,69),8,12,fc='#111'))
ax.text(75,89,'카메라 (앞뒤 자리 어림)',ha='center',fontsize=8,color='#174')
dim(ax,(103.05,8),(207.05,8),'막대 104 (10.4cm)',MEAS)
dim(ax,(0,-12),(103.05,-12),'혼 면 → 캡 앞면 103.0',CALC)
dim(ax,(0,-22),(207.05,-22),'혼 면 → 막대 끝 207',CALC)
dim(ax,(112,25),(112,75),'카메라 간격 50 (5cm, 수직)',MEAS,off=(18,0),fs=8)
dim(ax,(-6,0),(-6,25),'25.0',CALC,off=(-9,0),fs=8)
ax.text(0,-45,'막대 축 = 옛 레이저 축 (캡이 레이저 기둥에 끼워짐, 구멍 Ø3.5 → 막대 Ø3.2)\n손목 굽힘축 → 막대 끝 269mm: 손목 0.5° 오차 = 끝에서 2.3mm (옛 레이저 출구 141mm·1.2mm)',fontsize=8,va='top')
ax.set_xlim(-30,240); ax.set_ylim(-70,95); ax.set_aspect('equal'); ax.axis('off')
# ---- 2. 프레임 위에서 (mm): x = 앞판 길이 방향, y = 다리(팔 쪽)
ax=fig.add_axes([0.40,0.08,0.28,0.82]); ax.set_title('② 프레임 위에서 (mm)',fontsize=10,loc='left')
P=20
ax.add_patch(Rectangle((0,0),530,P,fc=AL,ec='#777'))           # 아래 가로대
for xa,name in [(0,'A'),(140,'B'),(510,'C')]:
    ax.add_patch(Rectangle((xa,P),P,280,fc=AL,ec='#777'))      # 다리
    ax.add_patch(Rectangle((xa,0),P,P,fc='#8a929b',ec='#555'))  # 기둥 밑
    ax.text(xa+10,-22,name,ha='center',fontsize=11,fontweight='bold')
    sx=-1 if xa>400 else 1; x0=xa if xa>400 else xa+P
    ax.add_patch(Polygon([[x0,P],[x0+sx*18,P],[x0,P+18]],fc='#ddd',ec='#555'))
dim(ax,(0,-50),(530,-50),'53cm (A–C)',MEAS)
dim(ax,(150,-80),(520,-80),'39cm (B–C)',MEAS)
dim(ax,(10,-80),(150,-80),'≈14 (계산)',CALC,fs=8)
dim(ax,(-25,P),(-25,300),'다리 28cm',MEAS,rot=90,off=(-12,0))
ax.text(330,200,'팔은 이쪽\n(자리는 둘러보기 지도가 잰다)',ha='center',color=BLUE,fontsize=9)
ax.text(265,40,'기둥은 가로대 위에 선다\n삼각 브래킷 = 연결부',ha='center',fontsize=8,color=GREY)
ax.set_xlim(-70,560); ax.set_ylim(-110,330); ax.set_aspect('equal'); ax.axis('off')
# ---- 3. 프레임 앞에서(팔 쪽에서 본 앞판)
ax=fig.add_axes([0.70,0.08,0.29,0.82]); ax.set_title('③ 앞판을 팔 쪽에서 (mm)',fontsize=10,loc='left')
ax.add_patch(Rectangle((0,0),530,P,fc=AL,ec='#777')); ax.add_patch(Rectangle((0,282),530,P,fc=AL,ec='#777'))
for xa,name in [(0,'A'),(140,'B'),(510,'C')]:
    ax.add_patch(Rectangle((xa,P),P,262,fc=AL,ec='#777')); ax.text(xa+10,-25,name,ha='center',fontsize=11,fontweight='bold')
    for s in ([1,1],):
        if xa<510: ax.add_patch(Polygon([[xa+P,P],[xa+P+22,P],[xa+P,P+22]],fc='#ddd',ec='#555')); ax.add_patch(Polygon([[xa+P,282],[xa+P+22,282],[xa+P,260]],fc='#ddd',ec='#555'))
        if xa>0: ax.add_patch(Polygon([[xa,P],[xa-22,P],[xa,P+22]],fc='#ddd',ec='#555')); ax.add_patch(Polygon([[xa,282],[xa-22,282],[xa,260]],fc='#ddd',ec='#555'))
dim(ax,(-25,0),(-25,302),'30.2cm (바깥)',MEAS,rot=90,off=(-12,0))
dim(ax,(75,P),(75,282),'26.2cm (가로대 사이)',MEAS,rot=90,off=(12,0))
ax.text(330,150,'30.2 - 26.2 = 4.0\n→ 위·아래 가로대 2cm씩\n= 20mm 프로파일로 보임\n(2020 확인)\n브래킷 2 × 2.5cm',ha='center',fontsize=8,color=CALC)
ax.set_xlim(-70,560); ax.set_ylim(-60,330); ax.set_aspect('equal'); ax.axis('off')
fig.savefig(OUT,dpi=130,bbox_inches='tight',pad_inches=0.15)
