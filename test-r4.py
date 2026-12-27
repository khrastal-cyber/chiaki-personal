"""Offline tests: no Xbox or driver calls. Run with python3 test-r4.py."""
from pathlib import Path
import ast,subprocess,tempfile,os,hashlib,json
root=Path(__file__).resolve().parent
os.chdir(root)
def literal(name):return ast.literal_eval(ast.parse(Path('source/'+name+'.py').read_text(encoding='utf-8')).body[0].value)
cpp=literal('gpu')
ui=literal('stream-interface')
assert ui.count('pacingChoice.Items.Add(')==4
assert 'hudPage==9?PacingPage4()' in ui and 'hudPage==8?LabPage77()' in ui
assert 'detail4=new ulong[40]' in ui and 'count!=40' in cpp
assert 'gpuStats=new ulong[109]' in ui and 'std::atomic<uint64_t> counts4[24]' in cpp
assert 'observer4' not in cpp and 'pacing==4' not in cpp
assert 'optChoice' not in ui and ui.count('pipelineChoice.Items.Add(')==2
assert 'savedPace==4?2:' in ui and 'pipe==9?1:0' in ui
assert 'activeOpt=pipelineChoice.SelectedIndex==1?268:12;' in ui
assert 'f6&&fr6&&scaledRGB.uav' in cpp and 'f6.Reset();fr6.Reset();' in cpp
assert 'const bool late=pacing==3&&effect==1&&sharpness>0.f&&useWaitable;' in cpp
assert 'LAB77_SLOTS 11' in literal('stream')
for path,expected in json.loads(Path('reference/file-sha256.json').read_text()).items():
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==expected,path
test = '''
#include <atomic>
#include <cstdint>
#include <mutex>
#include <cmath>
#include <algorithm>
#include <cassert>
#include <thread>
#include <iostream>
''' +cpp[cpp.index('struct Quantiles77'):cpp.index('struct PresentProbe')]+'''
int main(){
    Quantiles77 q;uint64_t out[3];q.read(out);assert(out[0]==0);
    for(int i=0;i<100;i++)q.add(i<95?16000:30000);
    q.read(out);assert(out[1]==16250&&out[2]==30250);
    std::thread writer([&]{for(int n=1;n<100000;n++)q.add(n);});
    for(int n=0;n<500;n++)q.read(out);
    writer.join();
    std::cout<<"PASS R6 settings, percentiles, concurrency"<<std::endl;
}
'''
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/'r4.cpp';p.write_text(test,encoding='utf-8')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
