/**
 * RPi Monitor Widget (Scriptable)
 * 顯示：CPU%、CPU溫度、RAM%、Disk%、Docker(running/total)、網速(近1秒)、Uptime
 * 後端：FastAPI /api/metrics（需 Basic Auth）
 *
 * 提示：
 * - 建議把 BASE 設成 Tailscale IP，例如 "http://100.88.xx.yy:7000"
 * - 點擊小工具可直接開啟後端首頁（/）
 */

// === 依你的環境修改 ===
const BASE = "http://100.88.34.1:7000"; // 你的 Pi 位置（例：Tailscale IP:7000）
const USER = "pi";                       // BASIC_USER
const PASS = "changeme";                 // BASIC_PASS
const TIMEOUT_MS = 5000;                 // 請求逾時
const AUTO_REFRESH_MIN = 3;              // 建議刷新；真正由 iOS 排程決定

// === 版面與樣式 ===
const P = 10;                            // padding
const FONT_TITLE = Font.boldSystemFont(14);
const FONT_NUM   = Font.boldSystemFont(16);
const FONT_DIM   = Font.systemFont(11);
const FONT_MICRO = Font.systemFont(10);

function b64(s){ return Data.fromString(s).toBase64String(); }
function fmtPct(x){ return (x==null||isNaN(x)) ? "--" : `${x.toFixed(0)}%`; }
function fmt1(x){ return (x==null||isNaN(x)) ? "--" : x.toFixed(1); }
function fmtTemp(t){ return (t==null||isNaN(t)) ? "--" : `${t.toFixed(1)}°C`; }
function fmtBytes(n){
  if(n==null || isNaN(n)) return "--";
  const u=['B','KB','MB','GB','TB']; let i=0; let x=n;
  while(x>=1024 && i<u.length-1){ x/=1024; i++; }
  return `${x.toFixed(1)} ${u[i]}`;
}
function fmtSpeed(n){ return (n==null) ? "--" : `${fmtBytes(n)}/s`; }

function tempColor(t){
  if(t==null || isNaN(t)) return Color.gray();
  if(t < 65) return Color.green();
  if(t < 80) return Color.orange();
  return Color.red();
}

async function fetchJSON(url){
  const req = new Request(url);
  req.timeoutInterval = TIMEOUT_MS/1000;
  req.headers = { "Authorization": `Basic ${b64(`${USER}:${PASS}`)}` };
  return await req.loadJSON();
}

function rowKV(stack, k, v, vColor=null){
  const row = stack.addStack();
  row.layoutHorizontally(); row.centerAlignContent();
  const l = row.addText(k); l.font = FONT_DIM; l.textColor = Color.gray();
  row.addSpacer();
  const r = row.addText(v); r.font = FONT_NUM; if(vColor) r.textColor = vColor;
  stack.addSpacer(4);
}

async function createWidget(){
  const w = new ListWidget();
  w.setPadding(P,P,P,P);
  w.backgroundColor = Color.dynamic(Color.white(), Color.black());
  w.url = `${BASE}/`; // 點小工具開後端首頁

  try{
    const d = await fetchJSON(`${BASE}/api/metrics`);

    const title = w.addText(`${d.hostname || 'RPi'}  •  ${(d.uptime_sec/3600).toFixed(1)}h`);
    title.font = FONT_TITLE;
    title.textColor = Color.dynamic(Color.black(), Color.white());
    w.addSpacer(6);

    // CPU + Temp
    rowKV(w, "CPU", `${fmt1(d.cpu_percent)}%   •   ${fmtTemp(d.cpu_temp_c)}`, tempColor(d.cpu_temp_c));
    // RAM
    rowKV(w, "RAM", `${fmtPct(d.mem?.percent)}   •   ${fmtBytes(d.mem?.used)} / ${fmtBytes(d.mem?.total)}`);
    // Disk
    rowKV(w, "Disk", `${fmtPct(d.disk?.percent)}   •   ${fmtBytes(d.disk?.used)} / ${fmtBytes(d.disk?.total)}`);
    // Net (近1秒)
    rowKV(w, "Net", `↑ ${fmtSpeed(d.net?.tx_bps)}   ↓ ${fmtSpeed(d.net?.rx_bps)}`);

    // Docker running / total
    const list = (d.docker && d.docker.containers) ? d.docker.containers : [];
    const run = list.filter(c => c.state === 'running').length;
    rowKV(w, "Docker", `${run}/${list.length}`);

    // 更新提示
    const hint = w.addText(`更新：${new Date(d.time).toLocaleString()}`);
    hint.font = FONT_MICRO; hint.textColor = Color.gray();

    // 建議刷新時間
    w.refreshAfterDate = new Date(Date.now() + AUTO_REFRESH_MIN*60*1000);
  }catch(e){
    const err = w.addText("連線失敗：\n" + e);
    err.font = FONT_DIM; err.textColor = Color.red();
    w.refreshAfterDate = new Date(Date.now() + 60*1000);
  }
  return w;
}

// 預覽 / Widget 模式
const widget = await createWidget();
if (config.runsInWidget) {
  Script.setWidget(widget);
} else {
  // 你可改成 presentSmall()/presentLarge()
  await widget.presentMedium();
}
Script.complete();
