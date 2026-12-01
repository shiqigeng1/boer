"""Bounded OCR retry for tilted scanned pages, with evidence in original page coordinates."""
import math
import statistics
import subprocess
import time
from pathlib import Path


def hidden_overlay(pdf, page, run, timeout):
    """Identify a hidden-only Poppler text layer on a page already known to contain a scan."""
    until = time.monotonic() + timeout
    args = ["pdftohtml", "-f", page, "-l", page, "-xml", "-stdout", "-i", "-zoom", "1"]
    try:
        if b"<text " in run([*args,pdf],timeout):
            return False
        return b"<text " in run([*args,"-hidden",pdf],max(.1,until-time.monotonic()))
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return False


def skew_angle(gray, image_ops, image_type):
    # The projection of dark print on horizontal rows is most uneven when upright.
    thumb = gray.copy()
    thumb.thumbnail((720, 920))
    thumb = image_ops.autocontrast(thumb, cutoff=1)
    hist = thumb.histogram()
    total = sum(hist)
    if not total:
        return 0, 0
    cutoff = 0
    ink = 0
    for cutoff, count in enumerate(hist):
        ink += count
        if ink >= .15 * total:
            break
    binary = thumb.point(lambda x: 255 if x < min(196,max(70,cutoff)) else 0)
    # Remove corners before scoring to avoid border shadows deciding the tilt.
    w,h = binary.size
    binary = binary.crop((w//12,h//12,w-w//12,h-h//12))
    def score(angle):
        rot = binary.rotate(angle, resample=image_type.Resampling.NEAREST, fillcolor=0)
        vals = list(rot.resize((1,rot.height),image_type.Resampling.BOX).getdata())
        return sum((b-a)**2 for a,b in zip(vals,vals[1:])) / max(1,sum(vals))
    coarse = {a:score(a) for a in range(-10,11,2)}
    peak = max(coarse,key=coarse.get)
    fine = {peak+d/4:score(peak+d/4) for d in range(-5,6)}
    best = max(fine,key=fine.get)
    gain = fine[best]/max(coarse[0],.001)
    return (best if abs(best)>=.75 and gain>=1.24 else 0),round(gain,2)


def confidence(lines):
    words = [w for ln in lines for w in ln["words"] if w["text"].strip()]
    if not words:
        return 0,0,0
    cs = [w.get("confidence",0) for w in words]
    return sum(c>=75 for c in cs),len(words),statistics.median(cs)


def restore(lines, size, old_pixels, new_pixels, angle):
    ow,oh=old_pixels
    nw,nh=new_pixels
    sx,sy=size[0]/ow,size[1]/oh
    cos,sin=math.cos(math.radians(angle)),math.sin(math.radians(angle))
    def box(b):
        points=[]
        for x in (b[0],b[2]):
            for y in (b[1],b[3]):
                dx,dy=x/sx-nw/2,y/sy-nh/2
                points.append(((cos*dx-sin*dy+ow/2)*sx,(sin*dx+cos*dy+oh/2)*sy))
        xs,ys=zip(*points)
        def clamp(v,maximum):
            return round(min(maximum,max(0,v)),2)
        return [clamp(min(xs),size[0]),clamp(min(ys),size[1]),
                clamp(max(xs),size[0]),clamp(max(ys),size[1])]
    for line in lines:
        for w in line["words"]:
            w["bbox"]=box(w["bbox"])
        boxes=[w["bbox"] for w in line["words"]]
        line["bbox"]=[min(b[0] for b in boxes),min(b[1] for b in boxes),
                      max(b[2] for b in boxes),max(b[3] for b in boxes)]


def recognize_scan(path, size, langs, mode, timeout, recognize):
    deadline=time.monotonic()+timeout
    lines,meta=recognize(path,size,langs,mode,timeout)
    high,count,median=confidence(lines)
    if deadline-time.monotonic()<3:
        return lines,meta
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return lines,meta
    if not hasattr(Image, "Resampling"):
        return lines,meta
    try:
        with Image.open(path) as source:
            if source.width*source.height>16000000:
                return lines,meta
            gray=source.convert("L")
        angle,gain=skew_angle(gray,ImageOps,Image)
        meta["quality_check"]={"deskew_degrees":angle,"projection_gain":gain,
                               "first_pass_high_confidence":high,"selected":"original"}
        if not angle and (count<4 or (median>=80 and high>=.70*count)):
            return lines,meta
        if deadline-time.monotonic()<3:
            return lines,meta
        fixed=ImageOps.autocontrast(gray,cutoff=.4)
        if angle:
            fixed=fixed.rotate(angle,resample=Image.Resampling.BICUBIC,expand=True,fillcolor=255)
        dest=Path(path).with_name("corrected-scan.png")
        fixed.save(dest)
        nw,nh=fixed.size
        projected=[size[0]*nw/gray.width,size[1]*nh/gray.height]
        alternate,alt_meta=recognize(dest,projected,langs,mode,max(.1,deadline-time.monotonic()))
        ah,ac,am=confidence(alternate)
        quality=meta["quality_check"]
        quality["retry_high_confidence"]=ah
        # Avoid selecting confident hallucinations merely because there are more words.
        if (ah>high+max(2,.035*high) and am>=median-3 and ac>=.84*count):
            restore(alternate,size,gray.size,fixed.size,angle)
            quality["selected"]="deskew_contrast" if angle else "contrast"
            alt_meta["quality_check"]=quality
            alt_meta["source_raster_px"]=list(gray.size)
            return alternate,alt_meta
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        meta.setdefault("quality_check",{})["retry_issue"]=type(exc).__name__
    return lines,meta
