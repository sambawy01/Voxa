import sys,json,time; sys.path.insert(0,'../nano/onnxdir')
import numpy as np, soundfile as sf
from onnx_tts import OnnxTTS
from script import V,LINES
tts=OnnxTTS(folder='../nano/onnxdir',threads=3); SR=24000
out=[];tl=[];t=0.0;gap=np.zeros(int(.38*SR),np.float32)
for i,(who,text) in enumerate(LINES):
    a=np.asarray(tts(text,voice=V[who][0],seed=i),np.float32).reshape(-1)
    tl.append({'speaker':who,'text':text,'start':round(t,2),'end':round(t+len(a)/SR,2)})
    out+= [a,gap]; t+=len(a)/SR+len(gap)/SR; print(i,who,round(len(a)/SR,1),flush=True)
w=np.concatenate(out[:-1]); sf.write('episode.wav',w,SR); json.dump(tl,open('timeline.json','w'),indent=1)
print('total',round(len(w)/SR,1),'s')
