"""Prepare generated R21 files immediately before MSBuild."""
import os, re, sys, shutil
from pathlib import Path
import xml.etree.ElementTree as ET

def config():
    values = [os.environ.get('STORE_'+key,'').strip() for key in
              ('NAME','PUBLISHER','PUBLISHER_DISPLAY','DISPLAY','VERSION')]
    name,pub,company,title,v = values
    if not all(values) or not re.fullmatch(r'[A-Za-z0-9.-]{3,50}', name) or name=='ChiakiXbox.Lab100':
        raise ValueError('Set all Partner Center identity fields. Check STORE_NAME.')
    if not pub.startswith('CN=') or pub=='CN=ChiakiXboxDev':
        raise ValueError('Use Package/Identity/Publisher from Partner Center')
    if not re.fullmatch(r'[1-9][0-9]{0,4}(?:\.(?:0|[1-9][0-9]{0,4})){2}\.0',v) or max(map(int,v.split('.')))>65535:
        raise ValueError('Invalid Store version')
    return values

def prepare():
    name,pub,company,title,v=config()
    root=Path('smoke')
    p=root/'Package.appxmanifest'
    for _,(prefix,uri) in ET.iterparse(p,events=['start-ns']):
        ET.register_namespace(prefix,uri)
    tree=ET.parse(p)
    m=tree.getroot()
    i=m.find('{*}Identity')
    if i.get('Name')!='ChiakiXbox.Lab100': raise ValueError('Unexpected source identity')
    i.attrib.update(Name=name,Publisher=pub,Version=v)
    props=m.find('{*}Properties')
    props.find('{*}PublisherDisplayName').text=company
    props.find('{*}DisplayName').text=title
    m.find('.//{*}VisualElements').attrib.update(DisplayName=title,Description='Remote play client for personal consoles')
    m.remove(m.find('{*}PhoneIdentity'))
    m.set('IgnorableNamespaces','uap rescap')
    tree.write(p,encoding='utf-8',xml_declaration=True)
    p=root/'Smoke.csproj'
    ns='{http://schemas.microsoft.com/developer/msbuild/2003}'
    ET.register_namespace('',ns[1:-1])
    tree=ET.parse(p)
    g=tree.find(ns+'PropertyGroup')
    for k,val in dict(Configuration='Release',DebugType='pdbonly',Optimize='true',
                      AppxPackageSigningEnabled='false',UseDotNetNativeToolchain='true',
                      AppxAutoIncrementPackageRevision='false',DefineConstants='TRACE;NETFX_CORE;WINDOWS_UWP').items():
        node=g.find(ns+k)
        if node is None: node=ET.SubElement(g,ns+k)
        node.text=val
    items=tree.find(ns+'ItemGroup')
    for f in ['LICENSE','THIRD-PARTY-NOTICES.md','licenses/upstream/COPYING','licenses/upstream/AGPL-3.0-only-OpenSSL.txt']:
        dest=Path(f).name+'.txt'
        shutil.copyfile(f,root/dest)
        ET.SubElement(items,ns+'Content',Include=dest)
    tree.write(p,encoding='utf-8',xml_declaration=True)

if __name__=='__main__':
    config()
    if '--check' not in sys.argv: prepare()
