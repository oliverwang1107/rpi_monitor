import os, time, platform, secrets, subprocess, re, threading
from datetime import datetime
import psutil

from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import JSONResponse, HTMLResponse

# ===== Docker 客戶端（可選） =====
try:
    import docker
    _docker_client = docker.from_env()
    _docker_ok = True
except Exception:
    _docker_client = None
    _docker_ok = False

# ===== 認證設定 =====
security = HTTPBasic()
BASIC_USER = os.getenv("BASIC_USER", "pi")
BASIC_PASS = os.getenv("BASIC_PASS", "changeme")

def require_auth(credentials: HTTPBasicCredentials = Depends(security)):
    ok = secrets.compare_digest(credentials.username, BASIC_USER) and \
         secrets.compare_digest(credentials.password, BASIC_PASS)
    if not ok:
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Basic"})
    return True

# ===== 工具函式 =====
def read_cpu_temp_c():
    candidates = [
        "/sys/class/thermal/thermal_zone0/temp",
        "/sys/devices/virtual/thermal/thermal_zone0/temp",
    ]
    for p in candidates:
        try:
            with open(p) as f:
                val = f.read().strip()
                t = float(val) if "." in val else int(val)
                return t / 1000.0 if t > 200 else float(t)
        except Exception:
            pass
    try:
        out = subprocess.check_output(["vcgencmd", "measure_temp"], text=True)
        m = re.search(r"temp=([0-9.]+)", out)
        if m:
            return float(m.group(1))
    except Exception:
        pass
    return None

def sizeof_fmt(num, suffix="B"):
    for unit in ["", "K", "M", "G", "T", "P", "E", "Z"]:
        if abs(num) < 1024.0:
            return f"{num:3.1f}{unit}{suffix}"
        num /= 1024.0
    return f"{num:.1f}Y{suffix}"

# ===== 背景取樣器（每 1 秒量一次，避免 psutil 首次/瞬時誤差） =====
LATEST = {
    "hostname": platform.node(),
    "time": None,
    "uptime_sec": 0,
    "cpu_percent": 0.0,
    "cpu_temp_c": None,
    "mem": {"total": 0, "used": 0, "percent": 0.0},
    "disk": {"total": 0, "used": 0, "percent": 0.0},
    "net": {"bytes_sent": 0, "bytes_recv": 0, "tx_bps": 0, "rx_bps": 0},
}

_stop = threading.Event()
_thread = None

def _sampler_loop():
    # 第一次呼叫做 warm-up，後續用 interval=None 取得穩定值
    psutil.cpu_percent(interval=0.2)
    prev_net = psutil.net_io_counters()
    while not _stop.is_set():
        try:
            cpu = psutil.cpu_percent(interval=None)   # 不阻塞，回「自上次呼叫以來」的平均
            vm = psutil.virtual_memory()
            du = psutil.disk_usage("/")
            net = psutil.net_io_counters()
            tx_bps = max(0, net.bytes_sent - prev_net.bytes_sent)
            rx_bps = max(0, net.bytes_recv - prev_net.bytes_recv)
            prev_net = net

            LATEST.update({
                "hostname": platform.node(),
                "time": datetime.utcnow().isoformat() + "Z",
                "uptime_sec": int(time.time() - psutil.boot_time()),
                "cpu_percent": cpu,
                "cpu_temp_c": read_cpu_temp_c(),
                "mem": {"total": vm.total, "used": vm.used, "percent": vm.percent},
                "disk": {"total": du.total, "used": du.used, "percent": du.percent},
                "net": {
                    "bytes_sent": net.bytes_sent,
                    "bytes_recv": net.bytes_recv,
                    "tx_bps": tx_bps,  # 近一秒傳輸位元組數
                    "rx_bps": rx_bps,
                },
            })
        except Exception:
            pass
        time.sleep(1.0)

# ===== Docker 詳細資訊（即時抓；若要更穩可改成另外一條取樣器） =====
def docker_containers():
    if not _docker_ok:
        return {"ok": False, "error": "docker_not_available", "containers": []}

    containers = []
    for c in _docker_client.containers.list(all=True):
        info = {
            "id": c.short_id,
            "name": c.name,
            "image": (c.image.tags[0] if c.image.tags else c.image.short_id),
            "state": c.status,                      # running/exited/paused/restarting
            "created": c.attrs.get("Created"),
            "ports": [],
            "cpu_percent": None,
            "mem_usage": None,
            "mem_limit": None,
            "mem_percent": None,
        }
        # Ports
        ports = c.attrs.get("NetworkSettings", {}).get("Ports", {}) or {}
        for container_port, mappings in ports.items():
            if mappings:
                for m in mappings:
                    info["ports"].append({
                        "container_port": container_port,
                        "host_ip": m.get("HostIp"),
                        "host_port": m.get("HostPort"),
                    })
            else:
                info["ports"].append({"container_port": container_port, "host_ip": None, "host_port": None})
        # Stats（cgroup v1/v2 通用公式，可能偶爾 None）
        try:
            st = c.stats(stream=False)
            precpu = st.get("precpu_stats", {})
            cpu = st.get("cpu_stats", {})
            cpu_delta = cpu.get("cpu_usage", {}).get("total_usage", 0) - precpu.get("cpu_usage", {}).get("total_usage", 0)
            system_delta = (cpu.get("system_cpu_usage") or 0) - (precpu.get("system_cpu_usage") or 0)
            online_cpus = cpu.get("online_cpus") or len(cpu.get("cpu_usage", {}).get("percpu_usage", []) or [1])
            if system_delta > 0 and cpu_delta >= 0:
                info["cpu_percent"] = (cpu_delta / system_delta) * online_cpus * 100.0

            mem = st.get("memory_stats", {})
            usage = mem.get("usage", 0) - mem.get("stats", {}).get("cache", 0)
            limit = mem.get("limit", 0) or None
            info["mem_usage"] = usage
            info["mem_limit"] = limit
            info["mem_percent"] = (usage / limit * 100.0) if limit else None
        except Exception as e:
            info["error"] = str(e)

        containers.append(info)

    return {"ok": True, "containers": containers}

# ===== FastAPI App =====
app = FastAPI(title="RPi Monitor (sampler)")

@app.on_event("startup")
def _start():
    global _thread
    _thread = threading.Thread(target=_sampler_loop, daemon=True)
    _thread.start()

@app.on_event("shutdown")
def _stopper():
    _stop.set()
    if _thread:
        _thread.join(timeout=1.0)

@app.get("/api/metrics", response_class=JSONResponse)
def api_metrics(_: bool = Depends(require_auth)):
    data = dict(LATEST)  # 影本，避免同時寫入
    data["docker"] = docker_containers()
    return data

@app.get("/", response_class=HTMLResponse)
def index(_: bool = Depends(require_auth)):
    return """
<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <script src="https://cdn.tailwindcss.com"></script>
  <title>RPi Monitor</title>
</head>
<body class="bg-slate-50">
  <div class="max-w-5xl mx-auto p-4 space-y-4">
    <h1 class="text-2xl font-bold">Raspberry Pi Monitor</h1>
    <div id="meta" class="text-slate-600 text-sm">載入中...</div>

    <div class="grid grid-cols-2 gap-3">
      <div class="col-span-1 bg-white p-3 rounded-xl shadow">
        <div class="text-slate-500 text-sm">CPU</div>
        <div id="cpu" class="text-xl font-semibold">--</div>
        <div id="temp" class="text-sm text-slate-500">Temp: --</div>
      </div>
      <div class="col-span-1 bg-white p-3 rounded-xl shadow">
        <div class="text-slate-500 text-sm">記憶體</div>
        <div id="mem" class="text-xl font-semibold">--</div>
      </div>
      <div class="col-span-1 bg-white p-3 rounded-xl shadow">
        <div class="text-slate-500 text-sm">系統磁碟</div>
        <div id="disk" class="text-xl font-semibold">--</div>
      </div>
      <div class="col-span-1 bg-white p-3 rounded-xl shadow">
        <div class="text-slate-500 text-sm">網路（近 1 秒）</div>
        <div id="net" class="text-xl font-semibold">--</div>
      </div>
    </div>

    <div class="bg-white p-3 rounded-xl shadow">
      <div class="flex items-center justify-between">
        <div class="text-slate-500 text-sm">Docker 容器</div>
        <button id="refresh" class="text-sm px-2 py-1 rounded bg-slate-800 text-white">立即刷新</button>
      </div>
      <div id="docker" class="mt-2 text-sm">載入中...</div>
    </div>
  </div>

<script>
function fmtBytes(n){
  if(n == null) return '--';
  const u=['B','KB','MB','GB','TB']; let i=0; let x=n;
  while(x>=1024 && i<u.length-1){x/=1024; i++}
  return x.toFixed(1)+' '+u[i];
}
async function load(){
  const r = await fetch('/api/metrics');
  const d = await r.json();
  document.getElementById('meta').textContent =
    `${d.hostname} • uptime ${(d.uptime_sec/3600).toFixed(1)}h • ${new Date(d.time).toLocaleString()}`;
  document.getElementById('cpu').textContent = `${(d.cpu_percent??0).toFixed(1)}%`;
  document.getElementById('temp').textContent = `Temp: ${d.cpu_temp_c?.toFixed?.(1) ?? '--'}°C`;
  document.getElementById('mem').textContent = `${d.mem.percent}%（${fmtBytes(d.mem.used)} / ${fmtBytes(d.mem.total)}）`;
  document.getElementById('disk').textContent = `${d.disk.percent}%（${fmtBytes(d.disk.used)} / ${fmtBytes(d.disk.total)}）`;
  document.getElementById('net').textContent = `↑ ${fmtBytes(d.net.tx_bps)}/s  ↓ ${fmtBytes(d.net.rx_bps)}/s`;

  const list = d.docker?.containers || [];
  let html = list.map(c => `
    <div class="border-b py-2">
      <b>${c.name}</b> (${c.image}) - <span class="text-gray-600">${c.state}</span><br>
      CPU: ${c.cpu_percent?.toFixed?.(1) ?? "--"}% |
      MEM: ${(c.mem_percent?.toFixed?.(1) ?? "--")}%
      (${c.mem_usage ? (c.mem_usage/1024/1024).toFixed(1)+' MB' : '--'} /
       ${c.mem_limit ? (c.mem_limit/1024/1024).toFixed(1)+' MB' : '--'})<br>
      Ports: ${(c.ports.map(p => (p.host_ip||"")+":"+p.host_port+"->"+p.container_port).join(", ")||"none")}
    </div>`).join('');
  document.getElementById('docker').innerHTML = html || "沒有容器";
}
document.getElementById('refresh').addEventListener('click', load);
load();
</script>
</body></html>
    """

# ====== End of file ======
