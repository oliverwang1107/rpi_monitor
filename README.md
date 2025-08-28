RPi Mobile Monitor（FastAPI + Scriptable）

在 iPhone 桌面小工具（Widget）上監看 Raspberry Pi：CPU 使用率與溫度、記憶體、磁碟、網路速率、以及 Docker 容器詳情（CPU%、記憶體、Ports）。

    架構：Pi 上跑 FastAPI 提供 /api/metrics；iPhone 用 Scriptable 小工具抓取並顯示。建議透過 Tailscale 私網連線（避免對外網曝露）。

✨ 功能

    系統資訊：主機名、Uptime、CPU%、CPU 溫度、記憶體、系統磁碟、近 1 秒網路上/下行。

    Docker 詳情：ID、Name、Image、State、Ports、容器 CPU%、記憶體用量/百分比。

    穩定數據：背景取樣器每秒更新（CPU%、網速），API 回快取，數據更穩定、響應更快。

    安全：HTTP Basic Auth（帳密可用環境變數設定）。

    前端：/ 行動友善儀表頁；/api/metrics 提供 JSON。

📦 需求

    Raspberry Pi（64-bit OS 建議）

    Python 3.9+、pip、python3-venv

    套件：fastapi、uvicorn[standard]、psutil、docker

    （可選）Docker 執行中，且服務帳號具 /var/run/docker.sock 存取（把帳號加到 docker 群組）

    iPhone 安裝 Scriptable（App Store）

    （推薦）Tailscale（手機安全連回 Pi）

⚡ 快速開始（手動啟動）

    下例以專案目錄 ~/rpi_monitor，主程式 app.py（已包含背景取樣與 Docker 詳情）。

Bash

# 建立與安裝
mkdir -p ~/rpi_monitor && cd ~/rpi_monitor
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip wheel
pip install fastapi uvicorn[standard] psutil docker

# 啟動（請自行調整帳密/位址/埠）
export BASIC_USER=pi BASIC_PASS=changeme HOST=0.0.0.0 PORT=7000
uvicorn app:app --host "$HOST" --port "$PORT"

測試：
Bash

# Pi 本機
curl -u pi:changeme http://127.0.0.1:7000/api/metrics

    其他裝置（例如 iPhone 經 Tailscale）

        儀表頁（需要 Basic Auth）：http://<Pi的IP或Tailscale IP>:7000/

        JSON API：http://<Pi的IP或Tailscale IP>:7000/api/metrics

🛠️ systemd 常駐（建議）

以家目錄為例，使用者帳號請換成你的（例如 yaya）。

1) 環境變數檔

Bash

sudo tee /etc/default/rpi-monitor >/dev/null <<'EOF'
BASIC_USER=pi
BASIC_PASS=changeme
PORT=7000
HOST=0.0.0.0      # 僅允許 Tailscale 時可改成你的 tailnet IP
EOF

2) 服務檔（家目錄路徑）

Bash

sudo tee /etc/systemd/system/rpi-monitor.service >/dev/null <<'EOF'
[Unit]
Description=RPi FastAPI Monitor (Uvicorn)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=/etc/default/rpi-monitor
User=YOUR_USER
Group=YOUR_USER
WorkingDirectory=/home/YOUR_USER/rpi_monitor
ExecStart=/home/YOUR_USER/rpi_monitor/.venv/bin/uvicorn app:app --host ${HOST} --port ${PORT} --no-access-log
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

套用

把 YOUR_USER 換成你的帳號，例如 yaya：
Bash

sudo sed -i "s/YOUR_USER/$(whoami)/g" /etc/systemd/system/rpi-monitor.service
sudo systemctl daemon-reload
sudo systemctl enable --now rpi-monitor
systemctl status rpi-monitor --no-pager -l

Docker 權限

若要讀容器統計資料，讓服務帳號加入 docker 群組：
Bash

sudo usermod -aG docker $(whoami)
sudo systemctl restart rpi-monitor

📱 iPhone：Scriptable 小工具

    App Store 安裝 Scriptable。

    新增腳本，貼上以下程式，修改 BASE / USER / PASS 後先在 App 內執行一次確認。

    主畫面長按 →「＋」→ 新增 Scriptable 小工具 → 編輯小工具 → 指定該腳本。

<details>
<summary><code>RPi Monitor Widget（Scriptable 腳本）</code></summary>
JavaScript

/** RPi Monitor Widget (Scriptable) */
const BASE = "http://100.88.34.1:7000"; // 你的 Pi 位址（建議 Tailscale IP:7000）
const USER = "pi";
const PASS = "changeme";
const TIMEOUT_MS = 5000, AUTO_REFRESH_MIN = 3;

const P=10, FONT_TITLE=Font.boldSystemFont(14),
      FONT_NUM=Font.boldSystemFont(16), FONT_DIM=Font.systemFont(11), FONT_MICRO=Font.systemFont(10);

function b64(s){ return Data.fromString(s).toBase64String(); }
function fmtPct(x){ return (x==null||isNaN(x)) ? "--" : `${x.toFixed(0)}%`; }
function fmt1(x){ return (x==null||isNaN(x)) ? "--" : x.toFixed(1); }
function fmtTemp(t){ return (t==null||isNaN(t)) ? "--" : `${t.toFixed(1)}°C`; }
function fmtBytes(n){ if(n==null||isNaN(n)) return "--"; const u=['B','KB','MB','GB','TB']; let i=0,x=n; while(x>=1024&&i<u.length-1){x/=1024;i++;} return `${x.toFixed(1)} ${u[i]}`; }
function fmtSpeed(n){ return (n==null) ? "--" : `${fmtBytes(n)}/s`; }
function tempColor(t){ if(t==null||isNaN(t)) return Color.gray(); if(t<65) return Color.green(); if(t<80) return Color.orange(); return Color.red(); }

async function fetchJSON(url){
  const req = new Request(url);
  req.timeoutInterval = TIMEOUT_MS/1000;
  req.headers = { Authorization: `Basic ${b64(`${USER}:${PASS}`)}` };
  return await req.loadJSON();
}
function rowKV(stack, k, v, vColor=null){
  const row = stack.addStack(); row.layoutHorizontally(); row.centerAlignContent();
  const l=row.addText(k); l.font=FONT_DIM; l.textColor=Color.gray(); row.addSpacer();
  const r=row.addText(v); r.font=FONT_NUM; if(vColor) r.textColor=vColor; stack.addSpacer(4);
}
async function createWidget(){
  const w = new ListWidget(); w.setPadding(P,P,P,P);
  w.backgroundColor = Color.dynamic(Color.white(), Color.black());
  w.url = `${BASE}/`;
  try{
    const d = await fetchJSON(`${BASE}/api/metrics`);
    const title = w.addText(`${d.hostname || 'RPi'}  •  ${(d.uptime_sec/3600).toFixed(1)}h`);
    title.font = FONT_TITLE; title.textColor = Color.dynamic(Color.black(), Color.white()); w.addSpacer(6);
    rowKV(w, "CPU", `${fmt1(d.cpu_percent)}%   •   ${fmtTemp(d.cpu_temp_c)}`, tempColor(d.cpu_temp_c));
    rowKV(w, "RAM", `${fmtPct(d.mem?.percent)}   •   ${fmtBytes(d.mem?.used)} / ${fmtBytes(d.mem?.total)}`);
    rowKV(w, "Disk", `${fmtPct(d.disk?.percent)}   •   ${fmtBytes(d.disk?.used)} / ${fmtBytes(d.disk?.total)}`);
    rowKV(w, "Net", `↑ ${fmtSpeed(d.net?.tx_bps)}   ↓ ${fmtSpeed(d.net?.rx_bps)}`);
    const list = (d.docker && d.docker.containers) ? d.docker.containers : [];
    const run = list.filter(c => c.state === 'running').length;
    rowKV(w, "Docker", `${run}/${list.length}`);
    const hint = w.addText(`更新：${new Date(d.time).toLocaleString()}`); hint.font=FONT_MICRO; hint.textColor=Color.gray();
    w.refreshAfterDate = new Date(Date.now() + AUTO_REFRESH_MIN*60*1000);
  }catch(e){
    const err = w.addText("連線失敗：\n" + e);
    err.font = FONT_DIM; err.textColor = Color.red();
    w.refreshAfterDate = new Date(Date.now() + 60*1000);
  }
  return w;
}
const widget = await createWidget();
if (config.runsInWidget) Script.setWidget(widget); else await widget.presentMedium();
Script.complete();

</details>

    iOS 更新頻率由系統裁量，通常 5–15 分更新一次；若要即時告警，請在 Pi 端做推播（見下）。

🔔（可選）健康檢查與告警

    健康檢查：每分鐘打一次 /api/metrics，失敗自動 systemctl restart rpi-monitor。

    推播告警：用 apprise 對 LINE/Telegram/Discord 發送（如溫度超標、容器停止）。

    需要的話可另見 docs/healthcheck.md 或請參考專案 Issues/Wiki。

🧪 API

    GET /api/metrics（需 Basic Auth）：回傳
    JSON

    {
      "hostname": "...",
      "time": "ISO8601Z",
      "uptime_sec": 12345,
      "cpu_percent": 12.3,
      "cpu_temp_c": 48.2,
      "mem": {
        "total": 0,
        "used": 0,
        "percent": 0.0
      },
      "disk": {
        "total": 0,
        "used": 0,
        "percent": 0.0
      },
      "net": {
        "bytes_sent": 0,
        "bytes_recv": 0,
        "tx_bps": 0,
        "rx_bps": 0
      },
      "docker": {
        "ok": true,
        "containers": [
          {
            "id": "...",
            "name": "...",
            "image": "...",
            "state": "running",
            "ports": [
              {
                "container_port": "80/tcp",
                "host_ip": "0.0.0.0",
                "host_port": "8080"
              }
            ],
            "cpu_percent": 0.5,
            "mem_usage": 12345678,
            "mem_limit": 536870912,
            "mem_percent": 2.3
          }
        ]
      }
    }

    GET /：行動友善頁（內部呼叫 /api/metrics 呈現表格）。

🧯 疑難排解（FAQ）

    status=217/USER：service 的 User= / Group= 指向不存在的帳號/群組。→ 改成你的帳號（如 yaya）。

    status=226/NAMESPACE + Failed to set up mount namespacing ...：WorkingDirectory 或 sandbox 的 ReadWritePaths 指到不存在的資料夾。→ 修正路徑或先移除 sandbox 設定。

    permission denied /var/run/docker.sock：服務帳號不在 docker 群組。→ sudo usermod -aG docker <user> 後重啟 service。

    瀏覽 / 出現 {"detail":"Not Found"}：請打 /api/metrics（或更新到包含前端頁的 app 版本）。

    Widget 更新不即時：iOS 由系統排程；需要即時性用 Pi 端推播。