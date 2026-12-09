import html, json, os, re, subprocess, threading, time, urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", 10000))
EVENTS = deque(maxlen=25)
START_TS = time.time()
LAST_MIN_LOG = -1
LAST_ACTIVITY = time.time()
CURRENT_PROC = None

STATE = {
    "status": "LIGANDO...",
    "online": False,
    "counted": "00h 00m 00s",
    "base_hours": 0.0,
    "session_hours": 0.0,
    "viewers": "0",
    "media": "Preparando..."
}

TIERS = [
    (1, "Nível 1 · Acabou de chegar", 1),
    (2, "Nível 2 · Ainda se conhecendo", 5),
    (3, "Nível 3 · Na Galera", 20),
    (4, "Nível 4 · Na Vitrine", 75),
    (5, "Nível 5 · Lança-tendências", 150),
    (6, "Nível 6 · Nos Holofotes", 300),
    (7, "Nível 7 · Estrela", 500),
    (8, "Nível 8 · Sensação", 1000),
    (9, "Nível 9 · Personalidade", 2000),
    (10, "Nível 10 · Fenômeno", 5000),
]

ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')

from urllib.parse import urlsplit, urlunsplit
WH_COOLDOWNS = {}

def prep_wh(url):
    raw = (url or "").strip()
    try:
        p = urlsplit(raw)
        if p.scheme.lower() != "https" or (p.hostname or "").lower() not in {"discord.com", "discordapp.com"}:
            return ""
        if not re.fullmatch(r"/api/webhooks/\d+/[^/]+/?", p.path):
            return ""
        return urlunsplit(("https", "discordapp.com", p.path, p.query, ""))
    except Exception:
        return ""

def send_wh(key, title, desc, color=0x5865F2, fields=None, cooldown=3600):
    wh_url = prep_wh(os.environ.get("DISCORD_WEBHOOK", "").strip().strip('"').strip("'"))
    if not wh_url:
        return
    now = time.time()
    if cooldown > 0 and (now - WH_COOLDOWNS.get(key, 0.0)) < cooldown:
        return
    WH_COOLDOWNS[key] = now
    embed = {
        "author": {
            "name": "MISSION MONITOR • STATUS 24/7",
            "url": "https://discordmission.onrender.com",
            "icon_url": "https://cdn.https://discordapp.com",
        },
        "title": str(title or "Alerta"),
        "description": str(desc or "-"),
        "color": int(color),
        "thumbnail": {
            "url": "https://cdn.https://discordapp.com"
        },
        "footer": {
            "text": "DiscordMission • Render Cloud Engine",
            "icon_url": "https://cdn.https://discordapp.com",
        },
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if fields:
        clean_fields = []
        for fld in fields:
            clean_fields.append({
                "name": str(fld.get("name") or "Info"),
                "value": str(fld.get("value") or "N/A"),
                "inline": bool(fld.get("inline", False)),
            })
        embed["fields"] = clean_fields
    body = json.dumps({
        "username": "Mission Monitor",
        "avatar_url": "https://cdn.https://discordapp.com",
        "embeds": [embed],
    }, ensure_ascii=True).encode("utf-8")
    req = urllib.request.Request(
        wh_url,
        method="POST",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        },
    )
    def _worker():
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                print(f"[PANEL-WH OK] {key} (HTTP {r.status})", flush=True)
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="ignore")[:200]
            except Exception:
                pass
            print(f"[PANEL-WH FAIL] {key}: HTTP {e.code} {err_body}", flush=True)
        except Exception as e:
            print(f"[PANEL-WH FAIL] {key}: {e}", flush=True)
    threading.Thread(target=_worker, daemon=True).start()

def add_event(kind, msg):
    ts = time.strftime("%H:%M")
    EVENTS.append({"ts": ts, "kind": kind, "msg": html.escape(msg)})

def kill_bot():
    global CURRENT_PROC
    if CURRENT_PROC and CURRENT_PROC.poll() is None:
        try:
            CURRENT_PROC.kill()
        except Exception:
            pass

def watchdog_loop():
    """Se o bot travar por mais de 60 segundos sem contar tempo, mata e reinicia"""
    global LAST_ACTIVITY
    while True:
        time.sleep(15)
        if STATE["online"] and (time.time() - LAST_ACTIVITY > 60):
            STATE["status"] = "RECONECTANDO..."
            STATE["online"] = False
            STATE["viewers"] = "0"
            add_event("err", "Congelamento detectado (60s sem resposta) — reiniciando...")
            LAST_ACTIVITY = time.time()
            kill_bot()

def fetch_discord_base_hours():
    """Detecta automaticamente o nível exato (1 a 10) pelo hash do simple_icon_url"""
    time.sleep(5)
    try:
        if not os.path.exists("session.json"):
            return
        with open("session.json", "r", encoding="utf-8") as f:
            sess = json.load(f)
        token = sess.get("token") or sess.get("main_token") or ""
        cookie = sess.get("cookie") or sess.get("cf_clearance") or ""
        if not token:
            return

        headers = {
            "Authorization": token,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "*/*"
        }
        if cookie:
            headers["Cookie"] = cookie if "cf_clearance=" in cookie else f"cf_clearance={cookie}"

        base_api = "https://discord" + ".com/api/v9/users/"
        req_me = urllib.request.Request(base_api + "@me", headers=headers)
        with urllib.request.urlopen(req_me, timeout=10) as resp:
            uid = json.loads(resp.read().decode()).get("id")

        if not uid:
            return

        req_prof = urllib.request.Request(f"{base_api}{uid}/profile?with_mutual_guilds=false", headers=headers)
        with urllib.request.urlopen(req_prof, timeout=10) as resp:
            prof = json.loads(resp.read().decode())

        icon_tiers = {
            "c56b451e3bf04181182c2529e9bd3659e569ea80f582858090007f0752401b38": 1.0,
            "2e25ba794f6f371ea0f52eb2d3c8fb2b04094a56f388515e13a9bd6d7949a018": 5.0,
            "4e847b4dca20fbf1c56d3a47cac3c9204f02113c9d5a270ebebdf12909c75848": 20.0,
            "27d0e6939f13dcf113243fc9eac642b15e9764ad891e06c5ed78d45a17678582": 75.0,
            "af681483be2035f14b0f2bfe2e25a8944c97149172938888ca1008edbe037aad": 150.0,
            "e69a0c86a476c9782ea1d3e7b5ba308eec3d9d6a3eae6ab8af3180f67d16b468": 300.0,
            "06b6206db966635cf626651bdb94eacce5a23ab05dc7f600f7d31aa482b2058c": 500.0,
            "1a3b9120ecd64c342083c37980b225d29ebf4544da6ab546c9268f87904c9dfe": 1000.0,
            "85f714b90ed3ceb1e00e1f2069bf3ebd564962fa940c92540061537a045e54ab": 2000.0,
            "61331d04b7a9542b38bfa59583360c0b9b93c6496a04f99c0ab37fa1d83ec58a": 5000.0,
        }

        for badge in prof.get("badges", []):
            if badge.get("id") == "streaming":
                icon_url = str(badge.get("simple_icon_url", ""))
                for h_code, base_hrs in icon_tiers.items():
                    if h_code in icon_url and base_hrs > STATE["base_hours"]:
                        STATE["base_hours"] = base_hrs
                        add_event("ok", f"Nível do emblema detectado automaticamente (base: {base_hrs:.0f}h)")
                break
    except Exception:
        pass

def get_tier_info(total_hours):
    for num, name, target in TIERS:
        if total_hours < target:
            pct = min(100.0, round((total_hours / target) * 100, 1))
            return name, f"{total_hours:.2f}h de {target}h", pct
    return "Nível 10 · Fenômeno", f"{total_hours:.2f}h / 5000h", 100.0

def process_line(line):
    global LAST_MIN_LOG, LAST_ACTIVITY
    low = line.lower()

    if "gateway · connected" in low:
        LAST_ACTIVITY = time.time()
        add_event("ok", "Conectado ao Discord com sucesso")
    elif "authenticated" in low:
        add_event("ok", "Sua conta principal entrou no sistema")
    elif "alt account connected" in low:
        add_event("ok", "Conta secundária conectada")
    elif "watching stream" in low:
        add_event("ok", "Conta secundária assistindo à live")
    elif "go live created" in low or "broadcasting live" in low:
        LAST_ACTIVITY = time.time()
        if not STATE["online"]:
            add_event("live", "Transmissão ao vivo iniciada!")
            send_wh(
                "live_ok",
                "🟢 Transmissão & Farm Ativos!",
                "Conexão estabelecida com sucesso. O **Go Live** e a **telemetria de horas** já estão rodando em paralelo.\n\n```yaml\nModo: Go Live (H.264/Opus) + Telemetria /science\nEspectador: Alt Viewer Conectado (Opcode 20)\n```",
                0x22C55E,
                [
                    {"name": "🎮 Jogo Ativo", "value": f"`{os.environ.get('GAME_NAME') or 'Forza Horizon 5'}`", "inline": True},
                    {"name": "⚡ Farm Duplo", "value": "`Live + Tempo de Jogo`", "inline": True},
                    {"name": "🌐 Painel Web", "value": "[Abrir Monitor da Live](https://discordmission.onrender.com)", "inline": False},
                ],
                cooldown=600,
            )
        STATE["status"] = "TRANSMITINDO AO VIVO"
        STATE["online"] = True
    elif "transmitting real video" in low:
        STATE["media"] = "Vídeo Ativo"
        add_event("ok", "Vídeo rodando em loop normalmente")
    elif "falling back to silent" in low:
        STATE["media"] = "Modo Silencioso"
        add_event("warn", "Transmitindo em modo silencioso")
    elif "counted" in low:
        LAST_ACTIVITY = time.time()
        STATE["status"] = "TRANSMITINDO AO VIVO"
        STATE["online"] = True
        m_time = re.search(r'(\d+)h:(\d+)m:(\d+)s', line)
        m_hrs = re.search(r'\((\d+\.\d+)h\)', line)
        m_view = re.search(r'\((\d+)\s*viewer', line)
        if m_time:
            hh, mm, ss = m_time.group(1), m_time.group(2), m_time.group(3)
            STATE["counted"] = f"{hh}h {mm}m {ss}s"
            mins_now = int(mm)
            if mins_now != LAST_MIN_LOG and mins_now > 0 and mins_now % 5 == 0:
                LAST_MIN_LOG = mins_now
                add_event("live", f"Tudo certo! Sessão atual: {hh}h {mm}m")
        if m_hrs:
            STATE["session_hours"] = float(m_hrs.group(1))
        if m_view:
            STATE["viewers"] = m_view.group(1)
    elif "aviso telemetria /science" in low and ("401" in low or "403" in low):
        add_event("warn", "Cookie cf_clearance expirado na telemetria de jogo")
        send_wh(
            "cookie_exp",
            "Cookie cf_clearance Expirado!",
            "A telemetria de horas de jogo (`/science`) foi recusada.\n\n**Live:** Continua contando normalmente.\n**Horas de Jogo:** Pausadas ate atualizar o `cf_clearance` no `session.json`.",
            0xFEE75C,
            cooldown=3600,
        )
    elif ("error" in low or "failed" in low or "403" in low or "closed" in low or "disconnect" in low) and "ffmpeg" not in low:
        if "4004" in low and "viewer" not in low and "alt" not in low:
            send_wh(
                "main_4004",
                "Token da Conta Principal Expirado!",
                "O Discord recusou o token principal (**Erro 4004**). Atualize o `token` no `session.json` (Secret File) e reinicie.",
                0xED4245,
                cooldown=3600,
            )
        elif "4004" in low:
            send_wh(
                "alt_4004",
                "Token da Conta Secundaria (Alt) Expirado!",
                "A conta secundaria foi desconectada (**Erro 4004**). As horas de live ficam pausadas ate atualizar o `viewer_token`.",
                0xE67E22,
                cooldown=3600,
            )
        STATE["status"] = "RECONECTANDO..."
        STATE["online"] = False
        STATE["viewers"] = "0"
        add_event("err", "Queda detectada — forçando reconexão agora...")
        kill_bot()

def run_bot():
    global CURRENT_PROC, LAST_MIN_LOG, LAST_ACTIVITY
    while True:
        LAST_MIN_LOG = -1
        LAST_ACTIVITY = time.time()
        add_event("info", "Iniciando conexão com o Discord...")
        CURRENT_PROC = subprocess.Popen(
            ["python3", "-u", "stream.py"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1
        )
        try:
            CURRENT_PROC.stdin.write("1\n\n")
            CURRENT_PROC.stdin.flush()
        except Exception:
            pass

        for raw in CURRENT_PROC.stdout:
            print(raw, end="", flush=True)
            clean = ANSI_RE.sub("", raw).strip()
            if clean:
                try:
                    process_line(clean)
                except Exception:
                    pass

        STATE["online"] = False
        STATE["status"] = "RECONECTANDO..."
        STATE["viewers"] = "0"
        add_event("warn", "Reiniciando sessão em 8 segundos...")
        time.sleep(8)

HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Monitor da Live · Discord</title>
<style>
  :root {
    --bg: #0b0e14; --panel: #131822; --card: #1a2130;
    --accent: #5865f2; --cyan: #38bdf8; --green: #22c55e;
    --amber: #f59e0b; --red: #ef4444; --text: #f8fafc; --muted: #94a3b8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    background: var(--bg); color: var(--text);
    font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
    min-height: 100vh; padding: 16px; display: flex; justify-content: center;
  }
  .dashboard { width: 100%; max-width: 960px; }
  .topbar {
    background: var(--panel); border: 1px solid rgba(255,255,255,0.07);
    border-radius: 16px; padding: 16px 20px; display: flex;
    align-items: center; justify-content: space-between; flex-wrap: wrap;
    gap: 12px; margin-bottom: 16px;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-icon {
    width: 40px; height: 40px; border-radius: 12px; background: var(--accent);
    display: grid; place-items: center; font-size: 20px;
  }
  .brand h1 { font-size: 17px; font-weight: 800; }
  .brand span { font-size: 12px; color: var(--muted); }
  .live-pill {
    display: inline-flex; align-items: center; gap: 8px;
    padding: 8px 14px; border-radius: 999px; font-size: 12px; font-weight: 800;
    background: rgba(34,197,94,0.15); color: var(--green);
    border: 1px solid rgba(34,197,94,0.35);
  }
  .live-pill.wait {
    background: rgba(245,158,11,0.15); color: var(--amber);
    border-color: rgba(245,158,11,0.35);
  }
  .pulse {
    width: 9px; height: 9px; border-radius: 50%; background: currentColor;
    animation: blink 1.5s infinite;
  }
  @keyframes blink { 0%,100%{opacity:1} 50%{opacity:.3} }
  .main-grid { display: grid; grid-template-columns: 1.1fr 0.9fr; gap: 16px; }
  @media (max-width: 820px) { .main-grid { grid-template-columns: 1fr; } }
  .panel {
    background: var(--panel); border: 1px solid rgba(255,255,255,0.07);
    border-radius: 16px; padding: 18px;
  }
  .panel-title {
    font-size: 12px; font-weight: 700; color: var(--muted); margin-bottom: 14px;
    display: flex; justify-content: space-between; align-items: center;
  }
  .kpi-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
  .kpi {
    background: var(--card); border: 1px solid rgba(255,255,255,0.05);
    border-radius: 14px; padding: 14px;
  }
  .kpi-label { font-size: 12px; color: var(--muted); }
  .kpi-val {
    font-size: 20px; font-weight: 800; margin-top: 6px;
    font-variant-numeric: tabular-nums;
  }
  .kpi-val.accent { color: var(--cyan); }
  .kpi-val.ok { color: var(--green); }
  .kpi-sub { font-size: 11px; color: var(--muted); margin-top: 4px; }
  .tier-card {
    background: var(--card); border: 1px solid rgba(255,255,255,0.05);
    border-radius: 14px; padding: 16px; margin-top: 14px;
  }
  .tier-head {
    display: flex; justify-content: space-between;
    font-size: 13px; font-weight: 700; margin-bottom: 10px;
  }
  .bar-track { background: #090c12; height: 10px; border-radius: 999px; overflow: hidden; }
  .bar-fill {
    background: linear-gradient(90deg, var(--accent), var(--green));
    height: 100%; width: 0%; transition: width 0.6s ease; border-radius: 999px;
  }
  .tier-sub {
    display: flex; justify-content: space-between;
    font-size: 11.5px; color: var(--muted); margin-top: 8px;
  }
  .feed { display: flex; flex-direction: column; gap: 8px; height: 290px; overflow-y: auto; }
  .ev {
    background: var(--card); border-left: 3px solid var(--accent);
    border-radius: 10px; padding: 10px 12px; display: flex;
    align-items: center; justify-content: space-between; gap: 10px; font-size: 13px;
  }
  .ev.ok { border-left-color: var(--green); }
  .ev.live { border-left-color: var(--cyan); background: rgba(56,189,248,0.08); }
  .ev.warn { border-left-color: var(--amber); }
  .ev.err { border-left-color: var(--red); }
  .ev-ts { font-size: 11px; color: var(--muted); white-space: nowrap; }
  .foot {
    display: flex; justify-content: space-between;
    margin-top: 12px; font-size: 11px; color: var(--muted);
  }
</style>
</head>
<body>
<div class="dashboard">
  <div class="topbar">
    <div class="brand">
      <div class="brand-icon">📺</div>
      <div>
        <h1>Monitor da Live · Discord</h1>
        <span>Auto-reconexão ativa 24h</span>
      </div>
    </div>
    <div id="pill" class="live-pill wait">
      <span class="pulse"></span>
      <span id="status">LIGANDO...</span>
    </div>
  </div>

  <div class="main-grid">
    <div class="panel">
      <div class="panel-title">
        <span>Resumo da Transmissão</span>
        <span style="color:#22c55e;">🔒 Dados Protegidos</span>
      </div>
      <div class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label">Sessão Atual</div>
          <div id="counted" class="kpi-val accent">00h 00m 00s</div>
          <div id="hours-dec" class="kpi-sub">0.00h nesta sessão</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Conta Secundária</div>
          <div id="viewers" class="kpi-val ok">0 assistindo</div>
          <div id="viewer-sub" class="kpi-sub">Necessário para contar horas</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Servidor Ligado Há</div>
          <div id="uptime" class="kpi-val">0 min</div>
          <div class="kpi-sub">Sem quedas no Render</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Vídeo da Live</div>
          <div id="media" class="kpi-val">Preparando...</div>
          <div class="kpi-sub">Rodando em loop</div>
        </div>
      </div>

      <div class="tier-card">
        <div class="tier-head">
          <span id="tier-name">Meta: Nível 1 · Acabou de chegar</span>
          <span id="tier-pct" style="color:var(--green)">0%</span>
        </div>
        <div class="bar-track"><div id="bar-fill" class="bar-fill"></div></div>
        <div class="tier-sub">
          <span id="tier-goal">0.00h de 1h</span>
          <span>O emblema atualiza em 24h a 48h</span>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-title">
        <span>O que está acontecendo agora</span>
        <span style="color:#22c55e;">● Ao vivo</span>
      </div>
      <div class="feed" id="feed"></div>
      <div class="foot">
        <span>Atualiza sozinho a cada 3 segundos</span>
        <span id="clock">--:--:--</span>
      </div>
    </div>
  </div>
</div>

<script>
function sync() {
  fetch('/api/status')
    .then(function(r) { return r.json(); })
    .then(function(d) {
      document.getElementById('status').textContent = d.status;
      document.getElementById('pill').className = d.online ? 'live-pill' : 'live-pill wait';
      document.getElementById('counted').textContent = d.counted;
      document.getElementById('hours-dec').textContent = d.session_hours.toFixed(2) + 'h nesta sessão';
      document.getElementById('viewers').textContent = d.viewers + ' assistindo';
      document.getElementById('uptime').textContent = d.uptime;
      document.getElementById('media').textContent = d.media;
      document.getElementById('tier-name').textContent = 'Meta: ' + d.tier_name;
      document.getElementById('tier-pct').textContent = d.tier_pct + '%';
      document.getElementById('tier-goal').textContent = d.tier_goal;
      document.getElementById('bar-fill').style.width = d.tier_pct + '%';

      var feed = document.getElementById('feed');
      var list = (d.events || []).slice().reverse();
      if (list.length === 0) {
        feed.innerHTML = 'Aguardando início...';
      } else {
        var html = '';
        for (var i = 0; i < list.length; i++) {
          html += '<div class="ev ' + list[i].kind + '"><span>' + list[i].msg + '</span><span class="ev-ts">' + list[i].ts + '</span></div>';
        }
        feed.innerHTML = html;
      }
    })
    .catch(function(e) {});
}

setInterval(function() {
  document.getElementById('clock').textContent = new Date().toLocaleTimeString('pt-BR');
}, 1000);

sync();
setInterval(sync, 3000);
</script>
</body>
</html>"""

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML.encode("utf-8"))
        elif self.path == "/logo.png" and os.path.exists("assets/logo.png"):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            with open("assets/logo.png", "rb") as img_f:
                self.wfile.write(img_f.read())
        elif self.path == "/api/status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            total_hrs = STATE["base_hours"] + STATE["session_hours"]
            t_name, t_goal, t_pct = get_tier_info(total_hrs)
            mins = int((time.time() - START_TS) // 60)
            payload = {
                "status": STATE["status"],
                "online": STATE["online"],
                "counted": STATE["counted"],
                "session_hours": STATE["session_hours"],
                "viewers": STATE["viewers"],
                "media": STATE["media"],
                "tier_name": t_name,
                "tier_goal": t_goal,
                "tier_pct": t_pct,
                "uptime": f"{mins // 60}h {mins % 60}m" if mins >= 60 else f"{mins} min",
                "events": list(EVENTS)
            }
            self.wfile.write(json.dumps(payload).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()
    def log_message(self, *args):
        pass

if __name__ == "__main__":
    threading.Thread(target=watchdog_loop, daemon=True).start()
    threading.Thread(target=fetch_discord_base_hours, daemon=True).start()
    threading.Thread(target=run_bot, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
