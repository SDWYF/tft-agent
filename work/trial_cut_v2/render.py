from overlay import *
def build():
 mask();decor()
 save('图层.ass','\n'.join(lines)+'\n')
if __name__=='__main__':
 build()
 trial='--test' in sys.argv
 fname='test.mp4' if trial else str(out)
 # Loading frame under the animated intro. The rest of the match stays continuous.
 g='[0:v]'+select(30*106 if trial else 59360)+',ass=图层.ass,setsar=1[play];[2:v]format=yuva420p,fade=t=out:st=2.97:d=0.43:alpha=1[art];[play][art]overlay=eof_action=pass:repeatlast=0:shortest=0,setsar=1[m];'
 g+=('[m]null[v]' if trial else '[3:v]setsar=1[tail];[m][tail]concat=n=2:v=1:a=0[v]')
 args=['ffmpeg','-v','error','-y','-threads','6','-filter_complex_threads','4','-i',str(src),'-i','mix.wav','-i','intro.mp4']
 if not trial:args+=['-i','outro.mp4']
 args+=['-filter_complex',g,'-map','[v]','-map','1:a:0','-c:v','h264_nvenc','-preset','p4','-rc','vbr','-cq','18','-b:v','12M','-maxrate','24M','-bufsize','30M','-g','60','-bf','3','-pix_fmt','yuv420p','-r','30','-c:a','aac','-b:a','224k','-ar','48000','-shortest','-movflags','+faststart','-progress','编码进度.log',fname]
 print(fname,flush=True);sp.run(args,check=True)
