from screen import encoder,send,finish
from plan import *
import stage
from opener import plate
def attach(m):
 global im
 stage.im=m;im=m
def opening():
 v,w=encoder(destination('head.mp4'))
 picture=plate()[:,:,::-1].copy()
 for i in range(54):
  t=i/30
  z=1+.027*ease(t/.40)+.02*sat(t/1.8)+.008*math.sin((t-.42)*53)*sat(1-abs(t-.42)/.20)
  if t>1.58:z+=.063*sat((t-1.58)/.22)**2
  dx=12*math.exp(-abs(t-.414)*17)*math.cos((t-.41)*48)
  attach(picture.copy())
  for j in range(4):
   k=j*21
   ps=np.float32([(2040,773+k),(1830,747+k),(1629-k*.22,555+k),(1510,546+k*.80)])
   route=np.array([np.interp(np.linspace(0,3,141),np.arange(4),p)for p in ps.T]).T
   for a in (-.09,.57):
    u=(t-a-.029*j)/.41
    if 0<u<1:stream(route,u,'FFB330',.64)
  for a in (.409,1.18,1.32):
   q=(t-a)/.44
   if 0<q<1:
    m=im.copy()
    circle(1177,247,round(14+ease(q)*151),gold,3);glow(1177,247,224,'F1962A',.94)
    cv2.addWeighted(im,1-q,m,q,0,im)
  # A travelling highlight crosses the polished edge.
  if .44<t<1.12:
   crop=im[220:780,1150:1720]
   yy,xx=np.ogrid[:560,:570];p=(t-.44)*1350-136
   m=(np.maximum(0,1-np.abs(xx+.41*yy-p)/78)**2)*np.clip((crop[:,:,0].astype('float32')-120)/70,0,1)
   crop[:]=np.minimum(255,crop+m[:,:,None]*65)
  spot=curved((1177,247),(991,220),(887,34),(467,25))
  if t>.4:stream(spot,(t-.40)/.6,gold,.51)
  line((845,882),(845+round(ease((t-.16)/.61)*175),882),cyan,3)
  m=cv2.warpAffine(im,cv2.getRotationMatrix2D((1060,520),0,z)+np.float64([[0,0,0],[0,0,dx]]),(1920,1080),borderMode=cv2.BORDER_REFLECT)
  if i==25:cv2.imwrite('cover_final.jpg',m,[1,96])
  send(v,w,m)
 finish(v,w)

if __name__=='__main__':
 from PIL import Image
 img=Image.fromarray(plate())
 img.save(D/'主控实录版·横版封面.jpg',quality=97,subsampling=0)
 img.resize((1152,648),Image.Resampling.LANCZOS).save('checktitle.jpg',quality=94)
 opening()
