"""Read-only loopback verification: two shared WebSocket tabs survive and the inbox API responds."""
import asyncio,json,sys
from pathlib import Path
import httpx
import websockets
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'services/python-agent'))
from app.clients.mysql_client import db
from app.config import settings
from evaluation.local_samples import local_token

async def check_tab(socket):
    await socket.send(json.dumps({'type':'ping'}))
    async for frame in socket:
        if json.loads(frame).get('type')=='pong':return
    raise AssertionError('A tab was disconnected when another tab connected')

async def main():
    assert settings.MYSQL_HOST in ('127.0.0.1','localhost','::1')
    await db.connect()
    try:uid=await db.fetch_val('SELECT user_id FROM user_info WHERE status=1 AND COALESCE(auth_version,0)=0 ORDER BY user_id LIMIT 1')
    finally:await db.disconnect()
    assert uid
    token=local_token(uid);checks={}
    url='ws://127.0.0.1:8090/ws/chat'
    headers={'Authorization':'Bearer '+token}
    async with httpx.AsyncClient(timeout=35,trust_env=False) as first:
        async with (
            websockets.connect(url,additional_headers=headers,open_timeout=10) as a,
            websockets.connect(url,additional_headers=headers,open_timeout=10) as b,
        ):
            await asyncio.wait_for(asyncio.gather(check_tab(a),check_tab(b)),10)
            checks['both_tabs_keep_their_shared_chat_and_notification_socket']=True
        for path in ['article/list','user/space/'+str(uid),'agent/library','chat/conversations','notification/unread-count','agent/run-overview']:
            response=await first.get('http://127.0.0.1:3000/api/'+path,headers=headers)
            assert response.status_code==200 and response.json().get('code')==200,(path,response.status_code)
            checks[path]=True
    (ROOT/'logs/notification-multitab-live.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
    print(json.dumps(checks,indent=2))

if __name__=='__main__':asyncio.run(main())
