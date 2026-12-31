"""Build reviewer-only detail strips after the unmodified inputs have been fixed."""
if __package__:
    from .frames import *
else:
    from frames import *
def quick(rows):
    h=len(rows)*104
    canvas=np.full((h,1100,3),19,np.uint8)
    for i,r in enumerate(rows):
        f=load(DIR/'frames'/(r['id']+'.png'))
        y=i*104
        cv2.putText(canvas,r['id'],(2,y+20),0,.56,(80,225,255),1,cv2.LINE_AA)
        cv2.putText(canvas,r['part']+str(r['time_s']),(2,y+50),0,.48,(255,255,255),1,cv2.LINE_AA)
        for x,y0,x1,y1,xx,yy in [(318,0,376,20,70,0),(115,386,212,410,70,49),(396,386,453,406,271,0)]:
            a=cv2.resize(f[y0:y1,x:x1],None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
            canvas[y+yy:y+yy+a.shape[0],xx:xx+a.shape[1]]=a
        for j in range(8):
            yy,xx=divmod(j,2)
            patch=f[79+j*31:102+j*31,779:825]
            canvas[y+yy*23:y+yy*23+23,385+47*xx:431+47*xx]=patch
        canvas[y:y+74,489:948]=f[406:480,208:667]
        canvas[y+74:y+98,489:948]=f[325:349,188:647]
        canvas[y:y+76,951:1089]=cv2.resize(f[55:219,271:570],(138,76),interpolation=cv2.INTER_AREA)
        cv2.line(canvas,(0,y+102),(1099,y+102),(120,120,120))
    img(TMP/('hud_'+rows[0]['part']+'.png'),canvas)
def shop(rows,order):
    grid=np.zeros((len(rows)*112,1240,3),np.uint8)
    for i,(r,f) in enumerate(rows):
        y=112*i
        cv2.putText(grid,r,(1,y+40),0,.54,(80,225,255),1,cv2.LINE_AA)
        grid[y:y+108,72:1224]=cv2.resize(f[444:480,210:658],(1152,108),interpolation=cv2.INTER_CUBIC)
    img(TMP/f'shop_{order}.png',grid)
def byid(ids):
    return [(id,load(DIR/'frames'/(id+'.png'))) for id in ids]
if __name__=='__main__':
    if len(sys.argv)>1:
        shop(byid(sys.argv[2:]),sys.argv[1])
    else:
        ls=read(DIR/'frames.json')
        for i in range(3):quick(ls[14*i:14*i+14])
