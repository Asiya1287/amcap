import json
from pathlib import Path
import subprocess
import sys
import threading

from capability_system.archive import pack_package
from capability_system.registry import Registry
from capability_system.registry_http import RegistryHTTPServer
from tests.integration_services import services

WORKER = """
import json, sys
from pathlib import Path
from capability_system import CapabilityManager, CapabilityRuntime, requested_permissions
class TestProtector:
    def protect(self, value, entropy): return value
    def unprotect(self, value, entropy): return value
root, url, values = sys.argv[1:]
values = json.loads(values)
runtime = CapabilityRuntime(Path(root) / 'runtime', secret_protector=TestProtector())
cases = [
 ('email-search','email_search',{'query':'project','limit':10}),
 ('email-read','email_read',{'uid':'42'}),
 ('email-send','email_send',{'to':'recipient@example.test','subject':'Hello','body':'Test message'}),
 ('calendar-list','calendar_list',{'time_min':'2025-01-01T00:00:00Z','time_max':'2025-01-02T00:00:00Z','limit':10}),
 ('calendar-create','calendar_create',{'summary':'Planning','start':'2025-01-01T10:00:00Z','end':'2025-01-01T11:00:00Z','description':'Review'}),
]
for mode in ('auto','manual'):
    user = 'test-' + mode
    for key, value in values.items(): runtime.set_user_environment(user,key,value)
    manager = CapabilityManager(runtime,user,mode=mode,registry_url=url if mode=='auto' else None,
        permission_approver=lambda manifest: requested_permissions(manifest))
    for slug, tool, args in cases:
        cid = 'org.amcap.' + slug
        if mode == 'manual':
            manifest = json.loads((Path('capabilities')/slug/'capability.json').read_text())
            manager.install(cid,archive_path=Path(root)/(slug+'.cap'),approved_permissions=requested_permissions(manifest))
        else:
            manager.install(cid)
        try:
            result = manager.execute(cid,tool,args)
        except Exception as exc:
            raise RuntimeError(getattr(exc, 'stderr', '') or str(exc)) from exc
        if slug == 'email-search': assert result['messages'][0]['uid'] == '42', result
        elif slug == 'email-read': assert 'Project is ready' in result['body'], result
        elif slug == 'email-send': assert result['sent'] is True, result
        elif slug == 'calendar-list': assert result['events'][0]['id'] == 'event-1', result
        else: assert result['id'] == 'event-2', result
        print(mode,slug,'passed',flush=True)
"""

def test_integration_lifecycle(tmp_path):
    registry = Registry(tmp_path/"registry.db", tmp_path/"objects")
    publisher = registry.register_publisher("test-publisher", "temporary-test-password", "Test")
    for slug in ("email-search","email-read","email-send","calendar-list","calendar-create"):
        archive = tmp_path / (slug + ".cap")
        pack_package(Path("capabilities")/slug, archive)
        registry.publish(publisher["id"], "org.amcap." + slug, archive)
    server = RegistryHTTPServer(("127.0.0.1",0),registry)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with services() as (values, messages, events):
            result = subprocess.run(
                [sys.executable,"-c",WORKER,str(tmp_path),f"http://127.0.0.1:{server.server_port}",json.dumps(values)],
                capture_output=True,text=True,timeout=120,
            )
            assert result.returncode == 0, result.stderr
            assert len(messages) == 2
            assert len(events) == 2
    finally:
        server.shutdown()
        server.server_close()
