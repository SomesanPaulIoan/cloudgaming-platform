"""Detect relative-input reactions in the dedicated X11 fullscreen surface."""
import ctypes as c
import json
import statistics
import time
import sys

x=c.CDLL('libX11.so.6')
xt=c.CDLL('libXtst.so.6')
def declare(lib,name,result,*args):
    fn=getattr(lib,name)
    fn.restype=result
    fn.argtypes=args
    return fn
ptr=c.c_void_p
integer=c.c_int
ulong=c.c_ulong
open_display=declare(x,'XOpenDisplay',ptr,c.c_char_p)
root_window=declare(x,'XDefaultRootWindow',ulong,ptr)
image=declare(x,'XGetImage',ptr,ptr,ulong,integer,integer,c.c_uint,c.c_uint,ulong,integer)
pixel=declare(x,'XGetPixel',ulong,ptr,integer,integer)
destroy=declare(x,'XDestroyImage',integer,ptr)
sync=declare(x,'XSync',integer,ptr,integer)
move=declare(xt,'XTestFakeRelativeMotionEvent',integer,ptr,integer,integer,ulong)
d=open_display(None)
assert d
root=root_window(d)
def sample():
    values=[]
    for x0,y0 in ((450,430),(850,455),(1130,490),(1370,495),(710,665)):
        frame=image(d,root,x0,y0,48,16,2**64-1,2)
        assert frame
        try:
            values.extend((pixel(frame,i,j) >>8) & 255 for i in range(0,48,4) for j in range(0,16,4))
        finally:
            destroy(frame)
    return values
def distance(a,b):
    return statistics.mean(abs(x-y) for x,y in zip(a,b))
for trial in range(int(sys.argv[1])):
    base=sample()
    control=[]
    for _ in range(9):
        time.sleep(0.008)
        control.append(distance(base,sample()))
    baseline=sample()
    start=time.monotonic_ns()
    move(d,80 if trial%2==0 else -80,0,0)
    sync(d,0)
    samples=[]
    while (time.monotonic_ns()-start)<400_000_000:
        observed=sample()
        samples.append(((time.monotonic_ns()-start)/1e6,distance(baseline,observed)))
        time.sleep(.0065)
    threshold=max(9,max(control)+4)
    onset=next((a[0] for a,b in zip(samples,samples[1:]) if a[1]>threshold and b[1]>threshold),None)
    print(json.dumps({'trial':trial,'onsetMs':onset,'threshold':threshold,'maxBaseline':max(control),'peak':max(y for _,y in samples)}),flush=True)
    time.sleep(.20)
