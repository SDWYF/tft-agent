from assemble import *
import concurrent.futures as cf
def single(j):
 start,stop=j
 coords=read('positions.json')
 with av.open(str(movie))as v:
  stream=v.streams.video[0];stream.thread_count=3
  v.seek(int(start/30/stream.time_base),stream=stream)
  locs=0;hot=[];blacks=[];check=start
  for frm in v.decode(stream):
   tt=frm.pts*float(stream.time_base)*30;i=round(tt)
   if i<start:continue
   if i>=stop:break
   assert abs(tt-i)<.01 and i==check,(tt,i,check)
   check+=1
   p=frm.planes[0];a=np.frombuffer(p,dtype=np.uint8,count=p.line_size*1080).reshape(1080,-1)[:,:1920]
   if a[::19,::19].max()<46:blacks.append(i)
   k=i-54
   if 0<=k<n and coords[k]:
    x,y=coords[k];locs+=1
    roi=a[max(0,round((y+1)*47/60)):round((y+22)*47/60),round((x+1)*47/60):round((x+120)*47/60)]
    if roi.mean()>85:
     if not ((x+130)*47/60>=1110 and x*47/60<=1290 and (y+22)*47/60>=36 and y*47/60<=97):hot.append(i)
 assert check==stop
 return [stop-start,locs,hot,blacks]
if __name__=='__main__':
 info=probe(movie);print(info,flush=True)
 assert int(info['streams'][0]['nb_frames'])==n+294
 assert abs(float(info['streams'][0]['duration'])-float(info['streams'][1]['duration']))<.03
 assert all(all(r==6 for r in rate[bisect.bisect_left(frames,b):bisect.bisect_left(frames,c)])for a,b,c in bd)
 coords=sum([read(f'loc{i:02}.json')for i,a,b in jobs],[])
 dump('positions.json',coords)
 ls=[(i,min(n+294,i+3600))for i in range(0,n+294,3600)]
 with cf.ProcessPoolExecutor(4) as pool:
  futures=[pool.submit(single,x)for x in ls]
  sp.run(['ffmpeg','-v','error','-xerror','-i',str(movie),'-vn','-f','null','-'],check=True)
  results=[f.result()for f in futures]
 rep=dict(媒体=info,完整解码帧数=sum(z[0]for z in results),昵称坐标检查数=sum(z[1]for z in results),额外亮区=sum([z[2]for z in results],[]),暗场候选=sum([z[3]for z in results],[]),音频解码='通过',视频时码='通过',战斗六倍速关数=len(rounds),开头秒=1.8,片尾秒=8,决策字幕数=len(demo.ii),主控栏事件数=len(demo.tt),通信次数=len(events),标记目标=len(cues))
 dump('交付复核.json',rep);print(rep,flush=True)
