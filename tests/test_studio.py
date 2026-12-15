"""Exercise Studio with isolated profiles and no live hardware."""
import json
from pathlib import Path
import shutil
import runpy
import pytest

from openrgb_ring_synth.cli import parse_args
from openrgb_ring_synth.sdk.mock_server import make_default_asus_controller
from openrgb_ring_synth.engine import RingSynthEngine
from openrgb_ring_synth.models import AudioFrame, BandSignal
from openrgb_ring_synth.web.server import resolve_static_file
from openrgb_ring_synth.web.api import ApiRouter

from openrgb_ring_synth.cli import create_runtime as runtime
from openrgb_ring_synth.topology.store import create_multi_halo2_topology,save_topology

root = Path(__file__).resolve().parents[1]
static = root / 'src/openrgb_ring_synth/web/static'
ids = sorted(p.stem for p in (root/'presets').glob('*.json'))
layout = create_multi_halo2_topology(5,total_leds=144)


def engine(scene):
    return RingSynthEngine(topology=layout, presets_dir=root/'presets',initial_preset=scene,
                           enable_audio=False,enable_sdk=False)


def frame(e, band=None, tick=0):
    audio = AudioFrame(timestamp=tick/60, is_silent=not band,
        bands={b.id:BandSignal(b.id, level=float(b.id==band), onset=band==b.id and tick==0,
                onset_strength=float(b.id==band)) for b in e.preset.bands})
    return e.step(1/60,audio_frame=audio,push_sdk=False).led_colors


def test_combined():
    assert len(set(ids)) == len(ids) == 27
    e = engine('hub-prism')
    assert set(ids) <= {s['id'] for s in e.list_presets()}
    assert len(e.topology.rings) == 10 and e.topology.total_leds == 144
    assert {r.start_offset for r in e.topology.rings} == {0}


@pytest.mark.parametrize('scene',ids)
def test_render(scene):
    e = engine(scene)
    pixels = frame(e,'kick')
    assert len(pixels) == 144
    assert all(c.is_black() for c in pixels[120:])


@pytest.mark.parametrize('scene',[i for i in ids if i.startswith('hub-')])
def test_mirror_reaction(scene):
    active = engine(scene)
    touched=[]
    for band in sorted({l.band_id for l in active.preset.layers}):
        a,z = engine(scene),engine(scene)
        changed=set()
        for i in range(18):
            lit,rest = frame(a,band,i),frame(z,None,i)
            changed.update(j for j in range(24) if lit[j]!=rest[j])
            assert all(lit[:24] == lit[j:j+24] for j in range(24,120,24))
        assert changed,band
        touched.append(changed)
    if scene == 'hub-prism':
        assert sorted(map(len,touched)) == [4,4,4,4,8]
        assert len(set.union(*touched)) == 24


def test_served_ui_and_api(tmp_path):
    shutil.copytree(root/'presets',tmp_path/'scenes')
    save_topology(layout,tmp_path/'topology.json')
    e,server = runtime(parse_args(['--no-audio','--no-sdk','--topology',str(tmp_path/'topology.json'),
                        '--presets-dir',str(tmp_path/'scenes'),'--preset','ah06-prism']))
    assert resolve_static_file(server._static_root,'/') == static/'index.html'
    assert 'studio.js' in (static/'index.html').read_text()
    assert all('"' + name + '"' in (static/'studio.js').read_text() for name in ids)
    assert resolve_static_file(server._static_root,'/backup/launch.sh') is None
    router=ApiRouter(e)
    def call(verb,url,body=None):
        resp=router.dispatch(verb,'/api/v1/'+url,b'' if body is None else json.dumps(body).encode())
        assert resp.status in (200,201),resp.body
        return resp.body
    assert call('GET','state')['preset']['id']=='ah06-prism'
    for name in ids:
        assert call('POST','presets/'+name+'/activate')['state']['preset']['id']==name
    assert call('PATCH','engine',{'master_brightness':0.42})['state']['dirty']
    call('POST','presets/'+ids[-1]+'/duplicate',{'new_id':'test-copy','new_name':'Test','activate':True,'overwrite':False})
    assert call('GET','state')['master_brightness']==0.42
    call('PATCH','layers/'+e.preset.layers[0].id,{'color':'#CC44FF'})
    call('PUT','bands',{'bands':e.preset.to_dict()['bands']})
    call('PUT','presets/test-copy')
    assert call('GET','state')['dirty'] is False
    call('POST','mapper/probe',{'mode':'blocks','block_size':24})
    assert call('GET','state')['mode']=='mapper'
    call('POST','mapper/exit')
    assert call('GET','state')['mode']=='live'
    call('POST','presets/hub-prism/activate')
    call('DELETE','presets/test-copy')


def test_profile_is_disarmed_and_preserves_edits(tmp_path):
    seed = runpy.run_path(str(root/'scripts/profile.py'))['seed']
    seed(root,tmp_path)
    assert json.loads((tmp_path/'topology.json').read_text())['controller_name'] == 'Unconfigured'
    lib=tmp_path/'scenes'
    assert len(list(lib.glob('*.json'))) == 27
    (lib/'hub-prism.json').write_text('edited')
    (lib/'hub-switchyard.json').unlink()
    seed(root,tmp_path)
    assert (lib/'hub-prism.json').read_text() == 'edited'
    assert not (lib/'hub-switchyard.json').exists()


def test_discovery_and_bad_resize_never_push():
    class Fake:
        def __init__(self):
            self.polls = 0
            self.ctrl = make_default_asus_controller(addressable_leds=120)
        def ensure_connected(self):
            return True
        def get_controllers(self):
            self.polls += 1
            return [self.ctrl]
        def find_controller(self, name, refresh=False):
            return self.ctrl
        def resize_zone(self,*args):
            return True  # Acknowledgment only. The actual size remains 120.
        def push_zone_frame(self,*args,**kwargs):
            pytest.fail('Sent to an unconfigured or mismatched header')
    clock = [0.]
    fake = Fake()
    e=RingSynthEngine(topology=create_multi_halo2_topology(1,controller_name='Unconfigured'),
                      presets_dir=root/'presets',sdk_client=fake,enable_audio=False,
                      clock=lambda:clock[0])
    for i in range(30):
        clock[0] += .04
        e.step(.04,push_sdk=True)
    assert fake.polls == 1
    e.set_topology(layout,persist=False)
    e.step(.04,push_sdk=True)
    assert 'does not match' in e.get_state()['sdk']['last_error']
