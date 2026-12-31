from timeline import *
from focus import windows
target=out.with_name('云顶之弈·四智能体五星通关·聚焦版.mp4')
if __name__=='__main__':
 trial='--test' in sys.argv
 mapping=read("映射.json")
 assert [(l,h) for k,l,h in mapping]==windows
 expression='N+'+str(mapping[-1][1]-mapping[-1][0])
 for i in reversed(range(len(mapping)-1)):
  offset,lo,hi=mapping[i]
  expression=f'if(lt(N,{mapping[i+1][0]}),N+{lo-offset},{expression})'
 enabled='+'.join(f'between(n,{l},{h-1})' for k,l,h in mapping)
 g='[0:v]'+select(30*106 if trial else 59360)+',ass=图层.ass,setsar=1[play];[2:v]format=yuva420p,fade=t=out:st=2.97:d=0.43:alpha=1[art];[play][art]overlay=eof_action=pass:repeatlast=0:shortest=0,setsar=1[main];'
 g+=f"[4:v]settb=1/30,setpts='{expression}',setsar=1[zooms];[main][zooms]overlay=enable='{enabled}':eof_action=pass:repeatlast=0:shortest=0,setsar=1[m];"
 g+=('[m]null[v]' if trial else '[3:v]setsar=1[tail];[m][tail]concat=n=2:v=1:a=0[v]')
 args=['ffmpeg','-v','error','-y','-threads','6','-filter_complex_threads','4','-i',str(src),'-i',str(out),'-i','intro.mp4','-i','outro.mp4','-threads','3','-i','focus.mp4']
 args+=['-filter_complex',g,'-map','[v]','-map','1:a:0','-c:v','h264_nvenc','-preset','p4','-rc','vbr','-cq','18','-b:v','12M','-maxrate','24M','-bufsize','30M','-g','60','-bf','3','-pix_fmt','yuv420p','-r','30','-c:a','copy','-shortest','-movflags','+faststart','-progress','聚焦编码.log','fx_test.mp4' if trial else str(target)]
 print(target,flush=True);sp.run(args,check=True)
