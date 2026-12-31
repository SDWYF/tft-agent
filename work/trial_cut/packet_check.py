from timeline import *
import hashlib
def hashes(p,stream):
 args=['ffprobe','-v','error','-select_streams',stream,'-show_packets','-show_entries','packet=pts_time,data_hash','-show_data_hash','sha256','-of','csv=p=0',str(p)]
 t=sp.check_output(args).decode('utf8').splitlines()
 return [l.split('SHA256:')[-1] for l in t if 'SHA256:' in l]
v1=hashes(out,'v:0');v2=hashes('complete.mp4','v:0')
a1=hashes(out,'a:0');a2=hashes('complete.mp4','a:0')
print(len(v1),len(v2),len(a1),len(a2))
print('same video before tail',v1[:34500]==v2[:34500], 'same audio',a1==a2)
print('differences',[(i) for i,(a,b) in enumerate(zip(v1[:34500],v2[:34500])) if a!=b][:25])
res={'原版视频包数':len(v1),'交付版视频包数':len(v2),'末段起点帧':34500,'前段视频包一致数':sum(x==y for x,y in zip(v1[:34500],v2[:34500])),'音轨一致':a1==a2}
js('合并核对.json',res)
