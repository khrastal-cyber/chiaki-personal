"""Offline pre-build checks. Expected sizes refer to payload bytes only."""
import ast
from pathlib import Path
import shutil
import subprocess
lib = Path("upstream/lib")
protoc = shutil.which("protoc") or shutil.which("vtkprotoc-pv5.13")
if not protoc:
    raise SystemExit("Missing protoc")
def encode(msg):
    return subprocess.check_output([protoc, "-I.", "--encode=tkproto.TakionMessage", "takion.proto"],
                                   input=msg.encode(), cwd=lib/"protobuf")
def source(f):
    return (lib/f).read_text(encoding='utf-8')
sc = source('src/streamconnection.c')
tk = source('src/takion.c')
br = source('uwp_link_probe.c')
app = ast.literal_eval(ast.parse((Path(__file__).resolve().parents[1]/'stream-interface.py').read_text(encoding='utf-8')).body[0].value)
assert 'int flags78=32|(mode78==1?64:0);' in app and app.count('experiment78.Items.Add(')==2
assert 'bool version20=(fixed_target&64)!=0;' in br and 'bool use_ack=(fixed_target&32)!=0;' in br
assert '#define NET_FIELDS 36' in br and 'netStats=new ulong[36]' in app
assert 'return kbps > 100000u ? 100000u : kbps;' in sc
assert 'fps == 60 ? 250000u : (fps == 30 ? 120000u : 0u)' in sc
assert 'if(bandwidth > cap) bandwidth = cap;' in sc
assert 'msg.big_payload.client_version = stream_connection->takion.version;' in sc
assert 'q.has_target_bitrate' in sc and 'msg.has_stream_info_ack_payload = true;' in sc
assert sc.index('err = negotiate78(stream_connection)') < sc.index('err = stream_connection_send_big(')
assert 'chiaki_takion_set_version(&sc->takion, 20)' in sc and 'chiaki_ecdh_init_p521' in sc
assert 'takion->version==12 || takion->version==20' in tk
assert 'takion->av_packet_parse = chiaki_takion_v20_av_packet_parse;' in tk
assert 'P5M_SIA_' not in sc
offer = encode('type: TAKIONPROTOCOLREQUEST takion_protocol_request { supported_takion_versions: 12 supported_takion_versions: 20 }')
assert offer.hex()=='081ffa0104080c0814', offer.hex()
for v in (12,20):
    response = encode('type: TAKIONPROTOCOLREQUESTACK takion_protocol_request_ack { takion_protocol_version: %d }'%v)
    assert response.hex()=='082082020208%02x'%v
for rate in [0,100000,150000,200000,250000]:
    msg='type: STREAMINFOACK'
    if rate: msg+=' stream_info_ack_payload { bandwidth: %d }'%rate
    wire=encode(msg)
    assert len(wire)==(2 if not rate else 8 if rate==5000 else 9)
    if rate==200000: assert wire.hex()=='080e9a020408c09a0c'
assert encode('type: CONNECTIONQUALITY connection_quality_payload {}') != encode('type: CONNECTIONQUALITY connection_quality_payload {target_bitrate: 0}')
print('PASS schema, version offer/answers, ACK sizes, missing vs zero, V12/V20 source integration')

assert 'record,record.Length,5000,0,0,128' in app and 'fixed_target==128 && bitrate_kbps==5000' in br
assert 'new[]{100,150,200,250}' in app and 'bitrate_kbps > 250000' in br
assert 'labPlus77' not in app and 'Try A or B' not in app
gpu=source('uwp_gpu.cpp')
assert 'initGpuTimers();' in gpu and 'pollGpuTimers();' in gpu
assert 'chiaki78_hud(enabled?1:0)' in app and 'chiaki78_hud(int on)' in br
assert 'hud79(' not in gpu and 'chiaki79_' not in app+gpu+br and 'chiaki79_measuring' not in tk
assert 'hudStyle.Items.Add("Detailed")' in app and 'StreamPanel(382)' in app
print("PASS 0078 telemetry, Personal controls, ACK and rate limits")
