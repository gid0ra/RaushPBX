"""Three original hold music tracks for RaushPBX.
Notes: written here. Sounds: FluidR3_GM.sf2 (Frank Wen, MIT licence), played by fluidsynth; the
handpan is made with numpy. Needs: numpy, mido, fluidsynth, fluid-soundfont-gm."""
import re, subprocess, sys, tempfile, wave
import mido, numpy as np
SR=44100; SF='/usr/share/sounds/sf2/FluidR3_GM.sf2'; TPB=480; TAIL=4.0
N={'C':0,'D':2,'E':4,'F':5,'G':7,'A':9,'B':11}
def midi(s):
    m=re.fullmatch(r'([A-G])([#b]?)(\d)',s); return 12*(int(m[3])+1)+N[m[1]]+{'#':1,'b':-1,'':0}[m[2]]
ch=lambda c:[midi(x) for x in c.split()]
class Song:
    def __init__(s,bpm,bars,seed): s.bpm=bpm; s.bars=bars; s.r=np.random.default_rng(seed); s.parts={}; s.extra=np.zeros(int((bars*4*60/bpm+TAIL)*SR)+1)
    def part(s,name,prog,gain,rev=.25,drum=False): s.parts[name]=dict(prog=prog,gain=gain,rev=rev,ch=9 if drum else 0,ev=[])
    def n(s,p,beat,m,d,v,hum=.012):
        t=max(0,beat+s.r.normal(0,hum)); v=int(np.clip(v+s.r.normal(0,4),15,125)); e=s.parts[p]['ev']
        e.append((t,1,mido.Message('note_on',note=int(m),velocity=v,channel=s.parts[p]['ch']))); e.append((t+d,0,mido.Message('note_off',note=int(m),channel=s.parts[p]['ch'])))
    def cc(s,p,beat,c,v): s.parts[p]['ev'].append((max(0,beat),.5,mido.Message('control_change',control=c,value=int(np.clip(v,0,127)),channel=0)))
    def bend(s,p,beat,semi): s.parts[p]['ev'].append((max(0,beat),.4,mido.Message('pitchwheel',pitch=int(np.clip(semi/2*8191,-8191,8191)),channel=0)))
    def sing(s,p,bars,start,v=92,wind=True,legato=.97,up=0):   # a wind player: scoops, swells, late vibrato
        for b,bar in enumerate(bars):
            pos=0
            for tok in bar.split():
                k,l=tok.split(':'); l=float(l); t=(start+b)*4+pos; pos+=l
                if k=='r': continue
                m=midi(k)+up; acc=8 if (pos-l)%1 else 0
                if wind:
                    if l>=1:
                        for j in range(7): s.bend(p,t+j*.028,-.9*(1-j/6)**1.5)
                        s.cc(p,t,11,92); s.cc(p,t+l*.35,11,118); s.cc(p,t+l*.9,11,84); s.cc(p,t,1,0); s.cc(p,t+min(.6,l*.45),1,38)
                    else: s.bend(p,t,0); s.cc(p,t,1,0); s.cc(p,t,11,108)
                s.n(p,t,m,l*legato,v+acc)
            assert abs(pos-4)<1e-6,bar
    def render(s):
        total=int((s.bars*4*60/s.bpm+TAIL)*SR); mix=np.zeros((total,2)); dbg={}
        for name,q in s.parts.items():
            mf=mido.MidiFile(ticks_per_beat=TPB); tr=mido.MidiTrack(); mf.tracks.append(tr); tr.append(mido.MetaMessage('set_tempo',tempo=mido.bpm2tempo(s.bpm)))
            tr.append(mido.Message('program_change',program=q['prog'],channel=q['ch'])); tr.append(mido.Message('control_change',control=91,value=int(q['rev']*127),channel=q['ch'])); last=0
            for t,_,m in sorted(q['ev'],key=lambda e:(e[0],e[1])): k=int(t*TPB); tr.append(m.copy(time=max(0,k-last))); last=max(last,k)
            tr.append(mido.MetaMessage('end_of_track',time=int(TPB*TAIL*s.bpm/60)+TPB))
            with tempfile.TemporaryDirectory() as d:
                mf.save(d+'/a.mid'); subprocess.run(['fluidsynth','-ni','-q','-g','0.6','-C','0','-R','1','-r',str(SR),'-F',d+'/a.wav',SF,d+'/a.mid'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                w=wave.open(d+'/a.wav'); x=np.frombuffer(w.readframes(w.getnframes()),'<i2').reshape(-1,2)/32768
            k=min(len(x),total); a=np.sqrt((x[np.abs(x).max(1)>.002]**2).mean()); mix[:k]+=x[:k]*q['gain']/a*.1; dbg[name]=round(float(a),3)
        y=mix.mean(1); k=min(len(s.extra),total); y[:k]+=s.extra[:k]
        n=int(round(s.bars*4*60/s.bpm*SR)); loop=y[:n].copy(); loop[:total-n]+=y[n:]                 # the end rings into the start
        f=np.fft.rfftfreq(n,1/SR); loop=np.fft.irfft(np.fft.rfft(loop)*(f**2/(f**2+80**2))/(1+(f/9500)**4)*(1+.35*np.exp(-((f-1700)/900)**2)),n)
        loop/=np.percentile(np.abs(loop),99.8)/.6; return np.tanh(loop*1.1)/1.1,dbg
    def pan(s,beat,m,v):          # handpan: note, octave and twelfth ring together
        f=440*2**((m-69)/12); n=int(2.6*SR); t=np.arange(n)/SR; r=s.r
        x=np.sin(2*np.pi*f*t)*np.exp(-t*1.9)+.62*np.sin(2*np.pi*f*2.003*t+.4)*np.exp(-t*2.5)+.30*np.sin(2*np.pi*f*2.998*t+1)*np.exp(-t*3.6)+.06*np.sin(2*np.pi*f*4.9*t)*np.exp(-t*11)
        x*=np.minimum(1,t/.004)*np.minimum(1,(2.6-t)/.3); x[:900]+=np.convolve(r.normal(size=900),np.ones(14)/14,'same')*np.exp(-np.arange(900)/170)*.35
        i=int(max(0,beat+r.normal(0,.008))*60/s.bpm*SR); x=x[:len(s.extra)-i]; s.extra[i:i+len(x)]+=x*v
K,S,RIM,HH,OH,RIDE,CR,T1,T2,T3,CGH,CGL,CGM=36,38,37,42,46,51,49,48,45,41,62,64,63
def groove(s,a,b,kick,snare,hats,ghost=(),cym=HH,fill=True,crash=True):
    for i in range(a,b):
        t=i*4
        if crash and i==a: s.n('dr',t,CR,1,62)
        last=fill and i==b-1
        for h in kick[(i-a)%len(kick)]: s.n('dr',t+h,K,.2,98)
        for h in snare:
            if not(last and h>=2): s.n('dr',t+h,S,.2,92)
        for h in ghost: s.n('dr',t+h,S,.1,30)
        for h in hats:
            if not(last and h>=2): s.n('dr',t+h,cym,.1,66 if h%1==0 else 48)
        if last:
            for h,d,v in((2,S,80),(2.25,S,60),(2.5,S,88),(3,T1,92),(3.25,T1,80),(3.5,T2,96),(3.75,T3,100)): s.n('dr',t+h,d,.2,v)
e8=[x/2 for x in range(8)]; e16=[x/4 for x in range(16)]

# 1 sax: funky evening groove, D minor
def sax():
    A='D2 F3 A3 C4 E4|G2 F3 B3 E4|Bb2 D3 F3 A3 C4|A2 G3 C#4 F4|D2 F3 A3 C4 E4|G2 F3 B3 E4|Bb2 D3 F3 A3 C4|A2 G3 C#4 E4'.split('|')
    B='G2 F3 Bb3 D4|C2 E3 Bb3 D4|F2 E3 A3 C4|Bb2 D3 A3 C4|E2 G3 Bb3 D4|A2 G3 C#4 E4|D2 F3 A3 C4|D2 F3 A3 C4'.split('|')
    a=['r:.5 A4:.5 D5:.5 E5:.5 F5:1.5 E5:.5','D5:.5 E5:1 B4:.5 r:2','r:.5 D5:.5 F5:.5 A5:1 G5:.5 F5:1','E5:.5 F5:.5 E5:.5 C#5:1.5 r:1','r:.5 A4:.5 D5:.5 E5:.5 F5:.5 G5:.5 A5:1','G5:.5 F5:.5 D5:1 B4:.5 D5:1.5','D5:.5 C5:.5 Bb4:.5 D5:1 F5:1.5','E5:1.5 C#5:.5 A4:2']
    b=['Bb4:.5 D5:.5 F5:1 r:.5 F5:.5 G5:1','E5:1.5 D5:.5 C5:1 E5:1','A5:1.5 G5:.5 E5:.5 C5:1.5','D5:.5 F5:.5 A5:1.5 F5:1.5','G5:.5 F5:.5 E5:1 D5:.5 Bb4:1.5','C#5:.5 E5:.5 G5:1 F5:.5 E5:1.5','F5:.5 E5:.5 D5:3','r:2 A4:.5 C5:.5 D5:.5 E5:.5']
    c=['D5:.25 F5:.25 A5:.25 C6:.25 A5:.5 F5:.5 E5:.5 D5:.5 C5:1','B4:.5 D5:.25 F5:.25 E5:.5 D5:.5 B4:.5 G4:1.5','D5:.25 F5:.25 A5:.5 r:.5 A5:.25 G5:.25 F5:.5 D5:.5 F5:1','E5:.5 C#5:.5 A4:.5 Bb4:.5 C#5:.5 E5:.5 G5:1','A5:.5 F5:.5 D5:.5 F5:.5 E5:.25 F5:.25 E5:.5 D5:1','D5:.5 E5:.5 F5:.5 G5:.5 A5:.5 B5:.5 A5:1','A5:.5 F5:.5 D5:.5 Bb4:.5 C5:.5 D5:.5 F5:1','E5:1 G5:.5 F5:.5 E5:1 C#5:1']
    s=Song(106,52,1); s.part('sax',65,1.0,.35); s.part('ep',4,.42,.3); s.part('pno',0,.80,.25); s.part('bs',33,.62,.05); s.part('dr',0,.62,.12,True); s.part('str',48,.30,.4); s.part('gtr',28,.30,.1)
    H=A[:4]+A+B+A+A+B+A
    for i,c_ in enumerate(H):
        c0=ch(c_); t=i*4; r=c0[0]+(12 if c0[0]<36 else 0); nx=ch(H[(i+1)%len(H)])[0]; nx+=12 if nx<36 else 0
        for h,m,d,v in((0,r,.6,100),(.75,r,.2,74),(1.5,r+7,.4,82),(2,r+12,.35,92),(2.75,r+7,.2,74),(3.5,nx-1,.4,86)): s.n('bs',t+h,m,d,v)
        for h,d,v in((0,.35,70),(.75,.5,80),(2.5,.45,76),(3.25,.3,64)):
            for m in c0[1:]: s.n('ep',t+h,m,d,v)
        for h in(.5,1.25,1.5,2.25,3,3.75): s.n('gtr',t+h,c0[2]+12,.12,62); s.n('gtr',t+h,c0[3]+12,.12,58)
        if 12<=i<20 or i>=36:
            for m in c0[1:]: s.n('str',t,m+12,3.9,64)
    kk=[(0,.75,2.5),(0,1.75,2.5,3.75)]
    groove(s,0,4,kk,(1,3),e8,(),HH,True,False)
    for x in(4,12,20,28,36,44): groove(s,x,x+8,kk,(1,3),e16 if x in(20,44) else e8+[1.75,3.75],(1.75,2.25),RIDE if x in(12,36) else HH)
    s.sing('sax',a,4); s.sing('sax',b,12,98); s.sing('pno',c,20,92,False); s.sing('sax',a,28); s.sing('sax',b,36,100); s.sing('sax',a,44,98); s.sing('pno',a,44,58,False)
    return s.render()
# 2 handpan: handpan, piano and drums that build up, D minor
def handpan():
    A='D2 F3 A3 D4|Bb1 F3 Bb3 D4|F2 F3 A3 C4|C2 E3 G3 C4|D2 F3 A3 D4|Bb1 F3 Bb3 D4|F2 F3 A3 C4|C2 E3 G3 C4'.split('|')
    B='G2 G3 Bb3 D4|D2 F3 A3 D4|Bb1 F3 Bb3 D4|C2 E3 G3 C4|G2 G3 Bb3 D4|D2 F3 A3 D4|Bb1 F3 Bb3 D4|A1 E3 A3 C#4'.split('|')
    a=['A4:1 D5:.5 E5:.5 F5:1.5 E5:.5','D5:1.5 F5:.5 D5:2','C5:1 F5:.5 G5:.5 A5:1.5 G5:.5','E5:1.5 G5:.5 E5:2','F5:1 E5:.5 D5:.5 A5:2','Bb5:1 A5:.5 F5:.5 D5:2','C5:.5 F5:.5 A5:1 G5:1 F5:1','G5:1.5 E5:.5 C5:2']
    b=['Bb4:2 A4:1 G4:1','A4:3 F4:1','D4:1 F4:1 Bb4:2','G4:2 E4:1 G4:1','Bb4:2 A4:1 G4:1','F4:2 A4:2','F4:1 D4:1 F4:1 A4:1','E4:2 C#4:2']
    pools={'D':'D3 A3 D4 F4 A4 E4','B':'Bb3 D4 F4 A4 D4 C4','F':'A3 C4 F4 A4 C4 G4','C':'C4 E4 G4 E4 D4 G4','G':'G3 Bb3 D4 G4 Bb3 A4','A':'A3 E4 A4 E4 A3 G4'}
    s=Song(112,56,2); s.part('pno',0,.90,.35); s.part('bs',33,.55,.05); s.part('dr',0,.60,.15,True); s.part('cg',0,.42,.2,True); s.part('str',48,.40,.45); s.part('sax',66,.70,.4); s.part('acc',0,.40,.3)
    H=A+A+A+B+A+B+A; pats=[((0,0,1),(.75,2,.7),(1.5,3,.85),(2,1,.7),(2.5,4,.9),(3,2,.6),(3.5,5,.75)),((0,0,1),(.5,1,.55),(.75,3,.75),(1.5,4,.9),(2.25,2,.6),(2.5,3,.8),(3,5,.7),(3.25,3,.5),(3.5,2,.75))]
    for i,c_ in enumerate(H):
        c0=ch(c_); t=i*4; pool=ch(pools[c_[0]]); lv=.145 if i<8 else .105
        for h,k,v in pats[i%2]: s.pan(t+h,pool[k],v*lv)
        for h,d,v in((0,CGL,70),(.75,CGH,50),(1.5,CGM,64),(2,CGH,46),(2.5,CGL,70),(3,CGM,52),(3.5,CGH,64),(3.75,CGH,46)): 
            if i>=4: s.n('cg',t+h,d,.2,v)
        r=c0[0]+(12 if c0[0]<36 else 0)
        if i>=8:
            for h,d,v in((0,.7,100),(.75,.6,80),(1.5,.9,90),(2.5,.9,92),(3.5,.4,82)): s.n('bs',t+h,r,d,v)
        if i>=16:
            for m in c0[1:]: s.n('str',t,m+12,3.95,58 if i<40 else 72)
            for h in(0,.75,1.5,2.5,3.25):
                for m in c0[1:]: s.n('acc',t+h,m+12,.4,64)
    groove(s,12,16,[(0,2)],(),[],(),HH,True,False)
    for x in(16,24,32,40,48): groove(s,x,x+8,[(0,1,2,3)] if x!=32 else [(0,1.5,2.5)],(1,3),[.5,1.5,2.5,3.5] if x<40 else e8,(),OH if x<40 else HH)
    s.sing('pno',a,8,84,False); s.sing('pno',a,16,98,False); s.sing('sax',b,24,90,up=12); s.sing('pno',a,32,100,False); s.sing('pno',a,32,76,False,up=12); s.sing('sax',b,40,100,up=12); s.sing('pno',a,48,102,False); s.sing('sax',a,48,76)
    return s.render()
# 3 harmonica: road song with harmonica, guitar and piano, G major
def harmonica():
    A='G2 B3 D4 G4|D2 A3 D4 F#4|E2 B3 E4 G4|C2 C4 E4 G4|G2 B3 D4 G4|D2 A3 D4 F#4|C2 C4 E4 G4|G2 B3 D4 G4'.split('|')
    B='E2 B3 E4 G4|C2 C4 E4 G4|G2 B3 D4 G4|D2 A3 D4 F#4|E2 B3 E4 G4|C2 C4 E4 G4|A2 A3 C4 E4|D2 A3 D4 F#4'.split('|')
    a=['D5:.5 G5:.5 A5:.5 B5:1 A5:.5 G5:1','A5:1.5 G5:.5 F#5:.5 D5:1.5','E5:.5 G5:.5 B5:1 A5:.5 G5:1.5','E5:1.5 G5:.5 E5:2','D5:.5 G5:.5 A5:.5 B5:1 D6:.5 B5:1','A5:1 B5:.5 A5:.5 F#5:.5 D5:1.5','E5:.5 G5:.5 A5:1 G5:.5 E5:1.5','G5:3 r:1']
    b=['B5:1.5 A5:.5 G5:1 E5:1','G5:1.5 E5:.5 C5:2','B4:.5 D5:.5 G5:1 B5:1 A5:1','A5:3 F#5:1','B5:1.5 D6:.5 B5:1 G5:1','A5:1 G5:1 E5:2','C5:.5 E5:.5 A5:1 G5:1 E5:1','F#5:1 A5:1 D5:2']
    c=['G5:.5 B5:.25 D6:.25 B5:.5 G5:.5 D5:.5 E5:.5 G5:1','F#5:.5 A5:.5 D6:.5 A5:.5 F#5:1 D5:1','E5:.25 G5:.25 B5:.5 G5:.5 E5:.5 B4:.5 D5:.5 E5:1','C5:.5 E5:.5 G5:.5 A5:.5 G5:1 E5:1','G5:.5 A5:.25 B5:.25 D6:.5 B5:.5 A5:.5 G5:.5 D5:1','F#5:.5 A5:.5 B5:.5 A5:.5 F#5:.5 E5:.5 D5:1','E5:.5 G5:.5 C6:.5 G5:.5 A5:.5 G5:.5 E5:1','G5:1 B5:.5 A5:.5 G5:2']
    s=Song(118,60,3); s.part('hm',22,.95,.3); s.part('gt',25,.55,.2); s.part('pno',0,.70,.2); s.part('bs',33,.58,.05); s.part('dr',0,.58,.12,True); s.part('ld',0,.90,.25)
    H=A[:4]+A+A+B+A+A+B+A
    for i,c_ in enumerate(H):
        c0=ch(c_); t=i*4; r=c0[0]+(12 if c0[0]<36 else 0)
        for h,v,dn in((0,92,1),(1,70,1),(1.5,62,0),(2.5,76,0),(3,80,1),(3.5,62,0)):
            x=[r+12]+c0[1:]+[c0[1]+12]; x=x if dn else x[::-1][:4]
            for k,m in enumerate(x): s.n('gt',t+h+k*.018,m,.45,v,.004)
        for h,m,v in((0,r,100),(1.5,r,78),(2,r+7 if r<45 else r-5,92),(3.5,r,76)): s.n('bs',t+h,m,.45,v)
        if i>=12:
            for h in(1,2.5,3):
                for m in c0[1:]: s.n('pno',t+h,m,.5,72)
    groove(s,2,4,[(0,1,2,3)],(),[],(),HH,True,False)
    for x in(4,12,20,28,36,44,52): groove(s,x,x+8,[(0,2,2.5),(0,1.5,2)],(1,3),e8,(),RIDE if x in(20,44) else HH)
    s.sing('hm',a,4); s.sing('hm',a,12,98); s.sing('hm',b,20,98); s.sing('ld',c,28,96,False); s.sing('hm',a,36,98); s.sing('hm',b,44,102); s.sing('hm',a,52,100); s.sing('ld',a,52,62,False)
    return s.render()
if __name__=='__main__':
    for name in sys.argv[1:] or ('sax','handpan','harmonica'):
        y,dbg=globals()[name](); w=wave.open(f'rpbx-hold-{name}.wav','wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((y*32767*.9).astype('<i2').tobytes()); w.close()
        k=SR*6; print(name,round(len(y)/SR,1),'s peak',round(float(np.abs(y).max()),2),[round(float(20*np.log10(np.sqrt((y[i:i+k]**2).mean()))),1) for i in range(0,len(y)-k,k)],dbg)
