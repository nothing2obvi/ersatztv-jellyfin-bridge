import array,json,math,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from bridge import Bridge,TransportStart,handler

def run(args):return subprocess.check_output(args,stderr=subprocess.PIPE)
def probe(path,*args):return json.loads(run(['ffprobe','-v','quiet',*args,'-of','json',str(path)]))
def sync(path):
 times=probe(path,'-select_streams','v:0','-show_frames','-show_entries','frame=best_effort_timestamp_time')['frames']
 pixels=run(['ffmpeg','-v','error','-i',str(path),'-vf','scale=1:1,format=gray','-f','rawvideo','-'])
 flashes=[];high=False
 for p,t in zip(pixels,times):
  if p>180 and not high:flashes.append(float(t['best_effort_timestamp_time']))
  high=p>180
 pcm=array.array('h');pcm.frombytes(run(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar','48000','-f','s16le','-']))
 start=float(probe(path,'-show_streams')['streams'][1]['start_time']);tones=[];high=False
 for n in range(0,len(pcm)-48,48):
  loud=sum(x*x for x in pcm[n:n+48])/48>(32768*.15)**2
  if loud and not high:tones.append(start+n/48000)
  high=loud
 delta=[min(abs(t-f) for t in tones)*1000 for f in flashes]
 assert len(delta)>=3 and max(delta)<=1.000001,dict(flashes=flashes,tones=tones,delta=delta)
 return max(delta)

class Joining(unittest.TestCase):
 def test_configuration_is_opt_in_and_validated(self):
  self.assertEqual(Bridge({}).aligned_channels,frozenset())
  for v in ['all',[None],['https://private.example/']]:
   with self.assertRaises(ValueError):Bridge(dict(keyframe_aligned_channels=v))
 def test_internal_input_is_not_public(self):
  b=Bridge(dict(keyframe_aligned_channels=['0'*24]));b.entries['0'*24]=('metadata','https://example.org/source')
  h=object.__new__(handler(b));h.path='/_aligned/'+'0'*24+'.ts';h.client_address=('192.168.0.10',1234);statuses=[];h.send_text=lambda status,*a:statuses.append(status)
  with patch('bridge.urlopen') as request:h.do_GET();request.assert_not_called()
  self.assertEqual(statuses,[404])
 def test_waiting_storage_is_bounded(self):
  g=TransportStart();packet=b'\x47\x1f\xff\x10'+bytes(184)
  for _ in range(100):self.assertEqual(g.feed(packet*500),b'')
  self.assertLess(len(g.pending),188)
 def test_actual_flash_tone_sync_after_multiple_mid_gop_joins(self):
  self.check_flash_tone_joins(False)
 def test_actual_flash_tone_sync_with_background_music(self):
  self.check_flash_tone_joins(True)
 def check_flash_tone_joins(self,music):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);src=root/'source.ts'
   enable='+'.join(f'between(t,{n+.5},{n+.59})' for n in range(8))
   tone=f'0.8*sin(2*PI*1000*t)*({enable})'+('+0.02*sin(2*PI*233*t)' if music else '')
   run(['ffmpeg','-v','error','-filter_threads','1','-filter_complex_threads','1','-f','lavfi','-i',f"color=black:s=320x180:r=30:d=8,drawbox=color=white:t=fill:enable='{enable}'",'-f','lavfi','-i',f"aevalsrc='{tone}':s=48000:d=8",'-c:v','libx264','-threads','1','-bf','0','-g','60','-keyint_min','60','-sc_threshold','0','-c:a','aac','-ar','48000','-ac','2','-f','mpegts',str(src)])
   info=probe(src,'-select_streams','v:0','-show_packets','-show_entries','packet=pts_time,pos,flags')['packets'];base=float(info[0]['pts_time']);data=src.read_bytes();results=[]
   for index,join in enumerate((.2,1.2,3.2)):
    offset=int(next(x['pos'] for x in info if float(x['pts_time'])>=base+join and 'K' not in x['flags']))
    gate=TransportStart();gated=root/f'{index}.ts';out=bytearray()
    for n in range(offset,len(data),997):out.extend(gate.feed(data[n:n+997]))
    gated.write_bytes(out);mp4=root/f'{index}.mp4'
    run(['ffmpeg','-v','error','-i',str(gated),'-c','copy','-bsf:a','aac_adtstoasc','-movflags','+frag_keyframe+delay_moov+default_base_moof','-frag_duration','1000000',str(mp4)])
    streams=probe(mp4,'-show_streams')['streams'];v,a=[float(s['start_time']) for s in streams]
    self.assertLessEqual(abs(v-a),1024/48000+.001)
    results.append(dict(join_seconds=join,video_start=v,audio_start=a,max_flash_tone_error_ms=sync(mp4)))
   print(json.dumps(dict(background_music=music,join_measurements=results)))



class AudioPacketIntegrity(unittest.TestCase):
 def test_frame_trimming_preserves_audio_bytes_and_pts_across_clock_wrap(self):
  for start in (90000,(1<<33)-1000):
   with self.subTest(start=start):
    g=TransportStart();pid=257
    frame=b'\xff\xf1\x4c\x80\x01\x3f\xfc'+b'xx'  # 9-byte ADTS frame at 48 kHz
    header=b'\0\0\1\xc0'+(8+len(frame)*6).to_bytes(2,'big')+b'\x80\x80\x05'+g.timestamp(start,0x20)
    pes=header+frame*6;g.anchor=(start+3840)%(1<<33)
    out=g.audio_pes(pid,pes)
    packets=[out[n:n+188] for n in range(0,len(out),188)];retained=b''.join(g.payload(p) for p in packets)
    self.assertEqual(g.pts(retained),g.anchor)
    self.assertEqual(retained[14:],frame*4)
    next_pes=header[:9]+g.timestamp(start+11520,0x20)+frame*6
    out2=g.audio_pes(pid,next_pes);packets2=[out2[n:n+188] for n in range(0,len(out2),188)]
    self.assertEqual(b''.join(g.payload(p) for p in packets2),next_pes)
    counters=[p[3]&15 for p in packets+packets2]
    self.assertEqual(counters,list(range(len(counters))))
 def test_unbounded_pes_is_rejected(self):
  g=TransportStart()
  with self.assertRaises(ValueError):g.collect_audio(257,True,b'\0\0\1\xc0\0\0')

if __name__=='__main__':unittest.main()
