"""Convert visible video pixels to the coordinates of one verified planar layer.

Local and optional. Both JPEGs stay in memory. No screen coordinates, OCR,
depth assumptions, or remembered transforms are used for subsequent touches.
"""
import math
import sys
from pathlib import Path
import struct
import time

class Unmatched(Exception):
    """A visual correspondence could not be established safely."""

# A private installation may carry libraries for the local interpreter.
_extra = Path(__file__).resolve().parent / '.vision'
try:
    if _extra.is_dir():
        sys.path.insert(0, str(_extra))
    import cv2 as cv
    import numpy as np
    cv.setNumThreads(3)
    available = hasattr(cv, 'SIFT_create')
except (ImportError, OSError, AttributeError):
    available = False
finally:
    if str(_extra) in sys.path:sys.path.remove(str(_extra))

def _check_size(b):
    if not isinstance(b,bytes) or not b.startswith(b'\xff\xd8') or not b.endswith(b'\xff\xd9'):
        raise Unmatched('预览不是完整的 JPEG')
    # Bound dimensions before asking the decoder for a pixel buffer.
    p=2
    while p+8<len(b) and b[p]==255:
        if b[p+1]==255:
            p+=1
            continue
        n=int.from_bytes(b[p+2:p+4],'big')
        if n<2 or p+2+n>len(b):break
        if b[p+1] in (192,193,194):
            h,w=struct.unpack_from('>HH',b,p+5)
            if 64<=w<=2048 and 64<=h<=2048 and w*h<=2400000:return w,h
            raise Unmatched('画面尺寸超出支持范围')
        p+=2+n
    raise Unmatched('无法读取画面尺寸')

def _decode(b):
    w,h=_check_size(b)
    a=cv.imdecode(np.frombuffer(b,np.uint8),cv.IMREAD_GRAYSCALE|cv.IMREAD_IGNORE_ORIENTATION)
    if a is None or a.shape!=(h,w):raise Unmatched('画面解码失败')
    return a

def _features(a,edge):
    h,w=a.shape
    ratio=min(1.,edge/max(w,h))
    small=cv.resize(a,None,fx=ratio,fy=ratio,interpolation=cv.INTER_AREA) if ratio<1 else a
    # Video compression and oblique projection soften small text.
    key,desc=cv.SIFT_create(nfeatures=2300,contrastThreshold=.024,edgeThreshold=12).detectAndCompute(small,None)
    if desc is None or len(key)<12:raise Unmatched('画面特征不足，请靠近或展开窗口')
    loc=np.float32([k.pt for k in key])*np.float32([w/small.shape[1],h/small.shape[0]])
    desc=np.sqrt(desc/(desc.sum(axis=1,keepdims=True)+1e-8))
    return loc,desc

def _project(pts,m):
    return cv.perspectiveTransform(np.asarray(pts,np.float32).reshape(1,-1,2),m)[0]

def _fit(u,v,w,h):
    if len(u)<12:return None
    H,mask=cv.findHomography(u,v,cv.RANSAC,3.4,maxIters=2400,confidence=.997)
    if H is None or mask is None or not np.isfinite(H).all():return None
    use=mask.ravel().astype(bool)
    a,b=u[use],v[use]
    if len(a)<12 or len(np.unique(np.rint(b/3),axis=0))<10:return None
    if cv.contourArea(cv.convexHull(a))<.035*w*h:return None
    if cv.contourArea(cv.convexHull(b))<1100:return None
    corners=_project([[0,0],[w,0],[w,h],[0,h]],H)
    if not np.isfinite(corners).all() or not cv.isContourConvex(corners):return None
    if cv.contourArea(corners,oriented=True)<6000:return None
    scale=np.linalg.norm(corners-np.roll(corners,-1,axis=0),axis=1)/[w,h,w,h]
    if scale.min()<.055 or scale.max()>5 or scale.max()>scale.min()*3.3:return None
    errs=np.linalg.norm(_project(a,H)-b,axis=1)
    if np.median(errs)>1.65 or np.quantile(errs,.9)>3.2:return None
    return H,use,cv.convexHull(b),corners

def _local(layer,view,x,y,inv):
    # Compare the exact neighbourhood in both images, including the centre.
    # Only compare valid pixels from the projected layer. Small residual
    # registration errors and different JPEG quality need a little tolerance.
    gx,gy=np.meshgrid(np.arange(-35,36,dtype=np.float32)+x,np.arange(-35,36,dtype=np.float32)+y)
    uv=_project(np.dstack((gx,gy)),inv).reshape(71,71,2)
    u,v=uv[:,:,0],uv[:,:,1]
    valid=(gx>=1)&(gy>=1)&(gx<view.shape[1]-1)&(gy<view.shape[0]-1)&(u>=2)&(v>=2)&(u<layer.shape[1]-2)&(v<layer.shape[0]-2)
    if valid.sum()<1900:raise Unmatched('点位太靠近画面边缘')
    a=cv.remap(layer,uv,None,cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
    b=cv.remap(view,gx,gy,cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
    a=cv.GaussianBlur(a,(5,5),1.1).astype(np.float32)
    b=cv.GaussianBlur(b,(5,5),1.1).astype(np.float32)
    # Estimate a small translation to absorb a few pixels of lens distortion.
    mask=(valid[4:-4,4:-4]*255).astype(np.uint8)
    score=cv.matchTemplate(b,a[4:-4,4:-4],cv.TM_CCORR_NORMED,mask=mask)
    _,_,_,peak=cv.minMaxLoc(np.nan_to_num(score,nan=0.,posinf=0.,neginf=0.))
    ax,ay=peak
    aa=a[4:-4,4:-4];bb=b[ay:ay+63,ax:ax+63]
    ok=valid[4:-4,4:-4]
    for radius in (30,12):
        region=np.s_[31-radius:32+radius,31-radius:32+radius]
        m=ok[region]
        va=aa[region][m];vb=bb[region][m]
        if len(va)<200:raise Unmatched('目标超出可验证区域')
        error=float(np.mean(np.abs(va-vb)))
        da=va-va.mean();db=vb-vb.mean()
        corr=float(da@db)/max(1.,float(np.linalg.norm(da)*np.linalg.norm(db)))
        if (radius==30 and (min(va.std(),vb.std())<5 or corr<.55 or error>44)) or (
                radius==12 and (error>45 or (min(va.std(),vb.std())>15 and corr<.24 and error>19))):
            raise Unmatched('点位被遮挡或内容已变化，请对准可见控件')

def _locate(layer,view,points):
    h,w=layer.shape
    vh,vw=view.shape
    left,dl=_features(layer,880)
    right,dr=_features(view,1440)
    # Match in the video -> window direction so a second visible copy of
    # the same image can be detected instead of selecting one at random.
    matcher=cv.BFMatcher(cv.NORM_L2)
    pairs=[(m.trainIdx,m.queryIdx) for m,n in matcher.knnMatch(dr,dl,k=2)
           if m.distance<.77*n.distance and m.distance<.58]
    if len(pairs)<12:raise Unmatched('没有识别到焦点窗口，请正对窗口并保持画面清晰')
    l,r=zip(*pairs)
    u,v=left[list(l)],right[list(r)]
    fit=_fit(u,v,w,h)
    if fit is None:raise Unmatched('窗口匹配不稳定，请靠近窗口或换到清晰的控件')
    H,used,hull,quad=fit
    if used.sum()<.23*len(u):raise Unmatched('画面里有太多相似区域')
    outside=np.flatnonzero(~used)
    if len(outside)>=12:
        other=_fit(u[outside],v[outside],w,h)
        if other is not None and np.linalg.norm(other[3]-quad,axis=1).mean()>15:
            raise Unmatched('发现多个相似窗口，请移开重复画面')
    inv=np.linalg.inv(H)
    locations=[]
    for x,y in points:
        q=(float(x*vw),float(y*vh))
        if cv.pointPolygonTest(quad,q,True)<3:raise Unmatched('点位不在当前焦点窗口内')
        if cv.pointPolygonTest(hull,q,True)<-min(26.,math.sqrt(cv.contourArea(quad))*.06):
            raise Unmatched('点位附近缺乏可靠的定位特征')
        mapped=_project([q],inv)[0]
        norm=float(mapped[0]/w),float(mapped[1]/h)
        if not all(.004<n<.996 for n in norm):raise Unmatched('点位在窗口边缘')
        _local(layer,view,q[0],q[1],inv)
        locations.append(norm)
    return locations

def locate(layer_jpeg,video_jpeg,points):
    if not available:raise Unmatched('Mac 未安装本地点按组件')
    if not points or not all(math.isfinite(z) and 0<=z<=1 for pt in points for z in pt):
        raise Unmatched('点位无效')
    try:
        return _locate(_decode(layer_jpeg),_decode(video_jpeg),points)
    except (cv.error,np.linalg.LinAlgError,IndexError,ValueError,OverflowError) as exc:
        raise Unmatched('画面对齐失败，请重新选择点位') from exc
