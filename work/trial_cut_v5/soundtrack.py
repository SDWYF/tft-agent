from plan import *
import soundfile as sf,concurrent.futures
sr=48000
def trans(data,rate):
 if rate==1:return data
 chain=','.join(['atempo=2']*int(math.log2(rate)))
 return np.frombuffer(sp.check_output(['ffmpeg','-v','error','-f','f32le','-ar','48000','-ac','2','-i','-','-af',chain,'-f','f32le','-'],input=data.astype('<f4').tobytes()),'<f4').reshape(-1,2)
def ramp(z,k=780,l=780):
 z[:k]*=np.linspace(0,1,k)[:,None];z[-l:]*=np.linspace(1,0,l)[:,None]
 return z
def part(entry):
 a,b,v,i,j=entry;L=(j-i)*1600
 z=trans(music[a*1600:b*1600+13500],v)[:L];x=np.zeros((L,2),np.float32);x[:len(z)]=z
 g={1:1,2:.83,4:.63,8:.43}[v]
 w=min(680,len(x)//3)
 return i*1600,ramp(x,w,w)*g
if __name__=='__main__':
 music=np.frombuffer(sp.check_output(['ffmpeg','-v','error','-i',str(src),'-vn','-ar','48000','-ac','2','-f','s16le','-']),'<i2').reshape(-1,2).astype('float32')/32768
 mix=np.zeros(((n+594)*1600,2),np.float32)
 gain=min(2.9,.064/np.sqrt(np.mean(music**2)))
 with concurrent.futures.ThreadPoolExecutor(4) as pool:
  for i,z in pool.map(part,edl):
   j=i+54*1600;mix[j:j+len(z)]=z*gain
 sfx,rate0=sf.read(next(Path().glob('music-*.wav')),dtype='float32')
 assert rate0==sr and len(sfx)==86400
 # Accelerate into the first frame, land on the mechanical impact.
 mix[:86400]=sfx*1.09
 mix[:86400]+=ramp(music[round(11.7*sr):round(13.5*sr)].copy(),1300,600)*1.2
 def overlay(at,clip,level=1):
  i=round(at*sr);mix[i:i+len(clip)]+=clip*level
 # Reuse just the isolated clicks on a few matching input confirmations.
 click=ramp(sfx[round(sr*1.155):round(sr*1.29)].copy(),100,400)
 for a in (30.01,40.8,202.81,388.37,787.95,1038.42,1536,1781.2,1869):
  overlay(T(a)+1.8-.03,click,.31)
 end=(n+54)/30
 # The replay uses the original game process audio from the illustrated action.
 start=round(634.4*sr)
 mix[(n+54)*1600:]=ramp(music[start:start+18*sr].copy(),9000,22000)*gain*.73
 for a in (2.06,5.35,9.98,12.2,15.84,16.36):overlay(end+a,click,.33)
 overlay(end+12.37,sfx[:round(.65*sr)],.28)
 mix[(n+54)*1600-24000:(n+54)*1600]*=np.linspace(1,0,24000)[:,None]
 mix=np.tanh(mix)*.93
 sf.write(destination('full.wav'),mix,sr)
 print('length,peak',len(mix)/sr,np.max(abs(mix)))
