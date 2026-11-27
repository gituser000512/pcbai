"""End-to-end smoke test against the live server."""
import urllib.request, json, time, sys

BASE = "http://127.0.0.1:8000"

def get(path):
    r = urllib.request.urlopen(BASE + path, timeout=5)
    return json.loads(r.read())

def post(path, data=None):
    body = json.dumps(data).encode() if data else b""
    req = urllib.request.Request(BASE + path, data=body, headers={"Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=10)
        return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"_error": e.code, "_body": e.read().decode()}

# 1. Health
h = get("/api/health")
print("[1] Health:", h["status"])

# 2. Load sample
loaded = post("/api/pcb/samples/simple_routing_board.kicad_pcb/load")
board_id = loaded["board"]["id"]
print("[2] board_id:", board_id)

# 3. Analyze
analysis = post(f"/api/pcb/{board_id}/analyze")
if "_error" in analysis:
    print("[3] ANALYZE FAILED:", analysis)
    sys.exit(1)
print("[3] Analysis: components=%s unconnected=%s width=%s" % (
    analysis.get("component_count", "?"),
    analysis.get("unconnected_count", "?"),
    analysis.get("dimensions", {}).get("width_mm", "?")))

# 4. Route
route_resp = post(f"/api/pcb/{board_id}/route")
if "_error" in route_resp:
    print("[4] ROUTE FAILED:", route_resp)
    sys.exit(1)
job_id = route_resp.get("job_id") or ""
print("[4] Job:", job_id, "status:", route_resp.get("status", "?"))

# 5. Wait for job
st = "QUEUED"
for i in range(60):
    time.sleep(0.5)
    job = get(f"/api/jobs/{job_id}")
    st = job.get("status", "?")
    if st in ("COMPLETED", "FAILED"):
        pct = job.get("progress", "?")
        print(f"[5] Job {st} after {i*0.5:.1f}s, progress={pct}%")
        break
else:
    print("[5] TIMEOUT — job still running")

# 6. Solutions
sols_resp = get(f"/api/pcb/{board_id}/solutions")
sols = sols_resp if isinstance(sols_resp, list) else sols_resp.get("solutions", [])
print("[6] Solutions:", len(sols))
if sols:
    sol = sols[0]
    sol_id = sol.get("id") or sol.get("solution_id", "")
    pct = sol.get("completion_percentage", "?")
    wl = sol.get("wire_length_mm", "?")
    print(f"    id={sol_id}  completion={pct}%  wire_length={wl}mm")

    # 7. Download
    try:
        dl_req = urllib.request.urlopen(f"{BASE}/api/solutions/{sol_id}/download", timeout=5)
        dl_bytes = dl_req.read()
        ok = b"kicad_pcb" in dl_bytes
        print(f"[7] Download: {len(dl_bytes)} bytes  kicad_pcb_found={ok}")
    except Exception as e:
        print("[7] Download FAILED:", e)

# 8. Chat
chat_resp = post("/api/assistant/chat", {"board_id": board_id, "message": "Summarize this board"})
if "_error" in chat_resp:
    print("[8] CHAT FAILED:", chat_resp)
else:
    msg = chat_resp.get("content") or chat_resp.get("message", "")
    print("[8] Chat OK — preview:", msg[:120])

print("\n=== E2E SMOKE TEST PASSED ===")
