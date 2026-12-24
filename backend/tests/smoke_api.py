"""Kiem thu nhanh API SOSAlert ban gop. Chay: python smoke.py [base_url]"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
PASS, FAIL = [], []


def call(method, path, token=None, body=None, headers=None):
    """Gọi một API của backend đang chạy, trả (mã HTTP, JSON)."""
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw}


def check(name, cond, detail=""):
    """Ghi nhận một kiểm tra đạt/không đạt và in ra."""
    (PASS if cond else FAIL).append(name)
    mark = "OK  " if cond else "FAIL"
    line = f"[{mark}] {name}"
    if detail:
        line += f" -- {detail}"
    print(line.encode("ascii", "replace").decode())


# ── 1. Health + dang nhap ────────────────────────────────────────────────────
st, health = call("GET", "/api/health")
check("health 200", st == 200, f"status={st}")

st, login = call("POST", "/api/auth/login",
                 body={"username": "admin", "password": "Admin@SOS2024!"})
check("login 200", st == 200, f"status={st}")
token = (login or {}).get("access_token")
check("co access_token", bool(token))

st, bad = call("POST", "/api/auth/login",
               body={"username": "admin", "password": "sai-mat-khau"})
check("sai mat khau -> 401", st == 401, f"status={st}")

st, _ = call("GET", "/api/stores")
check("khong token -> 403/401", st in (401, 403), f"status={st}")

# ── 2. Cua hang ─────────────────────────────────────────────────────────────
st, stores = call("GET", "/api/stores", token)
check("GET /api/stores 200", st == 200, f"status={st}")
n_stores = (stores or {}).get("total", 0)
check("co cua hang sau migration", n_stores > 0, f"total={n_stores}")
first = (stores or {}).get("stores", [{}])[0]
check("cua hang co so camera", "camera_total" in first,
      f"camera_total={first.get('camera_total')}")
check("cua hang co status", first.get("status") in ("ok", "fault", "alarm"),
      f"status={first.get('status')}")

st, one = call("GET", f"/api/stores/{first.get('id')}", token)
check("GET /api/stores/{id} co danh sach camera", st == 200 and "cameras" in (one or {}),
      f"so camera={len((one or {}).get('cameras', []))}")

st, _ = call("GET", "/api/stores/khong-ton-tai", token)
check("cua hang khong ton tai -> 404", st == 404, f"status={st}")

st, filtered = call("GET", "/api/stores?status=fault", token)
check("loc status=fault", st == 200 and all(
    s["status"] == "fault" for s in (filtered or {}).get("stores", [])))

# ── 3. Camera ───────────────────────────────────────────────────────────────
st, cams = call("GET", "/api/cameras", token)
check("GET /api/cameras 200", st == 200, f"total={(cams or {}).get('total')}")
cam_list = (cams or {}).get("cameras", [])
check("camera co ten cua hang", bool(cam_list) and "store_name" in cam_list[0],
      f"store_name={cam_list[0].get('store_name') if cam_list else None}")
check("camera co thumbnail_url", bool(cam_list) and bool(cam_list[0].get("thumbnail_url")))

cam_id = cam_list[0]["id"] if cam_list else None
st, cfg = call("GET", f"/api/cameras/{cam_id}/config", token)
check("config tra nguong 8/10", st == 200 and (cfg or {}).get("thresholds") ==
      {"attention": 8, "robbery": 10}, f"{(cfg or {}).get('thresholds')}")
check("config co bang 9 hanh vi", len((cfg or {}).get("behavior_scores", {})) == 9,
      f"so hanh vi={len((cfg or {}).get('behavior_scores', {}))}")

st, stt = call("GET", f"/api/cameras/{cam_id}/status", token)
check("status camera 200", st == 200, f"has_worker={(stt or {}).get('has_worker')}")

st, hb = call("POST", f"/api/cameras/{cam_id}/heartbeat", headers={"X-Webhook-Key": "sai"})
check("heartbeat key sai -> 401", st == 401, f"status={st}")

# ── 4. Webhook tao canh bao (duong di cua camera ngoai) ─────────────────────
# Lay webhook key that tu DB khong duoc (chi tra ban che), nen dung key cua
# camera CAM-001 trong DB test qua endpoint regenerate.
st, newkey = call("POST", f"/api/cameras/{cam_id}/regenerate-key", token)
key = (newkey or {}).get("webhook_key")
check("regenerate-key tra key day du", bool(key))

alert_id = f"smoke-{int(time.time())}"
payload = {
    "alert_id": alert_id,
    "camera": {"id": cam_id},
    "alert": {
        "level": "robbery", "total_score": 12, "timestamp": time.time(),
        "behaviors": [
            {"behavior": "weapon", "label": "Vu khi", "score": 10,
             "confidence": 0.9, "source": "image", "auto_robbery": True},
            {"behavior": "screaming", "label": "La het", "score": 1,
             "confidence": 0.5, "source": "audio", "auto_robbery": False},
        ],
    },
    "stream": {"hls_url": "http://x/playlist.m3u8", "token": "tk", "expires_at": time.time() + 300},
    "snapshots": [],
}
st, wh = call("POST", "/api/webhook/alert", body=payload, headers={"X-Webhook-Key": key})
check("webhook 200 + tao moi", st == 200 and (wh or {}).get("is_new") is True,
      f"status={st} resp={wh}")

st, wh_bad = call("POST", "/api/webhook/alert", body=payload,
                  headers={"X-Webhook-Key": "khong-dung"})
check("webhook key sai -> 401", st == 401, f"status={st}")

st, alert = call("GET", f"/api/alerts/{alert_id}", token)
check("canh bao co severity 3 (vu khi)", (alert or {}).get("severity") == 3,
      f"severity={(alert or {}).get('severity')}")
check("canh bao co ten camera va cua hang",
      bool((alert or {}).get("camera_name")) and bool((alert or {}).get("store_name")),
      f"{(alert or {}).get('camera_name')} / {(alert or {}).get('store_name')}")
check("canh bao moi o trang thai new", (alert or {}).get("status") == "new",
      f"status={(alert or {}).get('status')}")

# Gop: gui lai cung camera trong cua so 5 phut -> khong tao ban ghi moi
payload2 = dict(payload)
payload2["alert_id"] = alert_id + "-khac"
st, wh2 = call("POST", "/api/webhook/alert", body=payload2, headers={"X-Webhook-Key": key})
check("webhook thu 2 bi gop, khong tao moi", (wh2 or {}).get("is_new") is False,
      f"resp={wh2}")

# ── 5. Danh sach canh bao + bo loc ──────────────────────────────────────────
st, lst = call("GET", "/api/alerts?limit=5", token)
check("GET /api/alerts 200", st == 200, f"total={(lst or {}).get('total')}")
rows = (lst or {}).get("alerts", [])
check("moi dong co camera_name", bool(rows) and "camera_name" in rows[0])
check("moi dong co severity", bool(rows) and rows[0].get("severity") in (1, 2, 3))

st, open_only = call("GET", "/api/alerts?status=open", token)
check("loc status=open", st == 200 and all(
    a["is_open"] for a in (open_only or {}).get("alerts", [])),
    f"so canh bao mo={(open_only or {}).get('total')}")

st, by_store = call("GET", f"/api/alerts?store_id={first.get('id')}", token)
check("loc theo store_id", st == 200, f"total={(by_store or {}).get('total')}")

st, by_sev = call("GET", "/api/alerts?severity=3", token)
check("loc theo severity", st == 200, f"total={(by_sev or {}).get('total')}")

st, bad_time = call("GET", "/api/alerts?from=khong-phai-thoi-gian", token)
check("from sai dinh dang -> 400", st == 400, f"status={st}")

# ── 6. Dashboard ────────────────────────────────────────────────────────────
st, stats = call("GET", "/api/dashboard/stats", token)
check("endpoint cu /stats con nguyen hinh dang",
      st == 200 and {"cameras", "alerts", "recent_alerts"} <= set(stats or {}),
      f"keys={sorted((stats or {}).keys())}")

st, ov = call("GET", "/api/dashboard/overview?range=7d", token)
check("GET /overview 200", st == 200, f"status={st}")
need = {"kpi", "banner", "live_cameras", "recent_alerts", "stores_map",
        "alerts_by_day", "alerts_by_behavior"}
check("overview co du 7 khoi", need <= set(ov or {}),
      f"thieu={need - set(ov or {})}")
check("alerts_by_day co 7 ngay", len((ov or {}).get("alerts_by_day", [])) == 7,
      f"so ngay={len((ov or {}).get('alerts_by_day', []))}")
check("alerts_by_behavior dung ma hanh vi",
      all(b["behavior"] in ("weapon", "mask_backpack", "hands_up", "fear_crouch",
                            "threat_fight", "gunshot", "glass_break", "screaming",
                            "physical_button")
          for b in (ov or {}).get("alerts_by_behavior", [])),
      f"{[(b['behavior'], b['count']) for b in (ov or {}).get('alerts_by_behavior', [])]}")
check("moi hanh vi thong ke deu co nhan tieng Viet",
      all(b.get("label") and b["label"] != b["behavior"]
          for b in (ov or {}).get("alerts_by_behavior", [])),
      f"{[(b['behavior'], b.get('label')) for b in (ov or {}).get('alerts_by_behavior', [])]}")
check("banner co canh bao dang mo", (ov or {}).get("banner", {}).get("open_count", 0) > 0,
      f"open_count={(ov or {}).get('banner', {}).get('open_count')}")
check("kpi dem camera", (ov or {}).get("kpi", {}).get("cameras_total", 0) > 0,
      f"{(ov or {}).get('kpi')}")

st, ov_today = call("GET", "/api/dashboard/overview?range=today", token)
check("range=today co 1 ngay", len((ov_today or {}).get("alerts_by_day", [])) == 1)

st, _ = call("GET", "/api/dashboard/overview?range=sai", token)
check("range sai -> 400", st == 400, f"status={st}")

# ── 7. Vong doi su co ───────────────────────────────────────────────────────
st, r = call("POST", f"/api/alerts/{alert_id}/review", token)
check("review -> reviewing", st == 200 and r.get("status") == "reviewing", f"{st} {r}")

st, r = call("POST", f"/api/alerts/{alert_id}/confirm", token, body={"notes": "co that"})
check("confirm -> confirmed", st == 200 and r.get("status") == "confirmed", f"{st} {r}")

st, r = call("POST", f"/api/alerts/{alert_id}/false-alarm", token, body={"notes": "x"})
check("confirmed -> false_alarm bi tu choi 409", st == 409, f"status={st}")

st, r = call("POST", f"/api/alerts/{alert_id}/resolve", token, body={"notes": "xong"})
check("confirm -> resolve", st == 200 and r.get("status") == "resolved", f"{st} {r}")

st, after = call("GET", f"/api/alerts/{alert_id}", token)
check("sau resolve: is_acknowledged = true", (after or {}).get("is_acknowledged") is True)
check("sau resolve: khong con mo", (after or {}).get("is_open") is False)

st, r = call("POST", f"/api/alerts/{alert_id}/review", token)
check("resolved -> review bi tu choi 409", st == 409, f"status={st}")

st, r = call("POST", f"/api/alerts/{alert_id}/acknowledge", token)
check("acknowledge canh bao da xu ly -> 400", st == 400, f"status={st}")

print()
print(f"=== KET QUA: {len(PASS)} dat / {len(FAIL)} loi ===")
for f in FAIL:
    print("  LOI:", f.encode("ascii", "replace").decode())
sys.exit(1 if FAIL else 0)
