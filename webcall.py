"""Consent-based, short-lived WebRTC audio rooms for PHANTOM CALL."""
from __future__ import annotations

import asyncio
import hmac
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

router = APIRouter()
ROOM_TTL_SECONDS = 15 * 60
MAX_SIGNAL_BYTES = 64 * 1024


@dataclass
class Room:
    owner_token: str
    guest_token: str
    owner_id: int
    created_at: float = field(default_factory=time.time)
    peers: dict[str, WebSocket] = field(default_factory=dict)
    pending: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {"owner": [], "guest": []}
    )


ROOMS: dict[str, Room] = {}
ROOM_LOCK = asyncio.Lock()


def create_web_call(owner_id: int, public_url: str) -> tuple[str, str]:
    """Create a 15-minute room and return owner and guest URLs."""
    base = public_url.rstrip("/")
    if not base.startswith("https://"):
        raise ValueError("Web calls require a public HTTPS URL.")
    now = time.time()
    for key in list(ROOMS):
        if now - ROOMS[key].created_at > ROOM_TTL_SECONDS:
            ROOMS.pop(key, None)
    active = sum(
        room.owner_id == owner_id and now - room.created_at <= ROOM_TTL_SECONDS
        for room in ROOMS.values()
    )
    if active >= 3:
        raise ValueError("لديك ثلاث غرف اتصال نشطة. انتظر انتهاء إحداها.")
    room_id = secrets.token_urlsafe(9)
    owner_token = secrets.token_urlsafe(24)
    guest_token = secrets.token_urlsafe(24)
    ROOMS[room_id] = Room(owner_token=owner_token, guest_token=guest_token, owner_id=owner_id)
    return (
        f"{base}/call/{room_id}?role=owner&token={owner_token}",
        f"{base}/call/{room_id}?role=guest&token={guest_token}",
    )


PAGE = r"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#101522">
<title>PHANTOM CALL</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(circle at 50% 15%,#26334c,#101522 58%);color:#f5f7fb;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;display:grid;place-items:center;padding:20px}
.card{width:min(100%,430px);background:#1a2231;border:1px solid #354158;border-radius:28px;padding:28px 22px;text-align:center;box-shadow:0 22px 70px #0007}
.logo{font-size:13px;letter-spacing:3px;color:#a9bad5}.orb{width:104px;height:104px;border-radius:50%;margin:28px auto 18px;background:linear-gradient(145deg,#344b70,#172338);display:grid;place-items:center;font-size:38px;box-shadow:0 0 0 12px #ffffff08}
h1{font-size:24px;margin:10px 0}p{color:#b8c3d5;line-height:1.7;font-size:14px}.status{min-height:26px;color:#c7d6ec;margin:14px 0}
button{border:0;border-radius:15px;padding:15px 20px;font-size:16px;font-weight:700;width:100%;margin-top:10px;cursor:pointer;background:#4c8dff;color:white}
button.secondary{background:#344157}button.accept{background:#16a36a}button:disabled{opacity:.45;cursor:not-allowed}
.small{font-size:12px;color:#8494ad;margin-top:18px}.hidden{display:none!important}
</style></head>
<body><main class="card">
<div class="logo">PHANTOM CALL</div><div class="orb">☎</div>
<h1 id="heading">مكالمة صوتية عبر الإنترنت</h1>
<p id="description">اتصال صوتي مشفّر أثناء النقل عبر المتصفح. لا يلزم تثبيت تطبيق.</p>
<div id="status" class="status">جارٍ تجهيز الاتصال…</div>
<button id="start" class="hidden">بدء المكالمة</button>
<button id="accept" class="accept hidden">قبول المكالمة</button>
<button id="decline" class="secondary hidden">رفض المكالمة</button>
<button id="hangup" class="secondary hidden">إنهاء المكالمة</button>
<audio id="remoteAudio" autoplay playsinline></audio>
<div class="small">يجب السماح باستخدام الميكروفون بعد قبول المكالمة. الرابط مؤقت وينتهي خلال 15 دقيقة.</div>
</main>
<script>
(() => {
const params=new URLSearchParams(location.search), role=params.get("role"), token=params.get("token");
const room=location.pathname.split("/").pop();
const $=id=>document.getElementById(id), status=$("status");
let ws, pc, localStream, accepted=false, remoteDescriptionSet=false, queuedCandidates=[];
const setStatus=t=>status.textContent=t;
const show=(id,on=true)=>$(id).classList.toggle("hidden",!on);
const send=o=>{if(ws&&ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify(o));};
function connect(){
 if(!["owner","guest"].includes(role)||!token){setStatus("رابط غير صالح.");return;}
 const scheme=location.protocol==="https:"?"wss:":"ws:";
 ws=new WebSocket(scheme+"//"+location.host+"/ws/"+encodeURIComponent(room)+"?role="+role+"&token="+encodeURIComponent(token));
 ws.onopen=()=>{setStatus(role==="owner"?"أنت جاهز. اضغط بدء المكالمة ثم شارك رابط الدعوة.":"بانتظار بدء صاحب المكالمة…");if(role==="owner")show("start");};
 ws.onmessage=async ev=>{
  let m;try{m=JSON.parse(ev.data)}catch{return}
  try{
   if(m.type==="peer_waiting"&&role==="owner")setStatus("الطرف الآخر فتح الرابط. يمكنك بدء المكالمة.");
   if(m.type==="call_request"&&role==="guest"){setStatus("هناك مكالمة واردة. يمكنك قبولها أو رفضها.");show("accept");show("decline");}
   if(m.type==="accepted"&&role==="owner"){setStatus("تم قبول المكالمة. جارٍ الاتصال…");await makeOffer();}
   if(m.type==="offer"&&role==="guest"){await pc.setRemoteDescription(m.data);remoteDescriptionSet=true;for(const c of queuedCandidates)await pc.addIceCandidate(c);queuedCandidates=[];const answer=await pc.createAnswer();await pc.setLocalDescription(answer);send({type:"answer",data:pc.localDescription});}
   if(m.type==="answer"&&role==="owner"){await pc.setRemoteDescription(m.data);remoteDescriptionSet=true;for(const c of queuedCandidates)await pc.addIceCandidate(c);queuedCandidates=[];}
   if(m.type==="candidate"){if(remoteDescriptionSet)await pc.addIceCandidate(m.data);else queuedCandidates.push(m.data);}
   if(m.type==="hangup"){setStatus("انتهت المكالمة.");cleanup(false);}
   if(m.type==="error")setStatus(m.message||"تعذر الاتصال.");
  }catch(e){setStatus("تعذر إنشاء الاتصال الصوتي. تحقق من أذونات الميكروفون والإنترنت.");console.error(e);}
 };
 ws.onclose=()=>{if(!["انتهت المكالمة.","انتهت صلاحية الرابط."].includes(status.textContent))setStatus("انقطع اتصال الإشارة. أعد تحميل الصفحة.");};
 ws.onerror=()=>setStatus("تعذر الوصول إلى خادم الاتصال.");
}
async function prepareMedia(){
 localStream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
 pc=new RTCPeerConnection({iceServers:[{urls:"stun:stun.l.google.com:19302"}]});
 localStream.getTracks().forEach(t=>pc.addTrack(t,localStream));
 pc.ontrack=e=>$("remoteAudio").srcObject=e.streams[0];
 pc.onicecandidate=e=>{if(e.candidate)send({type:"candidate",data:e.candidate});};
 pc.onconnectionstatechange=()=>{if(pc.connectionState==="connected"){setStatus("المكالمة متصلة.");show("hangup");show("start",false);show("accept",false);show("decline",false);}else if(["failed","disconnected"].includes(pc.connectionState))setStatus("الاتصال ضعيف أو انقطع.");};
}
async function makeOffer(){if(!pc)await prepareMedia();const offer=await pc.createOffer();await pc.setLocalDescription(offer);send({type:"offer",data:pc.localDescription});}
$("start").onclick=async()=>{try{await prepareMedia();send({type:"call_request"});setStatus("تم إرسال طلب الاتصال. بانتظار قبول الطرف الآخر…");show("start",false);show("hangup");}catch(e){setStatus("يجب السماح باستخدام الميكروفون لبدء المكالمة.");}};
$("accept").onclick=async()=>{try{await prepareMedia();accepted=true;send({type:"accepted"});setStatus("قبلت المكالمة. جارٍ الاتصال…");show("accept",false);show("decline",false);show("hangup");}catch(e){setStatus("يجب السماح باستخدام الميكروفون لقبول المكالمة.");}};
$("decline").onclick=()=>{send({type:"hangup"});setStatus("رفضت المكالمة.");cleanup(false);};
$("hangup").onclick=()=>{send({type:"hangup"});setStatus("أنهيت المكالمة.");cleanup(false);};
function cleanup(close=true){if(localStream)localStream.getTracks().forEach(t=>t.stop());if(pc){pc.close();pc=null;}show("hangup",false);if(close&&ws)ws.close();}
connect();
})();
</script></body></html>"""


@router.get("/call/{room_id}", response_class=HTMLResponse)
async def call_page(room_id: str):
    room = ROOMS.get(room_id)
    if not room or time.time() - room.created_at > ROOM_TTL_SECONDS:
        ROOMS.pop(room_id, None)
        return HTMLResponse("<h2>انتهت صلاحية رابط المكالمة.</h2>", status_code=410)
    return HTMLResponse(PAGE)


@router.websocket("/ws/{room_id}")
async def signaling(websocket: WebSocket, room_id: str):
    role = websocket.query_params.get("role", "")
    token = websocket.query_params.get("token", "")
    room = ROOMS.get(room_id)
    if (
        not room
        or time.time() - room.created_at > ROOM_TTL_SECONDS
        or role not in {"owner", "guest"}
        or not hmac.compare_digest(
            token, room.owner_token if role == "owner" else room.guest_token
        )
    ):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    other = "guest" if role == "owner" else "owner"
    async with ROOM_LOCK:
        previous = room.peers.get(role)
        if previous:
            await previous.close(code=4001)
        room.peers[role] = websocket
        pending = room.pending[role][:]
        room.pending[role].clear()
    for item in pending:
        await websocket.send_json(item)
    peer = room.peers.get(other)
    if peer:
        await peer.send_json({"type": "peer_waiting"})

    last_kind = None
    try:
        while True:
            raw = await websocket.receive_text()
            if len(raw.encode("utf-8")) > MAX_SIGNAL_BYTES:
                await websocket.close(code=1009)
                break
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = message.get("type")
            last_kind = kind
            if kind not in {"call_request", "accepted", "offer", "answer", "candidate", "hangup"}:
                continue
            if kind in {"offer", "answer", "candidate"} and "data" not in message:
                continue
            payload = {"type": kind}
            if "data" in message:
                payload["data"] = message["data"]
            target = room.peers.get(other)
            if target:
                await target.send_json(payload)
            else:
                room.pending[other].append(payload)
                room.pending[other] = room.pending[other][-30:]
            if kind == "hangup":
                break
    except WebSocketDisconnect:
        pass
    finally:
        async with ROOM_LOCK:
            if room.peers.get(role) is websocket:
                room.peers.pop(role, None)
        if last_kind == "hangup":
            ROOMS.pop(room_id, None)
