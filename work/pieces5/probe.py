from vision.frames import *
from orders.board_vision import detect
from orders.engine import UNITS
WORK=ROOT/"work/pieces5"
def readf(c,t):
    return next(get(c,[t]))[2]
def panels(points,dest="p.png"):
    rows=[]
    for c,t in points:
        f=readf(c,t)
        loc,off=detect(f)
        ss=sorted(loc,key=lambda k: (k.startswith("b"), k))
        strips=[]
        for k in ss:
            x,y=loc[k]
            tile=np.zeros((70,62,3),np.uint8)
            tile[14:] = f[y-3:y+53,x-31:x+31]
            cv2.putText(tile,k,(2,11),0,.4,(255,255,255),1,cv2.LINE_AA)
            strips.append(tile)
        row=np.zeros((80,800,3),np.uint8)
        cv2.putText(row,f"{c} {t}",(0,42),0,.42,(200,215,240),1,cv2.LINE_AA)
        if strips:
            m=np.hstack(strips[:11])
            row[:70,80:80+m.shape[1]]=m
        rows.append(row)
    img(WORK/dest,np.vstack(rows))
def seq(c,start,end,step=1):
    cap=cv2.VideoCapture(str(DIR/'sources'/(SOURCES[c]+'.mp4')))
    cap.set(cv2.CAP_PROP_POS_MSEC,1000*start)
    i=-1
    while cap.grab():
        t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
        if t>end:break
        i+=1
        if i%step==0:yield round(t,3),cap.retrieve()[1]
    cap.release()