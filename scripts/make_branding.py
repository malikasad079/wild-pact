from PIL import Image, ImageDraw, ImageFont, ImageFilter
import math, random
random.seed(7)
F="/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf"; FB="/usr/share/fonts/opentype/inter/Inter-Bold.otf"
GOLD=(255,206,84); OUT="/mnt/project-files/wild-pact/branding/"

def sky(w,h,top,bot):
    im=Image.new("RGB",(w,h)); d=ImageDraw.Draw(im)
    for y in range(h):
        t=y/h; d.line([(0,y),(w,y)],fill=tuple(int(top[i]+(bot[i]-top[i])*t) for i in range(3)))
    return im

def acacia(d,x,base,s,col):
    d.polygon([(x-6*s,base),(x-3*s,base-60*s),(x+3*s,base-60*s),(x+6*s,base)],fill=col)
    for dx in (-30,30):
        d.line([(x,base-55*s),(x+dx*s,base-85*s)],fill=col,width=int(5*s))
    d.ellipse([x-95*s,base-110*s,x+95*s,base-78*s],fill=col)
    d.ellipse([x-60*s,base-122*s,x+70*s,base-92*s],fill=col)

def paw(d,cx,cy,s,col):
    d.ellipse([cx-78*s,cy-24*s,cx+78*s,cy+104*s],fill=col)
    for (x,y,r) in [(-92,-38,0),(-34,-84,0),(34,-84,0),(92,-38,0)]:
        d.ellipse([cx+(x-30)*s,cy+(y-41)*s,cx+(x+30)*s,cy+(y+41)*s],fill=col)

def giraffe(d,x,base,s,col):
    d.polygon([(x,base-90*s),(x+70*s,base-95*s),(x+75*s,base-70*s),(x,base-65*s)],fill=col)  # body
    for lx in (5,20,55,68): d.line([(x+lx*s,base-68*s),(x+lx*s,base)],fill=col,width=int(5*s))
    d.polygon([(x+60*s,base-92*s),(x+95*s,base-190*s),(x+106*s,base-186*s),(x+76*s,base-80*s)],fill=col)  # neck
    d.polygon([(x+92*s,base-196*s),(x+125*s,base-185*s),(x+122*s,base-176*s),(x+100*s,base-178*s)],fill=col)  # head

def elephant(d,x,base,s,col):
    d.ellipse([x,base-110*s,x+150*s,base-35*s],fill=col)
    for lx in (12,40,100,128): d.rectangle([x+lx*s,base-60*s,x+(lx+18)*s,base],fill=col)
    d.ellipse([x+125*s,base-120*s,x+185*s,base-60*s],fill=col)
    d.polygon([(x+170*s,base-80*s),(x+190*s,base-75*s),(x+195*s,base-10*s),(x+182*s,base-8*s)],fill=col)

def scene(w,h,horizon,s):
    im=sky(w,h,(32,10,40),(255,140,40))
    d=ImageDraw.Draw(im)
    sun=Image.new("RGBA",(w,h),(0,0,0,0)); sd=ImageDraw.Draw(sun)
    r=int(210*s); cx=int(w*0.62)
    for k in range(10,0,-1):
        sd.ellipse([cx-r*k/5,horizon-r*k/5-40*s,cx+r*k/5,horizon+r*k/5-40*s],fill=(255,200,90,int(14*(11-k)/1)))
    sd.ellipse([cx-r,horizon-r-40*s,cx+r,horizon+r-40*s],fill=(255,214,120,255))
    im.paste(sun.filter(ImageFilter.GaussianBlur(6)),(0,0),sun.filter(ImageFilter.GaussianBlur(6)))
    d=ImageDraw.Draw(im); C=(14,6,10)
    d.rectangle([0,horizon,w,h],fill=C)
    for x in range(0,w,6): d.line([(x,horizon),(x+random.randint(-4,4),horizon-random.randint(4,18)*s)],fill=C,width=3)
    return im,d,C

# banner 2560x1440, safe area 1546x423 centred
w,h=2560,1440; im,d,C=scene(w,h,930,1.6)
acacia(d,330,935,2.4,C); acacia(d,2260,935,1.8,C)

ov=Image.new("RGBA",(w,h),(0,0,0,0)); od=ImageDraw.Draw(ov)
od.rounded_rectangle([507,500,2053,940],60,fill=(0,0,0,0))
d=ImageDraw.Draw(im)
f=ImageFont.truetype(F,190); f2=ImageFont.truetype(FB,62)
for txt,fy,font,col in [("WILD PACT",520,f,(255,255,255)),("Real animals. Real alliances. Real hunts.",745,f2,GOLD)]:
    tw=d.textlength(txt,font=font); d.text(((w-tw)/2,fy),txt,font=font,fill=col,stroke_width=8 if font==f else 4,stroke_fill=(20,8,12))
f3=ImageFont.truetype(FB,46); t3="NEW SHORTS DAILY  •  LONG VIDEOS SUN & TUE"
d.text(((w-d.textlength(t3,font=f3))/2,1000),t3,font=f3,fill=(255,255,255))
im.save(OUT+"banner_2560x1440.png")

# logo 800x800
s=800; lg=sky(s,s,(255,150,40),(40,10,30)); d=ImageDraw.Draw(lg)
mask=Image.new("L",(s,s),0)
paw(d,400,250,1.0,(20,8,12))
f=ImageFont.truetype(F,135)
for txt,y,col in [("WILD",380,(255,255,255)),("PACT",520,GOLD)]:
    tw=d.textlength(txt,font=f); d.text(((s-tw)/2,y),txt,font=f,fill=col,stroke_width=8,stroke_fill=(20,8,12))
lg.save(OUT+"logo_800.png")
# watermark 150x150
lg.resize((150,150),Image.LANCZOS).save(OUT+"watermark_150.png")
print("done")
