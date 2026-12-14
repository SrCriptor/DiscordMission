import html, json, os, re, subprocess, threading, time, urllib.request
import urllib.error
import http.client
import hmac
import secrets
from http.cookies import CookieError, SimpleCookie
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from stream import GAME_NAME, GAME_APP_ID, GAME_EXE

PORT = int(os.environ.get("PORT", 10000))
SESSION_JSON_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "session.json"
)
EVENTS = deque(maxlen=25)
ADMIN_EVENTS = deque(maxlen=200)
ADMIN_SESSIONS = {}
ADMIN_SESSION_LOCK = threading.RLock()
ADMIN_LOGIN_FAILURES = {}
ADMIN_LOGIN_LOCK = threading.Lock()
ADMIN_SESSION_MAX_AGE = 3600
START_TS = time.time()
LAST_MIN_LOG = -1
LAST_ACTIVITY = time.time()
CURRENT_PROC = None
BOT_STOPPED = False
BOT_STOPPED_LOCK = threading.Lock()
MANUAL_START_PENDING = False

STATE = {
    "status": "LIGANDO...",
    "online": False,
    "counted": "00h 00m 00s",
    "base_hours": 0.0,
    "session_hours": 0.0,
    "viewers": "0",
    "call_members": "0",
    "media": "Preparando...",
    "game_status": "Iniciando...",
    "game_name": GAME_NAME,
    "reconnects": 0,
}


def bot_is_stopped():
    with BOT_STOPPED_LOCK:
        return BOT_STOPPED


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

TIER_BADGES = {
    1: ("c56b451e3bf04181182c2529e9bd3659e569ea80f582858090007f0752401b38", "#C8EDFF"),
    2: ("2e25ba794f6f371ea0f52eb2d3c8fb2b04094a56f388515e13a9bd6d7949a018", "#B3EC88"),
    3: ("4e847b4dca20fbf1c56d3a47cac3c9204f02113c9d5a270ebebdf12909c75848", "#95FF93"),
    4: ("27d0e6939f13dcf113243fc9eac642b15e9764ad891e06c5ed78d45a17678582", "#49FFEC"),
    5: ("af681483be2035f14b0f2bfe2e25a8944c97149172938888ca1008edbe037aad", "#4EE7FF"),
    6: ("e69a0c86a476c9782ea1d3e7b5ba308eec3d9d6a3eae6ab8af3180f67d16b468", "#7FDBFF"),
    7: ("06b6206db966635cf626651bdb94eacce5a23ab05dc7f600f7d31aa482b2058c", "#D3B7FF"),
    8: ("1a3b9120ecd64c342083c37980b225d29ebf4544da6ab546c9268f87904c9dfe", "#FF73EA"),
    9: ("85f714b90ed3ceb1e00e1f2069bf3ebd564962fa940c92540061537a045e54ab", "#FF5275"),
    10: ("61331d04b7a9542b38bfa59583360c0b9b93c6496a04f99c0ab37fa1d83ec58a", "#F5CC30"),
}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
TERMINAL_ESCAPE_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])"
)
LABEL_RE = re.compile(r"\d{2}:\d{2}:\d{2}\s+\S+\s+([a-z_]+)\s+·")
STDIN_RULES = [
    ("paste your discord account token", lambda: os.environ.get("DISCORD_TOKEN", "")),
    (
        "paste your cf_clearance cookie header",
        lambda: os.environ.get("DISCORD_COOKIE", ""),
    ),
    ("voice channel id (or link)", lambda: os.environ.get("CHANNEL_ID", "")),
    ("try entering channel id again?", lambda: "y"),
    ("start live stream", lambda: "1"),
    ("press enter to return to menu", lambda: ""),
]

from urllib.parse import parse_qs, urlsplit, urlunsplit

WH_COOLDOWNS = {}


def line_label(line: str) -> str:
    m = LABEL_RE.search(line)
    return m.group(1) if m else ""


def prep_wh(url):
    raw = (url or "").strip()
    try:
        p = urlsplit(raw)
        if p.scheme.lower() != "https" or (p.hostname or "").lower() not in {
            "discord.com",
            "discordapp.com",
        }:
            return ""
        if not re.fullmatch(r"/api/webhooks/\d+/[^/]+/?", p.path):
            return ""
        return urlunsplit(("https", "discordapp.com", p.path, p.query, ""))
    except Exception:
        return ""


def send_wh(key, title, desc, color=0x5865F2, fields=None, cooldown=3600):
    wh_url = prep_wh(
        os.environ.get("DISCORD_WEBHOOK", "").strip().strip('"').strip("'")
    )
    if not wh_url:
        return
    now = time.time()
    if cooldown > 0 and (now - WH_COOLDOWNS.get(key, 0.0)) < cooldown:
        return
    WH_COOLDOWNS[key] = now
    avatar_url = "https://discordmission.onrender.com/webhook-avatar.png"
    embed = {
        "title": str(title or "Atualização do monitoramento")[:256],
        "description": str(desc or "Sem detalhes adicionais.")[:4096],
        "color": int(color),
        "thumbnail": {
            "url": "https://discordmission.onrender.com/logo.png",
        },
        "footer": {
            "text": "DiscordMission • Render Cloud Engine",
            "icon_url": avatar_url,
        },
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if fields:
        clean_fields = []
        for fld in fields[:25]:
            clean_fields.append(
                {
                    "name": str(fld.get("name") or "Detalhes")[:256],
                    "value": str(fld.get("value") or "Não informado.")[:1024],
                    "inline": bool(fld.get("inline", False)),
                }
            )
        embed["fields"] = clean_fields
    body = json.dumps(
        {
            "username": "MISSION MONITOR • STATUS 24/7",
            "avatar_url": avatar_url,
            "allowed_mentions": {"parse": []},
            "embeds": [embed],
        },
        ensure_ascii=True,
    ).encode("utf-8")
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


def live_status_fields(game_name, origin, farm_mode, transmission, viewers):
    return [
        {"name": "🎯 Jogo Ativo", "value": f"`{game_name}`", "inline": True},
        {"name": "🕹️ Origem", "value": origin, "inline": True},
        {"name": "⚡ Farm Duplo", "value": f"`{farm_mode}`", "inline": True},
        {"name": "📡 Transmissão", "value": f"`{transmission}`", "inline": True},
        {"name": "👥 Espectadores", "value": f"`{viewers} assistindo`", "inline": True},
        {
            "name": "🌐 Painel Web",
            "value": "[Abrir Painel](https://discordmission.onrender.com)",
            "inline": True,
        },
    ]


def send_live_webhook_after_start():
    global MANUAL_START_PENDING
    time.sleep(2)
    if not STATE["online"]:
        return
    with BOT_STOPPED_LOCK:
        if BOT_STOPPED:
            return
        manual_start = MANUAL_START_PENDING
        if manual_start:
            MANUAL_START_PENDING = False
    viewers = max(0, int(STATE.get("viewers") or 0))
    game_name = GAME_NAME
    if manual_start:
        send_wh(
            "live_ok",
            "▶️ Transmissão Iniciada pelo Admin",
            "Transmissão iniciada manualmente pelo Painel Admin (/admin). A ação foi solicitada pelo administrador e não por uma reinicialização automática do Render.",
            0x22C55E,
            live_status_fields(
                game_name,
                "Painel Admin (/admin) · Manual",
                "Live + Jogo",
                "Ativa (Go Live)",
                viewers,
            ),
            cooldown=600,
        )
        return
    send_wh(
        "live_ok",
        "🟢 Transmissão & Farm Ativos",
        "Conexão estabelecida com sucesso.\nO **Go Live** (`H.264/Opus`) e a telemetria (`/science`) já estão operando em paralelo.",
        0x22C55E,
        live_status_fields(
            game_name,
            "Render Cloud · Automático",
            "Live + Jogo",
            "Ativa (Go Live)",
            viewers,
        ),
        cooldown=600,
    )


def add_event(kind, msg):
    ts = time.strftime("%H:%M")
    EVENTS.append({"ts": ts, "kind": kind, "msg": html.escape(msg)})


def load_admin_credentials():
    try:
        with open(SESSION_JSON_PATH, "r", encoding="utf-8") as session_file:
            session_data = json.load(session_file)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(session_data, dict):
        return None
    admin = session_data.get("admin")
    if not isinstance(admin, dict):
        return None
    username = admin.get("username")
    password = admin.get("password")
    if (
        not isinstance(username, str)
        or not username
        or not isinstance(password, str)
        or not password
    ):
        return None
    return username, password


def admin_username_matches(submitted, expected):
    if not submitted or not expected:
        return False
    submitted = submitted[0].casefold() + submitted[1:]
    expected = expected[0].casefold() + expected[1:]
    return hmac.compare_digest(submitted.encode("utf-8"), expected.encode("utf-8"))


def has_admin_session(cookie_header):
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header or "")
    except CookieError:
        return False
    session_cookie = cookies.get("admin_session")
    session_id = session_cookie.value if session_cookie else ""
    if not session_id:
        return False
    now = time.time()
    with ADMIN_SESSION_LOCK:
        expires_at = ADMIN_SESSIONS.get(session_id)
        if expires_at is None:
            return False
        if expires_at <= now:
            ADMIN_SESSIONS.pop(session_id, None)
            return False
        return True


def create_admin_session():
    now = time.time()
    session_id = secrets.token_urlsafe(32)
    with ADMIN_SESSION_LOCK:
        for existing_id, expires_at in list(ADMIN_SESSIONS.items()):
            if expires_at <= now:
                ADMIN_SESSIONS.pop(existing_id, None)
        ADMIN_SESSIONS[session_id] = now + ADMIN_SESSION_MAX_AGE
    return session_id


def revoke_admin_session(cookie_header):
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header or "")
    except CookieError:
        return
    session_cookie = cookies.get("admin_session")
    if session_cookie:
        with ADMIN_SESSION_LOCK:
            ADMIN_SESSIONS.pop(session_cookie.value, None)


def admin_login_limited(remote_ip):
    now = time.monotonic()
    with ADMIN_LOGIN_LOCK:
        for ip, attempts in list(ADMIN_LOGIN_FAILURES.items()):
            recent = [attempt for attempt in attempts if now - attempt < 900]
            if recent:
                ADMIN_LOGIN_FAILURES[ip] = recent
            else:
                ADMIN_LOGIN_FAILURES.pop(ip, None)
        return len(ADMIN_LOGIN_FAILURES.get(remote_ip, [])) >= 5


def record_admin_login_failure(remote_ip):
    with ADMIN_LOGIN_LOCK:
        if remote_ip not in ADMIN_LOGIN_FAILURES and len(ADMIN_LOGIN_FAILURES) >= 1024:
            oldest_ip = next(iter(ADMIN_LOGIN_FAILURES))
            ADMIN_LOGIN_FAILURES.pop(oldest_ip, None)
        ADMIN_LOGIN_FAILURES.setdefault(remote_ip, []).append(time.monotonic())


def redact_admin_log(line):
    line = re.sub(
        r"(?i)(\b(?:cookie|set-cookie)\b\s*[:=]\s*)[^\r\n]+",
        r"\1[REDACTED]",
        line,
    )
    line = re.sub(
        r"""(?i)(["']?(?:authorization|[\w.-]*(?:token|cookie|secret|password|session[_-]?id|stream[_-]?key|user[_-]?id|guild[_-]?id|channel[_-]?id|server[_-]?id|ssrc)|cf_clearance)["']?\s*:\s*["']?)([^"'\s,}]+)""",
        r"\1[REDACTED]",
        line,
    )
    line = re.sub(
        r"(?i)(\b(?:authorization|[\w.-]*(?:token|cookie|secret|password|session[_-]?id|stream[_-]?key|user[_-]?id|guild[_-]?id|channel[_-]?id|server[_-]?id|ssrc)|cf_clearance)\b\s*[:=]\s*)(?:Bearer\s+)?([^\s,;&]+)",
        r"\1[REDACTED]",
        line,
    )
    line = re.sub(
        r"(?i)([?&](?:[\w.-]*(?:token|secret|password|session[_-]?id|stream[_-]?key)|key)=)[^&\s]+",
        r"\1[REDACTED]",
        line,
    )
    line = re.sub(
        r"(?i)(gateway authenticated\s*\()[^)]*(\))", r"\1[account hidden]\2", line
    )
    line = re.sub(
        r"(?i)(alt account connected\s*\()[^)]*(\))", r"\1[account hidden]\2", line
    )
    line = re.sub(r"(?i)(server verified:\s*).+", r"\1[server details hidden]", line)
    line = re.sub(
        r"(?i)(voice channel verified:\s*)#[^\r\n]*",
        r"\1[channel details hidden]",
        line,
    )
    line = re.sub(
        r"(?i)(alt account joined voice channel\s*)#?[^\s(]+(?:\s*\([^)]*\))?",
        r"\1[channel hidden]",
        line,
    )
    line = re.sub(
        r"(?i)(voice channel connection detected:\s*)#[^\r\n]*",
        r"\1[channel hidden]",
        line,
    )
    line = re.sub(
        r"(?i)(user moved to another voice channel\s*\()[^)]*(\))",
        r"\1[channel hidden]\2",
        line,
    )
    line = re.sub(r"(?i)(voice server:\s*)[^\s\r\n]+", r"\1[endpoint hidden]", line)
    line = re.sub(
        r"(?i)(voice state updated\s*\(session:\s*)[^)]+", r"\1[session hidden]", line
    )
    return re.sub(r"(?i)(ssrc\s*=\s*)\d+", r"\1[redacted]", line)


def add_admin_event(line):
    safe_line = TERMINAL_ESCAPE_RE.sub("", line)
    safe_line = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", safe_line).strip()
    if not safe_line or re.fullmatch(r"[\s╔╗╚╝╠╣╦╩╬╟╢╤╧╪╫═─━┌┐└┘├┤┬┴┼]+", safe_line):
        return
    safe_line = re.sub(r"^[ \t]*[║│][ \t]*|[ \t]*[║│][ \t]*$", "", safe_line).strip()
    if not safe_line:
        return
    content = re.sub(r"^\d{2}:\d{2}:\d{2}\s+", "", safe_line).lstrip(" ✓↑●!ℹ·›")
    if (
        not content
        or re.match(
            r"[1-7]\s*[·.-]\s*(?:Start Live Stream|Inspect Discord Profile|Configure Alt Viewer|Refresh Auth|Reset Main Account|Reset Alt Account|Exit)\b",
            content,
            re.IGNORECASE,
        )
        or content.casefold().startswith(
            ("streaming badge tiers:", "total stream hours:", "press enter")
        )
        or re.match(r"tier\s+\d+\s*[·]", content, re.IGNORECASE)
    ):
        return
    timestamp = re.match(r"\d{2}:\d{2}:\d{2}", safe_line)
    live_status = re.search(
        r"🔴\s*LIVE\s*\((\d+)\s+viewers?\)\s*·\s*(\d+)h:(\d{2})m:(\d{2})s\s*\((\d+(?:\.\d+)?)h\)\s*counted",
        safe_line,
        re.IGNORECASE,
    )
    is_stream_status = live_status is not None
    if live_status:
        viewers = int(live_status.group(1))
        viewer_label = "espectador" if viewers == 1 else "espectadores"
        duration = f"{live_status.group(2)} h {live_status.group(3)} min {live_status.group(4)} s"
        counted_hours = fmt_pt_number(float(live_status.group(5)), 2)
        safe_line = (
            f"Transmissão ativa · {viewers} {viewer_label} · "
            f"{duration} · {counted_hours} h contabilizadas"
        )
    safe_line = redact_admin_log(safe_line)[:2000]
    if is_stream_status:
        kind = "live"
    elif "✗" in safe_line:
        kind = "err"
    elif "!" in safe_line or "⚠" in safe_line:
        kind = "warn"
    elif "✓" in safe_line:
        kind = "ok"
    elif "●" in safe_line:
        kind = "live"
    else:
        kind = "info"
    event = {
        "ts": timestamp.group(0)[:5] if timestamp else time.strftime("%H:%M"),
        "kind": kind,
        "msg": html.escape(safe_line),
    }
    if is_stream_status:
        event["source"] = "stream_status"
    if is_stream_status:
        for index in range(len(ADMIN_EVENTS) - 1, -1, -1):
            if ADMIN_EVENTS[index].get("source") == "stream_status":
                del ADMIN_EVENTS[index]
                break
    ADMIN_EVENTS.append(event)


def kill_bot(graceful=True):
    global CURRENT_PROC
    if CURRENT_PROC and CURRENT_PROC.poll() is None:
        try:
            if graceful:
                CURRENT_PROC.terminate()
                try:
                    CURRENT_PROC.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    CURRENT_PROC.kill()
                    CURRENT_PROC.wait()
            else:
                CURRENT_PROC.kill()
        except ProcessLookupError:
            return


def watchdog_loop():
    """Se o bot travar por mais de 60 segundos sem contar tempo, mata e reinicia"""
    global LAST_ACTIVITY
    while True:
        time.sleep(15)
        if bot_is_stopped():
            continue
        if STATE["online"] and (time.time() - LAST_ACTIVITY > 60):
            STATE["status"] = "RECONECTANDO..."
            STATE["online"] = False
            STATE["viewers"] = "0"
            STATE["call_members"] = "0"
            add_event(
                "err", "Congelamento detectado (60s sem resposta) — reiniciando..."
            )
            LAST_ACTIVITY = time.time()
            kill_bot(graceful=True)


def fetch_discord_base_hours():
    """Detecta automaticamente o nível exato (1 a 10) pelo hash do simple_icon_url"""
    time.sleep(5)
    while True:
        try:
            if os.path.exists("session.json"):
                for attempt in range(3):
                    try:
                        with open("session.json", "r", encoding="utf-8") as f:
                            sess = json.load(f)
                        break
                    except (OSError, UnicodeError, json.JSONDecodeError):
                        if attempt == 2:
                            raise
                        time.sleep(0.3)
                token = sess.get("token") or sess.get("main_token") or ""
                cookie = sess.get("cookie") or sess.get("cf_clearance") or ""
                if token:
                    headers = {
                        "Authorization": token,
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                        "Accept": "*/*",
                    }
                    if cookie:
                        headers["Cookie"] = (
                            cookie
                            if "cf_clearance=" in cookie
                            else f"cf_clearance={cookie}"
                        )

                    base_api = "https://discord" + ".com/api/v9/users/"
                    req_me = urllib.request.Request(base_api + "@me", headers=headers)
                    with urllib.request.urlopen(req_me, timeout=10) as resp:
                        uid = json.loads(resp.read().decode()).get("id")

                    if uid:
                        req_prof = urllib.request.Request(
                            f"{base_api}{uid}/profile?with_mutual_guilds=false",
                            headers=headers,
                        )
                        with urllib.request.urlopen(req_prof, timeout=10) as resp:
                            prof = json.loads(resp.read().decode())

                        icon_tiers = {
                            TIER_BADGES[num][0]: float(target)
                            for num, _, target in TIERS
                        }

                        for badge in prof.get("badges", []):
                            if badge.get("id") == "streaming":
                                icon_url = str(badge.get("simple_icon_url", ""))
                                for h_code, base_hrs in icon_tiers.items():
                                    if h_code in icon_url:
                                        changed = STATE["base_hours"] != base_hrs
                                        STATE["base_hours"] = base_hrs
                                        if changed:
                                            add_event(
                                                "ok",
                                                f"Nível do emblema detectado automaticamente (base: {base_hrs:.0f}h)",
                                            )
                                        break
                                break
        except Exception as exc:
            print(f"[PANEL BASE HOURS FAIL] {exc}", flush=True)
        time.sleep(600)


def fmt_pt_number(value, decimals=1):
    formatted = f"{value:,.{decimals}f}"
    return formatted.replace(",", "\0").replace(".", ",").replace("\0", ".")


def fmt_eta(hours_left):
    if hours_left <= 0:
        return "Concluído!"
    total_h = int(round(hours_left))
    days, rem_h = divmod(total_h, 24)
    hours_text = fmt_pt_number(hours_left, 1)
    if days > 0:
        day_label = "dia" if days == 1 else "dias"
        hour_label = "hora" if rem_h == 1 else "horas"
        return f"{hours_text} h restantes · aprox. {days} {day_label} e {rem_h} {hour_label}"
    return f"{hours_text} h restantes"


def get_tier_level(total_hours):
    return max((num for num, _, target in TIERS if total_hours >= target), default=0)


def get_tier_badge(level):
    badge = TIER_BADGES.get(level)
    if not badge:
        return {"icon_url": "", "color": ""}
    icon_hash, color = badge
    return {
        "icon_url": f"https://cdn.discordapp.com/assets/content/{icon_hash}.svg",
        "color": color,
    }


def get_tier_info(total_hours):
    curr_name = "Sem Nível (0h)"
    for num, name, target in TIERS:
        if total_hours >= target:
            curr_name = name
        else:
            pct = min(100.0, round((total_hours / target) * 100, 1))
            eta = fmt_eta(target - total_hours)
            max_pct = min(100.0, round((total_hours / 5000.0) * 100, 2))
            max_eta = fmt_eta(5000.0 - total_hours)
            goal = f"{fmt_pt_number(total_hours, 2)} h de {fmt_pt_number(target, 0)} h"
            return curr_name, name, goal, pct, eta, max_pct, max_eta
    goal = f"{fmt_pt_number(total_hours, 2)} h de 5.000 h"
    return (
        "Nível 10 · Fenômeno",
        "Nível Máximo Atingido",
        goal,
        100.0,
        "Concluído!",
        100.0,
        "Concluído!",
    )


def process_line(line):
    global LAST_MIN_LOG, LAST_ACTIVITY
    low = line.lower()

    if "stream ended" in low or "ended ·" in low:
        STATE["online"] = False
        STATE["status"] = "ENCERRANDO..."
        STATE["viewers"] = "0"
        STATE["call_members"] = "0"
        add_event("warn", "Sessão encerrada — finalizando o processo...")
        kill_bot(graceful=True)
        return
    elif "gateway · connected" in low:
        LAST_ACTIVITY = time.time()
        add_event("ok", "Conectado ao Discord com sucesso")
    elif "authenticated" in low:
        add_event("ok", "Sua conta principal entrou no sistema")
    elif "alt account connected" in low:
        add_event("ok", "Conta secundária conectada")
    elif "watching stream" in low:
        STATE["viewers"] = "1"
        add_event("ok", "Conta secundária assistindo à live")
    elif "go live created" in low or "broadcasting live" in low:
        LAST_ACTIVITY = time.time()
        was_online = STATE["online"]
        STATE["status"] = "TRANSMITINDO AO VIVO"
        STATE["online"] = True
        if not was_online:
            add_event("live", "Transmissão ao vivo iniciada!")
            threading.Thread(target=send_live_webhook_after_start, daemon=True).start()
    elif "transmitting real video" in low:
        STATE["media"] = "Vídeo Ativo"
        add_event("ok", "Vídeo rodando em loop normalmente")
    elif "falling back to silent" in low:
        STATE["media"] = "Modo Silencioso"
        add_event("warn", "Transmitindo em modo silencioso")
    elif "counted" in low:
        if bot_is_stopped():
            STATE["counted"] = "00h 00m 00s"
            STATE["session_hours"] = 0.0
            return
        LAST_ACTIVITY = time.time()
        STATE["status"] = "TRANSMITINDO AO VIVO"
        STATE["online"] = True
        m_time = re.search(r"(\d+)h:(\d+)m:(\d+)s", line)
        m_hrs = re.search(r"\((\d+\.\d+)h\)", line)
        m_view = re.search(r"\((\d+)\s*viewer", line)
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
        m_call_members = re.search(r"\bcall members:\s*(\d+)", line, re.IGNORECASE)
        if m_call_members:
            STATE["call_members"] = m_call_members.group(1)
    elif "telemetria oficial iniciada" in low:
        STATE["game_status"] = "Ativa (HTTP 204)"
        add_event("ok", f"Telemetria de jogo ativa ({STATE['game_name']})")
    elif "aviso telemetria /science" in low and ("401" in low or "403" in low):
        STATE["game_status"] = "Cookie Expirado"
        add_event("warn", "Cookie cf_clearance expirado na telemetria de jogo")
        send_wh(
            "cookie_exp",
            "⚠️ Ação necessária · Telemetria de jogo",
            "O Discord recusou a autenticação da telemetria de jogo. A transmissão ao vivo não é afetada por este aviso.",
            0xFEE75C,
            [
                {
                    "name": "Impacto",
                    "value": "O registro de horas de jogo está pausado; a live continua normalmente.",
                    "inline": False,
                },
                {
                    "name": "Próximo passo",
                    "value": "Atualize `cf_clearance` no `session.json` e reinicie o serviço.",
                    "inline": False,
                },
            ],
            cooldown=3600,
        )
    elif (
        "fatal gateway" in low
        or "token rejected" in low
        or "authentication failed" in low
        or "4004" in low
        or "stream stopped repeatedly" in low
    ):
        if "4004" in low:
            if line_label(line) == "viewer":
                send_wh(
                    "alt_4004",
                    "🔑 Ação necessária · Conta visualizadora",
                    "O Discord recusou a autenticação da conta visualizadora (código **4004**).",
                    0xE67E22,
                    [
                        {
                            "name": "Impacto",
                            "value": "A conta secundária foi desconectada e pode interromper a sessão de live.",
                            "inline": False,
                        },
                        {
                            "name": "Próximo passo",
                            "value": "Atualize `viewer_token` no `session.json` e reinicie o serviço. Não compartilhe o token no Discord.",
                            "inline": False,
                        },
                    ],
                    cooldown=3600,
                )
            else:
                send_wh(
                    "main_4004",
                    "🚨 Ação necessária · Conta principal",
                    "O Discord recusou a autenticação da conta principal (código **4004**).",
                    0xED4245,
                    [
                        {
                            "name": "Impacto",
                            "value": "A conexão principal foi perdida; a transmissão será interrompida durante a reconexão.",
                            "inline": False,
                        },
                        {
                            "name": "Próximo passo",
                            "value": "Atualize `token` no `session.json` e reinicie o serviço. Não compartilhe o token no Discord.",
                            "inline": False,
                        },
                    ],
                    cooldown=3600,
                )
        if STATE["status"] != "RECONECTANDO...":
            STATE["reconnects"] += 1
            STATE["status"] = "RECONECTANDO..."
            STATE["online"] = False
            STATE["viewers"] = "0"
            STATE["call_members"] = "0"
            add_event("err", "Queda detectada — forçando reconexão agora...")
            kill_bot(graceful=True)


def run_bot():
    global CURRENT_PROC, LAST_MIN_LOG, LAST_ACTIVITY
    while True:
        if bot_is_stopped():
            STATE["status"] = "PARADO"
            STATE["online"] = False
            STATE["counted"] = "00h 00m 00s"
            STATE["session_hours"] = 0.0
            STATE["viewers"] = "0"
            STATE["call_members"] = "0"
            time.sleep(1)
            continue
        LAST_MIN_LOG = -1
        LAST_ACTIVITY = time.time()
        STATE["status"] = "LIGANDO..."
        STATE["online"] = False
        STATE["viewers"] = "0"
        STATE["call_members"] = "0"
        add_event("info", "Iniciando conexão com o Discord...")
        CURRENT_PROC = subprocess.Popen(
            ["python3", "-u", "stream.py"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        stdin_last_sent = {}
        pending = ""
        while True:
            raw = CURRENT_PROC.stdout.read(1)
            if not raw:
                break
            pending += raw
            clean = ANSI_RE.sub("", pending).strip()
            if clean:
                clean_low = clean.lower()
                now = time.monotonic()
                for prompt, response in STDIN_RULES:
                    if prompt in clean_low and (
                        prompt not in stdin_last_sent
                        or now - stdin_last_sent[prompt] >= 2
                    ):
                        try:
                            if CURRENT_PROC.poll() is None and CURRENT_PROC.stdin:
                                CURRENT_PROC.stdin.write(response() + "\n")
                                CURRENT_PROC.stdin.flush()
                                stdin_last_sent[prompt] = now
                        except (BrokenPipeError, OSError, ValueError) as exc:
                            print(
                                f"[panel] unable to answer stream prompt: {exc}",
                                flush=True,
                            )
                        break
            if raw == "\n":
                print(pending, end="", flush=True)
                if clean:
                    add_admin_event(clean)
                    try:
                        process_line(clean)
                    except Exception:
                        pass
                pending = ""

        clean = ANSI_RE.sub("", pending).strip()
        if clean:
            print(pending, flush=True)
            add_admin_event(clean)
            try:
                process_line(clean)
            except Exception:
                pass

        if bot_is_stopped():
            STATE["status"] = "PARADO"
            STATE["online"] = False
            STATE["counted"] = "00h 00m 00s"
            STATE["session_hours"] = 0.0
            STATE["viewers"] = "0"
            STATE["call_members"] = "0"
            continue
        if STATE["status"] == "ENCERRANDO...":
            add_event("info", "Preparando nova sessão em 8 segundos...")
        else:
            STATE["online"] = False
            STATE["status"] = "RECONECTANDO..."
            STATE["viewers"] = "0"
            STATE["call_members"] = "0"
            add_event("warn", "Reiniciando sessão em 8 segundos...")
        time.sleep(8)


PUBLIC_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#0b0e14">
<title>DiscordMission · Central da Live</title>
<link rel="icon" type="image/png" href="/logo.png">
<style>
  :root {
    color-scheme: dark; font-family: "Segoe UI", Inter, system-ui, sans-serif;
    background: #0b0e14; color: #f8fafc;
    --surface: rgba(19,24,34,.88); --card: #171e2b; --border: rgba(148,163,184,.13);
    --muted: #94a3b8; --cyan: #38bdf8; --green: #22c55e;
  }
  * { box-sizing: border-box; -webkit-user-select: none; user-select: none; }
  body {
    min-height: 100vh; margin: 0; padding: 40px 22px; display: grid; place-items: center;
    background:
      radial-gradient(ellipse at 12% 0%, rgba(88,101,242,.13), transparent 38%),
      radial-gradient(ellipse at 92% 18%, rgba(56,189,248,.09), transparent 30%),
      #0b0e14;
  }
  main { width: min(100%, 1040px); }
  .topbar, .hero, .metric-card, .system-bar {
    border: 1px solid var(--border); background: var(--surface);
    box-shadow: 0 18px 60px rgba(0,0,0,.18);
  }
  .topbar {
    display: flex; align-items: center; justify-content: space-between; gap: 18px;
    padding: 16px 20px; border-radius: 18px; backdrop-filter: blur(18px);
  }
  .brand { display: flex; align-items: center; gap: 13px; min-width: 0; }
  .brand-icon {
    width: 46px; height: 46px; flex: 0 0 46px; overflow: hidden;
    border: 1px solid rgba(56,189,248,.28); border-radius: 14px; background: #1a2130;
  }
  .brand-icon img { width: 100%; height: 100%; object-fit: cover; }
  .brand-kicker { color: var(--cyan); font-size: 10px; font-weight: 800; letter-spacing: .15em; }
  h1 { margin: 3px 0 0; font-size: 17px; font-weight: 750; letter-spacing: -.02em; }
  .status-pill {
    display: inline-flex; align-items: center; gap: 7px; flex: 0 0 auto;
    min-height: 34px; padding: 0 11px; border: 1px solid rgba(148,163,184,.18); border-radius: 999px;
    background: rgba(148,163,184,.08); color: #cbd5e1; font-size: 11px;
    font-weight: 700; letter-spacing: .02em;
  }
  .status-pill.online {
    border-color: rgba(16,185,129,.35); background: rgba(16,185,129,.1); color: #34d399;
    box-shadow: 0 0 12px rgba(16,185,129,.18); animation: livePillGlow 2s ease-in-out infinite;
  }
  .status-pill.preparing { border-color: rgba(56,189,248,.25); color: #7dd3fc; }
  .status-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
  .status-pill.online .status-dot {
    width: 9px; height: 9px; box-shadow: 0 0 0 0 rgba(16,185,129,.7);
    animation: liveDotPulse 2s ease-out infinite;
  }
  .hero {
    position: relative; display: flex; min-height: 245px; align-items: center;
    justify-content: space-between; gap: 24px; overflow: hidden; margin-top: 18px;
    padding: 34px 40px; border-radius: 22px;
    background:
      linear-gradient(115deg, rgba(25,34,50,.97), rgba(17,24,37,.95) 58%, rgba(20,33,48,.94));
  }
  .hero.is-live { border-color: rgba(56,189,248,.25); }
  .hero::before {
    position: absolute; top: -150px; right: 80px; width: 360px; height: 360px;
    border-radius: 50%; background: rgba(56,189,248,.08); filter: blur(55px); content: "";
  }
  .hero-copy { position: relative; z-index: 1; max-width: 660px; }
  .hero-kicker { display: inline-flex; align-items: center; gap: 9px; color: #7dd3fc; font-size: 10px; font-weight: 800; letter-spacing: .14em; }
  .hero-kicker .status-dot { background: var(--cyan); }
  .hero h2 { max-width: 15ch; margin: 16px 0 10px; font-size: clamp(29px, 4vw, 43px); line-height: 1.08; letter-spacing: -.045em; }
  .hero-copy p { max-width: 54ch; margin: 0; color: #a7b3c5; font-size: 14px; line-height: 1.7; }
  .mission-badge {
    display: inline-flex; align-items: center; flex-wrap: wrap; gap: 7px;
    max-width: 100%; margin-top: 17px; padding: 8px 11px;
    border: 1px solid rgba(148,163,184,.16); border-radius: 999px;
    background: rgba(8,13,22,.38); color: #cbd5e1; font-size: 11px; font-weight: 650;
  }
  .mission-badge .mission-separator { color: #64748b; }
  .mission-badge #active-game { color: #e2e8f0; }
  .mission-badge #farm-mode { color: #86efac; }
  .signal-art {
    position: relative; z-index: 1; display: flex; width: 170px; flex: 0 0 170px;
    flex-direction: column; align-items: center; justify-content: center;
    overflow: visible;
  }
  .signal-core {
    --signal-color: #06b6d4; --signal-glow: rgba(6,182,212,.28);
    --signal-pulse-duration: 1.6s; --signal-pulse-delay: .8s;
    position: relative; z-index: 1; isolation: isolate; display: flex; width: 76px; height: 76px; flex: 0 0 76px;
    align-items: center; justify-content: center; overflow: visible;
    padding: 0; border: 1.5px solid rgba(56,189,248,.55); border-radius: 50%;
    background: radial-gradient(circle at 30% 30%, rgba(6,182,212,.22), rgba(10,18,30,.9));
    box-shadow: 0 0 25px rgba(6,182,212,.25), inset 0 0 15px rgba(6,182,212,.15);
    color: #bae6fd; cursor: pointer; touch-action: manipulation;
    transition: transform .25s ease, border-color .25s ease, box-shadow .25s ease;
  }
  .signal-core::before, .signal-core::after {
    position: absolute; top: 50%; left: 50%; z-index: 3;
    width: 100%; height: 100%; border: 1.5px solid var(--signal-color);
    border-radius: 50%; box-shadow: 0 0 14px var(--signal-glow);
    content: ""; opacity: 0; pointer-events: none; transform: translate(-50%, -50%);
  }
  .signal-core.is-active::before { animation: sonarPulse var(--signal-pulse-duration) infinite ease-out; }
  .signal-core.is-active::after {
    animation: sonarPulse var(--signal-pulse-duration) var(--signal-pulse-delay) infinite ease-out;
  }
  .signal-core:hover {
    transform: scale(1.08); border-color: rgba(52,211,153,.78);
    box-shadow: 0 0 34px rgba(6,182,212,.4), inset 0 0 20px rgba(16,185,129,.2);
  }
  .signal-core:hover .play-icon { text-shadow: 0 0 12px #67e8f9, 0 0 20px rgba(16,185,129,.8); }
  .signal-core.is-active {
    border-color: var(--signal-color);
    box-shadow: 0 0 30px var(--signal-glow), inset 0 0 18px var(--signal-glow);
  }
  .signal-core:focus-visible { outline: 2px solid #7dd3fc; outline-offset: 4px; }
  .play-icon { position: relative; z-index: 2; font-size: 22px; line-height: 1; transform: translateX(1px); }
  .signal-canvas { position: relative; z-index: 2; display: none; width: 68px; height: 68px; border-radius: 50%; }
  .signal-core.is-active .play-icon { display: none; }
  .signal-core.is-active .signal-canvas { display: block; }
  .pulse-message {
    width: max-content; max-width: 180px; max-height: 0; overflow: hidden; margin: 0;
    color: var(--signal-color, #06b6d4); font-size: 10px; line-height: 1.4;
    text-align: center; white-space: nowrap; opacity: 0; visibility: hidden;
    transition: opacity .25s ease, max-height .25s ease, margin-top .25s ease, visibility .25s;
  }
  .signal-core.is-active + .pulse-message {
    max-height: 36px; margin-top: 32px; opacity: 1; visibility: visible;
  }
  .metrics { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 16px; }
  .metric-card {
    position: relative; min-width: 0; overflow: hidden; padding: 23px 25px 20px;
    border-radius: 18px; background: linear-gradient(145deg, rgba(25,33,47,.96), rgba(19,25,37,.96));
  }
  .metric-card::after {
    position: absolute; top: 0; left: 25px; width: 46px; height: 2px;
    background: linear-gradient(90deg, var(--cyan), transparent); content: "";
  }
  .metric-card.viewers::after { background: linear-gradient(90deg, var(--green), transparent); }
  .metric-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .metric-label { color: #aab6c8; font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
  .metric-icon {
    display: grid; width: 34px; height: 34px; flex: 0 0 34px; place-items: center;
    border: 1px solid rgba(56,189,248,.15); border-radius: 11px;
    background: rgba(56,189,248,.07); color: #7dd3fc;
  }
  .viewers .metric-icon { border-color: rgba(34,197,94,.15); background: rgba(34,197,94,.07); color: #4ade80; }
  .metric-icon svg { width: 17px; height: 17px; }
  .metric-value {
    display: block; margin-top: 23px; color: #f8fafc; font-size: clamp(32px, 4vw, 42px);
    font-weight: 800; line-height: 1; letter-spacing: -.045em; font-variant-numeric: tabular-nums;
  }
  #counted {
    color: #7dd3fc; font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    letter-spacing: .015em;
  }
  #viewers { color: #4ade80; }
  .metric-note { margin: 12px 0 0; color: #738197; font-size: 12px; }
  .metric-detail {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    margin-top: 16px; padding: 10px 12px;
    border: 1px solid rgba(148,163,184,.1); border-radius: 12px;
    background: rgba(148,163,184,.035); color: #94a3b8;
    font-size: 11px; font-weight: 600;
  }
  .metric-detail-label { display: inline-flex; align-items: center; gap: 8px; }
  .metric-detail-dot {
    width: 6px; height: 6px; flex: 0 0 6px; border-radius: 50%;
    background: #38bdf8; box-shadow: 0 0 8px rgba(56,189,248,.4);
  }
  .metric-detail strong { color: #e2e8f0; font-size: 14px; font-variant-numeric: tabular-nums; }
  .system-bar {
    display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 18px;
    margin-top: 16px; padding: 17px 22px; border-radius: 16px;
  }
  .system-item { display: flex; align-items: center; gap: 11px; min-width: 0; }
  .system-item.motor { justify-self: start; }
  .system-item.monitor {
    display: flex; flex-direction: column; align-items: center; justify-self: center;
    gap: 3px; text-align: center;
  }
  .system-label.monitor-label { display: inline-flex; align-items: center; gap: 11px; }
  .system-refresh {
    display: inline-flex; align-items: center; justify-self: end; gap: 10px;
    padding: 8px 14px; border: 1px solid rgba(255,255,255,.08); border-radius: 999px;
    background: rgba(255,255,255,.03); color: #a7b3c5;
    font-size: 10px; font-weight: 700; letter-spacing: .02em; white-space: nowrap;
  }
  .refresh-ring {
    display: block; width: 14px; height: 14px; flex: 0 0 14px;
    border: 1.5px solid rgba(148,163,184,.22); border-top-color: #06b6d4;
    border-right-color: #10b981; border-radius: 50%;
    animation: spin 2.5s linear infinite;
  }
  .system-indicator { width: 8px; height: 8px; flex: 0 0 8px; border-radius: 50%; background: var(--muted); }
  .system-indicator.online { background: var(--green); box-shadow: 0 0 10px rgba(34,197,94,.45); }
  .system-copy { display: grid; gap: 3px; }
  .system-label { color: #738197; font-size: 10px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
  .system-value { color: #d7dfeb; font-size: 12px; font-weight: 700; }
  @media (max-width: 720px) {
    .system-bar { grid-template-columns: 1fr; align-items: start; gap: 15px; }
    .system-item.motor, .system-item.monitor, .system-refresh { justify-self: start; }
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  @keyframes liveDotPulse {
    0% { box-shadow: 0 0 0 0 rgba(16,185,129,.7); }
    100% { box-shadow: 0 0 0 6px rgba(16,185,129,0); }
  }
  @keyframes livePillGlow {
    0%, 100% { box-shadow: 0 0 8px rgba(16,185,129,.12); }
    50% { box-shadow: 0 0 12px rgba(16,185,129,.18); }
  }
  @keyframes sonarPulse {
    0% { opacity: .65; transform: translate(-50%, -50%) scale(1); }
    100% { opacity: 0; transform: translate(-50%, -50%) scale(1.4); }
  }
  @media (max-width: 680px) {
    body { padding: 22px 15px; }
    .hero { min-height: 215px; padding: 28px; }
    .signal-art { width: 130px; flex-basis: 130px; }
    .metric-card { padding: 20px; }
    .system-bar { padding: 15px 18px; }
  }
  @media (max-width: 500px) {
    body { padding: 18px 12px; }
    .topbar { flex-wrap: wrap; padding: 14px; }
    .brand-icon { width: 40px; height: 40px; flex-basis: 40px; }
    .brand-kicker { font-size: 9px; }
    h1 { font-size: 15px; }
    .hero { min-height: 0; padding: 23px 19px; gap: 8px; align-items: flex-start; }
    .hero-copy { max-width: calc(100% - 96px); }
    .hero h2 { max-width: 13ch; font-size: 28px; }
    .hero-copy p { font-size: 12px; }
    .mission-badge { gap: 5px; margin-top: 13px; padding: 7px 9px; border-radius: 13px; font-size: 10px; }
    .signal-art { width: 88px; flex-basis: 88px; margin-top: 18px; }
    .pulse-message { width: 88px; max-width: 88px; white-space: normal; font-size: 9px; }
    .metrics { grid-template-columns: 1fr; gap: 12px; }
    .metric-card { padding: 19px 21px; }
    .metric-value { margin-top: 18px; }
    .system-bar { gap: 15px; }
  }
</style>
</head>
<body>
<main>
  <header class="topbar">
    <div class="brand">
      <div class="brand-icon"><img src="/logo.png" alt="Logo DiscordMission"></div>
      <div>
        <div class="brand-kicker">DISCORDMISSION <span aria-hidden="true">/</span> LIVE STATUS</div>
        <h1>Central da transmissão</h1>
      </div>
    </div>
    <div id="status-pill" class="status-pill {{STATUS_CLASS}}" role="status" aria-live="polite">
      <span class="status-dot"></span><span id="status">{{STATUS_TEXT}}</span>
    </div>
  </header>
  <section id="hero" class="hero {{HERO_CLASS}}">
    <div class="hero-copy">
      <div class="hero-kicker"><span class="status-dot"></span> ACOMPANHAMENTO EM TEMPO REAL</div>
      <h2 id="live-state">{{LIVE_STATE}}</h2>
      <p id="live-description">{{LIVE_DESCRIPTION}}</p>
      <div id="mission-badge" class="mission-badge" aria-label="Jogo e modo ativos">
        <span>🎮 <span id="active-game">{{GAME_NAME}}</span></span>
        <span class="mission-separator" aria-hidden="true">•</span>
        <span>⚡ <span id="farm-mode">{{FARM_MODE}}</span></span>
      </div>
    </div>
    <div class="signal-art">
      <button id="pulse-button" class="signal-core" type="button" aria-label="Ativar monitor de sinal" aria-pressed="false">
        <span class="play-icon" aria-hidden="true">▶</span>
        <canvas id="signal-canvas" class="signal-canvas" width="112" height="112" aria-hidden="true"></canvas>
      </button>
      <p id="pulse-message" class="pulse-message" role="status" aria-live="polite"></p>
    </div>
  </section>
  <section class="metrics" aria-label="Indicadores da transmissão">
    <article class="metric-card session">
      <div class="metric-head">
        <span class="metric-label">Tempo desta sessão</span>
        <span class="metric-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>
          </svg>
        </span>
      </div>
      <strong id="counted" class="metric-value">{{COUNTED}}</strong>
      <p id="count-note" class="metric-note">{{COUNT_NOTE}}</p>
    </article>
    <article class="metric-card viewers">
      <div class="metric-head">
        <span class="metric-label">Espectadores da transmissão</span>
        <span class="metric-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
            <path d="M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="10" cy="7" r="4"/>
            <path d="M20 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>
          </svg>
        </span>
      </div>
      <strong id="viewers" class="metric-value">{{VIEWERS}}</strong>
      <p id="viewers-note" class="metric-note">{{VIEWERS_NOTE}}</p>
      <div class="metric-detail" aria-label="Participantes conectados">
        <span class="metric-detail-label">
          <span class="metric-detail-dot" aria-hidden="true"></span>
          Participantes conectados
        </span>
        <strong id="call-members">{{CALL_MEMBERS}}</strong>
      </div>
    </article>
  </section>
  <section class="system-bar" aria-label="Estado do serviço">
    <div class="system-item motor">
      <span id="process-indicator" class="system-indicator {{PROCESS_INDICATOR_CLASS}}"></span>
      <div class="system-copy">
        <span class="system-label">Motor do bot</span>
        <strong id="process" class="system-value">{{PROCESS}}</strong>
      </div>
    </div>
    <div class="system-item monitor">
      <span class="system-label monitor-label">
        <span id="monitor-indicator" class="system-indicator" aria-hidden="true"></span>
        Monitor disponível há
      </span>
      <strong id="uptime" class="system-value">{{UPTIME}}</strong>
    </div>
    <span id="refresh-capsule" class="system-refresh">
      <span class="refresh-ring" aria-hidden="true"></span>
      <span>Atualização automática</span>
    </span>
  </section>
</main>
<script>
var refreshInProgress = false;
var sonarEnabled = false;
var signalSessionId = 0;
var signalProbeInterval = 0;
var signalProbeInProgress = false;
var sonarAudioContext = null;
var sonarOscillator = null;
var sonarHarmonicOscillator = null;
var sonarGain = null;
var sonarHarmonicGain = null;
var signalActivationPending = false;
var signalActivationSequence = 0;
var signalAnimationFrame = 0;
var signalAnimationLastTime = null;
var audioPhase = 0;
var audioBreathPhase = -Math.PI / 2;
var currentLatencyMs = 0;
var targetLatencyMs = 0;
var hasSignalReading = false;
var signalQualityState = "stable";
var currentPulseDuration = 1.6;
var audioProfile = {frequency: 432, harmonicFrequency: 216, minGain: .035, maxGain: .055, harmonicRatio: .35};
var signalQuality = {color: "#06b6d4", glow: "rgba(6,182,212,.35)", amplitude: 10, noise: 0, frequency: 432};
var signalCanvas = document.getElementById("signal-canvas");
var signalContext = signalCanvas.getContext("2d");
function startSignalAudio() {
  var context = sonarAudioContext;
  if (!context || context.state === "closed") return;
  var oscillator = context.createOscillator();
  var harmonicOscillator = context.createOscillator();
  var gain = context.createGain();
  var harmonicGain = context.createGain();
  var filter = context.createBiquadFilter();
  var now = context.currentTime;
  oscillator.type = "sine";
  oscillator.frequency.setValueAtTime(audioProfile.frequency, now);
  harmonicOscillator.type = "sine";
  harmonicOscillator.frequency.setValueAtTime(audioProfile.harmonicFrequency, now);
  filter.type = "lowpass";
  filter.frequency.value = 500;
  gain.gain.setValueAtTime(audioProfile.minGain, now);
  harmonicGain.gain.setValueAtTime(audioProfile.minGain * audioProfile.harmonicRatio, now);
  oscillator.connect(gain);
  gain.connect(filter);
  harmonicOscillator.connect(harmonicGain);
  harmonicGain.connect(filter);
  filter.connect(context.destination);
  oscillator.onended = function() {
    oscillator.disconnect();
    gain.disconnect();
  };
  harmonicOscillator.onended = function() {
    harmonicOscillator.disconnect();
    harmonicGain.disconnect();
  };
  oscillator.start(now);
  harmonicOscillator.start(now);
  sonarOscillator = oscillator;
  sonarHarmonicOscillator = harmonicOscillator;
  sonarGain = gain;
  sonarHarmonicGain = harmonicGain;
}
function stopSignalAudio(fadeDuration) {
  var context = sonarAudioContext;
  var oscillator = sonarOscillator;
  var harmonicOscillator = sonarHarmonicOscillator;
  var gain = sonarGain;
  var harmonicGain = sonarHarmonicGain;
  sonarAudioContext = null;
  sonarOscillator = null;
  sonarHarmonicOscillator = null;
  sonarGain = null;
  sonarHarmonicGain = null;
  if (!context || context.state === "closed") return;
  var now = context.currentTime;
  [gain, harmonicGain].forEach(function(node) {
    if (node) {
      node.gain.cancelScheduledValues(now);
      node.gain.setTargetAtTime(0, now, Math.max(.01, fadeDuration / 5));
    }
  });
  [oscillator, harmonicOscillator].forEach(function(node) {
    if (!node) return;
    try {
      node.stop(now + fadeDuration);
    } catch (error) {
      if (error.name !== "InvalidStateError") throw error;
    }
  });
  setTimeout(function() {
    if (context.state !== "closed") {
      context.close().catch(function(error) {
        console.warn("Não foi possível fechar o áudio do monitor de sinal.", error);
      });
    }
  }, fadeDuration * 1000);
}
function updateSignal(latencyMs, failed) {
  targetLatencyMs = failed ? Math.max(500, currentLatencyMs) : Math.max(0, latencyMs);
  hasSignalReading = true;
}
function blendSignalColor(start, end, amount) {
  var red = Math.round(parseInt(start.slice(1, 3), 16) + (parseInt(end.slice(1, 3), 16) - parseInt(start.slice(1, 3), 16)) * amount);
  var green = Math.round(parseInt(start.slice(3, 5), 16) + (parseInt(end.slice(3, 5), 16) - parseInt(start.slice(3, 5), 16)) * amount);
  var blue = Math.round(parseInt(start.slice(5, 7), 16) + (parseInt(end.slice(5, 7), 16) - parseInt(start.slice(5, 7), 16)) * amount);
  return "rgb(" + red + "," + green + "," + blue + ")";
}
function smoothSignalBlend(start, end, latencyMs) {
  var amount = Math.max(0, Math.min(1, (latencyMs - start) / (end - start)));
  return amount * amount * (3 - 2 * amount);
}
function updateSignalPresentation() {
  var latencyMs = currentLatencyMs;
  var state = latencyMs > 350 ? "weak" : (latencyMs < 150 ? "excellent" : "stable");
  var transition = latencyMs < 170
    ? smoothSignalBlend(130, 170, latencyMs)
    : smoothSignalBlend(330, 370, latencyMs);
  var color = latencyMs < 130
    ? blendSignalColor("#10b981", "#10b981", 0)
    : (latencyMs < 170
      ? blendSignalColor("#10b981", "#06b6d4", transition)
      : (latencyMs < 330
        ? blendSignalColor("#06b6d4", "#06b6d4", 0)
        : (latencyMs < 370
          ? blendSignalColor("#06b6d4", "#f59e0b", transition)
          : blendSignalColor("#f59e0b", "#f59e0b", 0))));
  var rgb = color.slice(4, -1);
  var amplitude = latencyMs < 130
    ? 16
    : (latencyMs < 170 ? 16 - 6 * smoothSignalBlend(130, 170, latencyMs)
      : (latencyMs < 330 ? 10
        : (latencyMs < 370 ? 10 - 6 * smoothSignalBlend(330, 370, latencyMs) : 4)));
  var noise = latencyMs < 330 ? 0
    : (latencyMs < 370 ? .8 * smoothSignalBlend(330, 370, latencyMs) : .8);
  signalQuality = {color: color, glow: "rgba(" + rgb + ",.38)", amplitude: amplitude, noise: noise, frequency: 432};
  if (state !== signalQualityState) {
    signalQualityState = state;
    var weakSignal = state === "weak";
    audioProfile = weakSignal
      ? {frequency: 456, harmonicFrequency: 228, minGain: .012, maxGain: .022, harmonicRatio: .35}
      : {frequency: 432, harmonicFrequency: 216, minGain: .022, maxGain: .036, harmonicRatio: .35};
    if (sonarAudioContext && sonarAudioContext.state !== "closed") {
      var audioTime = sonarAudioContext.currentTime;
      if (sonarOscillator) sonarOscillator.frequency.setTargetAtTime(audioProfile.frequency, audioTime, .3);
      if (sonarHarmonicOscillator) sonarHarmonicOscillator.frequency.setTargetAtTime(audioProfile.harmonicFrequency, audioTime, .3);
    }
  }
  var pulseTarget = state === "excellent" ? 2.2 : (state === "weak" ? .9 : 1.6);
  currentPulseDuration += (pulseTarget - currentPulseDuration) * .25;
  var pulseMessage = document.getElementById("pulse-message");
  var statusText = "432 Hz • " + (state === "weak" ? "Sinal Oscilando" : (state === "excellent" ? "Sinal Excelente" : "Sinal Estável")) + " • " + Math.round(latencyMs) + "ms";
  if (pulseMessage.textContent !== statusText) pulseMessage.textContent = statusText;
  pulseMessage.style.color = signalQuality.color;
  var signalButton = document.getElementById("pulse-button");
  signalButton.style.setProperty("--signal-color", signalQuality.color);
  signalButton.style.setProperty("--signal-glow", signalQuality.glow);
  signalButton.style.setProperty("--signal-pulse-duration", currentPulseDuration.toFixed(3) + "s");
  signalButton.style.setProperty("--signal-pulse-delay", (currentPulseDuration / 2).toFixed(3) + "s");
}
function measureSignal() {
  if (!sonarEnabled || signalProbeInProgress) return;
  signalProbeInProgress = true;
  var requestSession = signalSessionId;
  var startedAt = performance.now();
  fetch("/api/status", {method: "GET", cache: "no-store"})
    .then(function(response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      if (sonarEnabled && requestSession === signalSessionId) {
        updateSignal(Math.max(0, performance.now() - startedAt), false);
      }
    })
    .catch(function() {
      if (sonarEnabled && requestSession === signalSessionId) updateSignal(0, true);
    })
    .finally(function() {
      signalProbeInProgress = false;
    });
}
function drawSignalWave(width, height, phase, amplitudeScale, opacity, lineWidth, shadowBlur) {
  var scale = width / 56;
  var centerY = height / 2;
  signalContext.beginPath();
  for (var x = 0; x <= width; x++) {
    var wave = Math.sin((x / width) * Math.PI * 4 + phase);
    var noise = signalQuality.noise ? (Math.random() - .5) * signalQuality.noise * scale : 0;
    var y = centerY + wave * signalQuality.amplitude * amplitudeScale * scale + noise;
    if (x === 0) signalContext.moveTo(x, y);
    else signalContext.lineTo(x, y);
  }
  signalContext.strokeStyle = signalQuality.color;
  signalContext.globalAlpha = opacity;
  signalContext.lineWidth = lineWidth * scale;
  signalContext.shadowColor = signalQuality.color;
  signalContext.shadowBlur = shadowBlur;
  signalContext.stroke();
}
function drawSignal(timestamp) {
  if (!sonarEnabled || !signalContext) return;
  var frameTime = typeof timestamp === "number" ? timestamp : performance.now();
  var elapsed = signalAnimationLastTime === null ? 0 : Math.min(.1, Math.max(0, (frameTime - signalAnimationLastTime) / 1000));
  signalAnimationLastTime = frameTime;
  if (hasSignalReading) {
    currentLatencyMs += (targetLatencyMs - currentLatencyMs) * .25;
    updateSignalPresentation();
  }
  var phaseSpeed = 1 + Math.max(0, Math.min(.5, (currentLatencyMs - 250) / 500));
  audioPhase += elapsed * Math.PI * 2 * phaseSpeed;
  audioBreathPhase += elapsed * Math.PI * 2 / 6;
  if (sonarAudioContext && sonarAudioContext.state !== "closed" && sonarGain && sonarHarmonicGain) {
    var breath = (Math.sin(audioBreathPhase) + 1) / 2;
    var targetGain = audioProfile.minGain + breath * (audioProfile.maxGain - audioProfile.minGain);
    var audioTime = sonarAudioContext.currentTime;
    sonarGain.gain.setTargetAtTime(targetGain, audioTime, .08);
    sonarHarmonicGain.gain.setTargetAtTime(targetGain * audioProfile.harmonicRatio, audioTime, .08);
  }
  var width = signalCanvas.width;
  var height = signalCanvas.height;
  signalContext.clearRect(0, 0, width, height);
  signalContext.save();
  signalContext.beginPath();
  signalContext.arc(width / 2, height / 2, width / 2 - 1, 0, Math.PI * 2);
  signalContext.clip();
  drawSignalWave(width, height, audioPhase, 1, .95, 2.2, 14);
  drawSignalWave(width, height, audioPhase - Math.PI / 3, .64, .48, 1.1, 8);
  signalContext.globalAlpha = 1;
  signalContext.restore();
  signalAnimationFrame = requestAnimationFrame(drawSignal);
}
function sync() {
  if (refreshInProgress) return;
  refreshInProgress = true;
  fetch("/api/status", {cache: "no-store"})
    .then(function(response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    })
    .then(function(data) {
      var online = data.online === true;
      var running = data.bot_process_running === true;
      var pill = document.getElementById("status-pill");
      var hero = document.getElementById("hero");
      var process = document.getElementById("process");
      var processIndicator = document.getElementById("process-indicator");
      document.getElementById("monitor-indicator").className = "system-indicator online";
      pill.className = "status-pill " + (online ? "online" : (running ? "preparing" : ""));
      document.getElementById("status").textContent = online ? "AO VIVO" : (running ? "PREPARANDO" : "OFFLINE");
      hero.className = "hero" + (online ? " is-live" : "");
      document.getElementById("live-state").textContent = online ? "A missão está no ar" : (running ? "Preparando a transmissão" : "Transmissão offline");
      document.getElementById("live-description").textContent = online
        ? "A transmissão está acontecendo agora."
        : (running ? "O motor está ativo e iniciará uma nova sessão assim que estiver pronto." : "O monitor mostrará o estado da transmissão assim que o processo estiver ativo.");
      document.getElementById("counted").textContent = online ? (data.counted || "—") : "—";
      document.getElementById("count-note").textContent = online ? "Tempo contado nesta transmissão" : "Disponível durante uma transmissão";
      document.getElementById("viewers").textContent = online ? (data.viewers || "—") : "—";
      document.getElementById("viewers-note").textContent = online ? "Assistindo à transmissão ao vivo" : "Disponível durante uma transmissão";
      document.getElementById("call-members").textContent = Number(data.call_members || 0).toLocaleString("pt-BR");
      document.getElementById("active-game").textContent = data.game_name || "Jogo não informado";
      document.getElementById("farm-mode").textContent = data.farm_mode || "Em espera";
      process.textContent = running ? "Operacional" : "Parado";
      processIndicator.className = "system-indicator" + (running ? " online" : "");
      document.getElementById("uptime").textContent = data.uptime || "--";
    })
    .catch(function() {
      document.getElementById("status-pill").className = "status-pill";
      document.getElementById("status").textContent = "INDISPONÍVEL";
      document.getElementById("live-state").textContent = "Monitor temporariamente indisponível";
      document.getElementById("live-description").textContent = "Não foi possível atualizar os dados. Tente novamente em instantes.";
      document.getElementById("process").textContent = "Sem conexão";
      document.getElementById("process-indicator").className = "system-indicator";
      document.getElementById("monitor-indicator").className = "system-indicator";
      document.getElementById("counted").textContent = "—";
      document.getElementById("count-note").textContent = "Dados temporariamente indisponíveis";
      document.getElementById("viewers").textContent = "—";
      document.getElementById("viewers-note").textContent = "Dados temporariamente indisponíveis";
      document.getElementById("uptime").textContent = "—";
    })
    .finally(function() {
      refreshInProgress = false;
      setTimeout(sync, 5000);
    });
}
function setSignalMonitorActive(active, fadeDuration) {
  if (sonarEnabled === active) return;
  sonarEnabled = active;
  signalSessionId++;
  var button = document.getElementById("pulse-button");
  button.classList.toggle("is-active", sonarEnabled);
  button.setAttribute("aria-pressed", String(sonarEnabled));
  button.setAttribute("aria-label", sonarEnabled ? "Desativar monitor de sinal" : "Ativar monitor de sinal");
  if (sonarEnabled) {
    currentLatencyMs = 0;
    targetLatencyMs = 0;
    hasSignalReading = false;
    signalQualityState = "stable";
    currentPulseDuration = 1.6;
    audioProfile = {frequency: 432, harmonicFrequency: 216, minGain: .022, maxGain: .036, harmonicRatio: .35};
    signalQuality = {color: "#06b6d4", glow: "rgba(6,182,212,.35)", amplitude: 4, noise: 0, frequency: 432};
    audioPhase = 0;
    audioBreathPhase = -Math.PI / 2;
    signalAnimationLastTime = null;
    button.style.setProperty("--signal-color", signalQuality.color);
    button.style.setProperty("--signal-glow", signalQuality.glow);
    button.style.setProperty("--signal-pulse-duration", "1.6s");
    button.style.setProperty("--signal-pulse-delay", ".8s");
    document.getElementById("pulse-message").textContent = "432 Hz • Medindo sinal…";
    document.getElementById("pulse-message").style.color = "#94a3b8";
    drawSignal();
    startSignalAudio();
    measureSignal();
    signalProbeInterval = setInterval(measureSignal, 1000);
  } else {
    if (signalProbeInterval) {
      clearInterval(signalProbeInterval);
      signalProbeInterval = 0;
    }
    if (signalAnimationFrame) cancelAnimationFrame(signalAnimationFrame);
    signalAnimationFrame = 0;
    signalAnimationLastTime = null;
    if (signalContext) signalContext.clearRect(0, 0, signalCanvas.width, signalCanvas.height);
    stopSignalAudio(fadeDuration);
    button.style.setProperty("--signal-color", "#06b6d4");
    button.style.setProperty("--signal-glow", "rgba(6,182,212,.28)");
    button.style.setProperty("--signal-pulse-duration", "1.6s");
    button.style.setProperty("--signal-pulse-delay", ".8s");
    document.getElementById("pulse-message").textContent = "";
    document.getElementById("pulse-message").style.color = "#94a3b8";
  }
}
document.getElementById("pulse-button").addEventListener("click", async function() {
  if (sonarEnabled) {
    setSignalMonitorActive(false, .2);
    return;
  }
  if (signalActivationPending) return;
  signalActivationPending = true;
  var activationSequence = ++signalActivationSequence;
  var context = null;
  var AudioContextType = window.AudioContext || window.webkitAudioContext;
  if (AudioContextType) {
    try {
      context = new AudioContextType();
      sonarAudioContext = context;
      await context.resume();
    } catch (error) {
      if (context === sonarAudioContext) sonarAudioContext = null;
      if (context && context.state !== "closed") {
        context.close().catch(function(closeError) {
          console.warn("Não foi possível fechar o áudio do monitor de sinal.", closeError);
        });
      }
      console.warn("Não foi possível iniciar o áudio do monitor de sinal.", error);
    }
  } else {
    console.warn("Web Audio API não está disponível neste navegador.");
  }
  if (activationSequence !== signalActivationSequence || document.hidden) {
    if (context && context === sonarAudioContext) stopSignalAudio(.2);
    return;
  }
  signalActivationPending = false;
  setSignalMonitorActive(true, .2);
});
document.addEventListener("visibilitychange", function() {
  if (!document.hidden) return;
  if (sonarEnabled) setSignalMonitorActive(false, .2);
  if (signalActivationPending) {
    signalActivationPending = false;
    signalActivationSequence++;
    stopSignalAudio(.2);
  }
});
sync();
</script>
</body>
</html>"""

HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Monitor da Live - Discord</title>
<link rel="icon" type="image/png" href="/logo.png">
<style>
  :root {
    --bg: #0b0e14; --panel: #131822; --card: #1a2130;
    --accent: #5865f2; --cyan: #38bdf8; --green: #22c55e;
    --amber: #f59e0b; --red: #ef4444; --text: #f8fafc; --muted: #94a3b8;
  }
  * {
    box-sizing: border-box; margin: 0; padding: 0;
    -webkit-user-select: none; user-select: none;
  }
  body {
    background: var(--bg); color: var(--text);
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    min-height: 100vh; padding: 16px; display: flex; justify-content: center;
  }
  .dashboard { width: 100%; max-width: 980px; }
  .topbar {
    background: var(--panel); border: 1px solid rgba(255,255,255,0.07);
    border-radius: 16px; padding: 16px 20px; display: flex;
    align-items: center; justify-content: space-between; flex-wrap: wrap;
    gap: 12px; margin-bottom: 16px;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-icon {
    width: 44px; height: 44px; border-radius: 12px; background: var(--card);
    display: grid; place-items: center; overflow: hidden;
    border: 1px solid rgba(56,189,248,0.3);
  }
  .brand-icon img { width: 100%; height: 100%; object-fit: cover; }
  .brand h1 { font-size: 17px; font-weight: 800; }
  .brand span { font-size: 12px; color: var(--muted); }
  .topbar-actions { display: flex; align-items: center; gap: 9px; margin-left: auto; }
  .live-pill {
    display: inline-flex; min-height: 34px; align-items: center; gap: 7px;
    padding: 0 11px; border: 1px solid rgba(16, 185, 129, 0.35);
    border-radius: 999px; background: rgba(16, 185, 129, 0.1); color: #34d399;
    font-size: 11px; font-weight: 700;
  }
  .live-pill:not(.wait) {
    box-shadow: 0 0 12px rgba(16,185,129,.18);
    animation: livePillGlow 2s ease-in-out infinite;
  }
  .live-pill.wait {
    background: rgba(245,158,11,0.15); color: var(--amber);
    border-color: rgba(245,158,11,0.35); box-shadow: none; animation: none;
  }
  .logout-link {
    display: inline-flex; align-items: center; justify-content: center; gap: 7px;
    min-height: 34px; padding: 0 11px; border: 1px solid rgba(148,163,184,.16);
    border-radius: 999px; background: rgba(148,163,184,.045); color: #94a3b8;
    font-size: 11px; font-weight: 700; text-decoration: none; white-space: nowrap;
    transition: color .16s ease, border-color .16s ease, background .16s ease;
  }
  .logout-link:hover {
    border-color: rgba(248,113,113,.38); background: rgba(239,68,68,.09); color: #f87171;
  }
  .logout-link:focus-visible { outline: 2px solid rgba(248,113,113,.7); outline-offset: 3px; }
  .logout-link svg { width: 14px; height: 14px; flex: 0 0 14px; }
  .toggle-bot-btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    min-height: 36px; padding: 0 12px; border: 1px solid rgba(248,113,113,.38);
    border-radius: 999px; background: rgba(239,68,68,.12); color: #fca5a5;
    font: inherit; font-size: 12px; font-weight: 800; cursor: pointer; white-space: nowrap;
    box-shadow: inset 0 1px rgba(255,255,255,.035), 0 0 14px rgba(239,68,68,.055);
    transition: color .16s ease, border-color .16s ease, background .16s ease, box-shadow .16s ease;
  }
  .toggle-bot-btn:hover {
    border-color: rgba(248,113,113,.62); background: rgba(239,68,68,.18); color: #fecaca;
    box-shadow: inset 0 1px rgba(255,255,255,.06), 0 0 18px rgba(239,68,68,.11);
  }
  .toggle-bot-btn:focus-visible { outline: 2px solid rgba(248,113,113,.7); outline-offset: 3px; }
  .toggle-bot-btn.is-stopped {
    border-color: rgba(52,211,153,.38); background: rgba(16,185,129,.12); color: #6ee7b7;
    box-shadow: inset 0 1px rgba(255,255,255,.035), 0 0 14px rgba(16,185,129,.055);
  }
  .toggle-bot-btn.is-stopped:hover {
    border-color: rgba(52,211,153,.62); background: rgba(16,185,129,.18); color: #a7f3d0;
    box-shadow: inset 0 1px rgba(255,255,255,.06), 0 0 18px rgba(16,185,129,.11);
  }
  .toggle-bot-btn.is-stopped:focus-visible { outline: 2px solid rgba(52,211,153,.7); outline-offset: 3px; }
  .toggle-bot-btn svg { width: 16px; height: 16px; flex: 0 0 16px; filter: drop-shadow(0 0 3px currentColor); }
  .pulse {
    width: 9px; height: 9px; border-radius: 50%; background: currentColor;
    box-shadow: 0 0 0 0 rgba(16,185,129,.7);
  }
  .live-pill:not(.wait) .pulse { animation: liveDotPulse 2s ease-out infinite; }
  @keyframes liveDotPulse {
    0% { box-shadow: 0 0 0 0 rgba(16,185,129,.7); }
    100% { box-shadow: 0 0 0 6px rgba(16,185,129,0); }
  }
  @keyframes livePillGlow {
    0%, 100% { box-shadow: 0 0 8px rgba(16,185,129,.12); }
    50% { box-shadow: 0 0 12px rgba(16,185,129,.18); }
  }
  .main-grid {
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
    gap: 16px;
  }
  @media (max-width: 840px) { .main-grid { grid-template-columns: 1fr; } }
  .panel {
    min-width: 0;
    background: var(--panel); border: 1px solid rgba(255,255,255,0.07);
    border-radius: 16px; padding: 18px;
  }
  .panel-title {
    font-size: 12px; font-weight: 700; color: var(--muted); margin-bottom: 14px;
    display: flex; justify-content: space-between; align-items: center;
  }
  .panel-tools { display: flex; align-items: center; gap: 8px; }
  .copy-btn {
    display: inline-flex; align-items: center; gap: 5px;
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(255,255,255,0.09);
    color: var(--muted); font: inherit; font-size: 11px; font-weight: 700;
    padding: 3px 8px; border-radius: 999px; cursor: pointer;
    transition: color .15s ease, border-color .15s ease, background .15s ease;
  }
  .copy-btn:hover {
    color: var(--cyan); border-color: rgba(56,189,248,.45);
    background: rgba(56,189,248,.08);
  }
  .copy-btn:active { transform: translateY(1px); }
  .copy-btn.ok {
    color: var(--green); border-color: rgba(34,197,94,.45);
    background: rgba(34,197,94,.1);
  }
  .copy-btn svg { width: 11px; height: 11px; }
  @media (max-width: 840px) {
    .panel-title > span:first-child { min-width: 0; }
    .panel-tools { flex-shrink: 0; }
  }
  .kpi-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
  .kpi {
    background: var(--card); border: 1px solid rgba(255,255,255,0.05);
    border-radius: 14px; padding: 14px;
  }
  .kpi-label { font-size: 12px; color: var(--muted); }
  .kpi-val {
    font-size: 19px; font-weight: 800; margin-top: 6px;
    font-variant-numeric: tabular-nums;
  }
  .kpi-val.accent { color: var(--cyan); }
  .kpi-val.ok { color: var(--green); }
  .kpi-val.warn { color: var(--amber); }
  .kpi-sub { font-size: 11px; color: var(--muted); margin-top: 4px; }
  .tier-card {
    background: var(--card); border: 1px solid rgba(255,255,255,0.05);
    border-radius: 14px; padding: 16px; margin-top: 12px;
  }
  .tier-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    font-size: 13px; font-weight: 700; margin-bottom: 8px;
  }
  .tier-label-group { display: inline-flex; align-items: center; gap: 10px; min-width: 0; }
  .tier-emblem-circle {
    display: grid; width: 34px; height: 34px; flex: 0 0 34px; place-items: center;
    border: 1px solid var(--emblem-border); border-radius: 50%;
    background: var(--emblem-bg); box-shadow: inset 0 0 12px var(--emblem-glow);
  }
  .tier-emblem-circle.current {
    --emblem-border: rgba(74,222,128,.42); --emblem-bg: rgba(34,197,94,.12);
    --emblem-glow: rgba(74,222,128,.08);
  }
  .tier-emblem-circle.next {
    --emblem-border: rgba(56,189,248,.42); --emblem-bg: rgba(56,189,248,.12);
    --emblem-glow: rgba(56,189,248,.08);
  }
  .tier-emblem-circle.final {
    --emblem-border: rgba(245,204,48,.46); --emblem-bg: rgba(245,158,11,.12);
    --emblem-glow: rgba(245,204,48,.08);
  }
  .tier-emblem-circle[hidden] { display: none; }
  .tier-emblem { display: block; width: 23px; height: 23px; object-fit: contain; }
  .tier-emblem[hidden] { display: none; }
  .tier-name { min-width: 0; line-height: 1.35; }
  .current-tier-name { color: #4ade80; }
  .next-tier-name { color: #38bdf8; }
  .max-tier-head { margin: 12px 0 8px; }
  .max-tier-name { color: #F5CC30; letter-spacing: .01em; }
  #tier-pct { flex: 0 0 auto; color: #38bdf8; font-variant-numeric: tabular-nums; }
  #max-pct { flex: 0 0 auto; color: #F5CC30; font-variant-numeric: tabular-nums; }
  .bar-track { background: #090c12; height: 10px; border-radius: 999px; overflow: hidden; }
  .bar-fill {
    background: linear-gradient(90deg, var(--tier-color, var(--cyan)), var(--green));
    height: 100%; width: 0%; transition: width 0.6s ease; border-radius: 999px;
  }
  .bar-track.mini { height: 6px; margin-top: 0; }
  .bar-fill.gold { background: linear-gradient(90deg, #F5CC30, #FF9A0D); }
  .tier-sub {
    display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: start;
    gap: 6px 12px; font-size: 12px; line-height: 1.5;
    color: var(--muted); margin-top: 7px;
  }
  .tier-sub span:last-child { text-align: right; }
  .tier-eta { color: #8bc7e5; font-weight: 600; }
  .tier-heading {
    display: grid; gap: 3px; margin-bottom: 10px;
  }
  .tier-heading-label {
    color: #738197; font-size: 9px; font-weight: 800;
    letter-spacing: .12em; text-transform: uppercase;
  }
  .live-indicator {
    display: inline-flex; align-items: center; gap: 7px;
    color: #4ade80; font-size: 10px; font-weight: 700; letter-spacing: .04em;
  }
  .live-indicator::before {
    width: 7px; height: 7px; border-radius: 50%;
    background: currentColor; box-shadow: 0 0 10px rgba(74,222,128,.35); content: "";
  }
  @media (max-width: 480px) {
    .tier-sub { grid-template-columns: 1fr; }
    .tier-sub span:last-child { text-align: left; }
    .tier-head { gap: 7px; font-size: 12px; }
    .tier-emblem-circle { width: 30px; height: 30px; flex-basis: 30px; }
    .tier-emblem { width: 21px; height: 21px; }
  }
  .feed {
    display: flex; flex-direction: column; gap: 10px; height: 395px; min-width: 0;
    overflow-y: auto; scrollbar-width: none; -ms-overflow-style: none;
  }
  .feed::-webkit-scrollbar { display: none; width: 0; height: 0; }
  .feed, .feed * { -webkit-user-select: text; user-select: text; }
  .ev {
    position: relative; height: auto; min-height: fit-content; flex-shrink: 0; min-width: 0;
    background: rgba(56,189,248,.08); border-left: 3px solid var(--cyan);
    border-radius: 10px; padding: 10px 12px; font-size: 13px; color: #bae6fd;
  }
  .ev-msg { display: block; min-width: 0; overflow-wrap: anywhere; line-height: 1.45; }
  .ev.info { border-left-color: var(--cyan); background: rgba(56,189,248,.08); color: #bae6fd; }
  .ev.ok { border-left-color: var(--green); background: rgba(34,197,94,.08); color: #bbf7d0; }
  .ev.live, .ev.err { border-left-color: var(--red); background: rgba(237,66,69,.09); color: #fecaca; }
  .ev.warn { border-left-color: var(--amber); background: rgba(245,158,11,.09); color: #fde68a; }
  .ev.live-pinned { font-weight: 700; }
  @media (min-width: 721px) {
    .ev.live-pinned .ev-msg { overflow-wrap: normal; white-space: nowrap; font-size: 10px; }
  }
  .foot {
    display: flex; align-items: center; justify-content: space-between;
    flex-wrap: wrap; gap: 10px; margin-top: 12px; font-size: 11px; color: var(--muted);
  }
  #clock {
    display: inline-flex; min-width: 94px; height: 36px; align-items: center;
    justify-content: center; padding: 0 10px; border: 1px solid rgba(56,189,248,.5);
    border-radius: 6px; background: linear-gradient(135deg, rgba(56,189,248,.13), rgba(88,101,242,.12));
    color: var(--cyan); font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 12px; font-weight: 800; letter-spacing: .08em;
    font-variant-numeric: tabular-nums;
  }
</style>
</head>
<body>
<div class="dashboard">
  <div class="topbar">
    <div class="brand">
      <div class="brand-icon"><img src="/logo.png" alt="Logo"></div>
      <div>
        <h1>Monitor da Live - Discord</h1>
        <span>Auto-reconexão ativa 24h · Farm Duplo (Live + Jogo)</span>
      </div>
    </div>
    <div class="topbar-actions">
      <div id="pill" class="live-pill wait">
        <span class="pulse"></span>
        <span id="status">LIGANDO...</span>
      </div>
      <button type="button" id="toggle-bot-btn" class="toggle-bot-btn" aria-label="Parar transmissão">
        <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <rect x="7" y="7" width="10" height="10" rx="1.5"/>
        </svg>
        <span>Parar</span>
      </button>
      <a class="logout-link" href="/admin/logout" title="Encerrar sessão" aria-label="Encerrar sessão administrativa">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
             stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M10 17l5-5-5-5"/>
          <path d="M15 12H3"/>
          <path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6"/>
        </svg>
        <span>Logout</span>
      </a>
    </div>
  </div>
  <div class="main-grid">
    <div class="panel">
      <div class="panel-title">
        <span>Visão geral da transmissão</span>
      </div>
      <div class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label">Tempo de sessão</div>
          <div id="counted" class="kpi-val accent">—</div>
          <div id="hours-dec" class="kpi-sub">Horas contabilizadas</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Espectadores</div>
          <div id="viewers" class="kpi-val ok">—</div>
          <div id="viewer-sub" class="kpi-sub">Sincronizando transmissão</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Horas de jogo</div>
          <div id="game-st" class="kpi-val ok">Verificando conexão</div>
          <div id="game-nm" class="kpi-sub">Jogo monitorado</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Estabilidade do serviço</div>
          <div id="uptime" class="kpi-val">—</div>
          <div id="health-sub" class="kpi-sub">Estado operacional</div>
        </div>
      </div>
      <div class="tier-card">
        <div class="tier-heading">
          <span class="tier-heading-label">Nível atual</span>
          <div class="tier-label-group current-tier-row">
            <span id="curr-tier-icon-wrap" class="tier-emblem-circle current" hidden>
              <img id="curr-tier-icon" class="tier-emblem" alt="" referrerpolicy="no-referrer" hidden>
            </span>
            <span id="curr-tier-name" class="tier-name current-tier-name">Sincronizando nível atual</span>
          </div>
        </div>
        <div class="tier-head">
          <span class="tier-label-group">
            <span id="tier-icon-wrap" class="tier-emblem-circle next" hidden>
              <img id="tier-icon" class="tier-emblem" alt="" referrerpolicy="no-referrer" hidden>
            </span>
            <span id="tier-name" class="tier-name next-tier-name">Próximo nível · —</span>
          </span>
          <span id="tier-pct">—</span>
        </div>
        <div class="bar-track"><div id="bar-fill" class="bar-fill"></div></div>
        <div class="tier-sub">
          <span id="tier-goal">—</span>
          <span id="tier-eta" class="tier-eta">—</span>
        </div>
        <div class="tier-head max-tier-head">
          <span class="tier-label-group">
            <span id="max-tier-icon-wrap" class="tier-emblem-circle final" hidden>
              <img id="max-tier-icon" class="tier-emblem" alt="" referrerpolicy="no-referrer" hidden>
            </span>
            <span id="max-tier-name" class="tier-name max-tier-name">Fenômeno · meta final</span>
          </span>
          <span id="max-pct">—</span>
        </div>
        <div class="bar-track mini"><div id="max-fill" class="bar-fill gold"></div></div>
        <div class="tier-sub">
          <span>Meta de 5.000 h</span>
          <span id="max-eta" class="tier-eta">—</span>
        </div>
      </div>
    </div>
    <div class="panel">
      <div class="panel-title">
        <span>Atividade recente</span>
        <div class="panel-tools">
          <span class="live-indicator">Monitoramento ativo</span>
          <button type="button" id="copy-log" class="copy-btn" title="Copiar eventos"
                  aria-label="Copiar eventos do painel">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"
                 stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="9" y="9" width="11" height="11" rx="2"/>
              <path d="M5 15V5a2 2 0 0 1 2-2h10"/>
            </svg>
            <span id="copy-log-label">Copiar</span>
          </button>
        </div>
      </div>
      <div class="feed" id="feed"></div>
      <div class="foot">
        <span>Atualização automática · 3 s</span>
        <span id="clock" title="Horário local" aria-label="Horário local">--:--:--</span>
      </div>
    </div>
  </div>
</div>
<script>
function updateClock() {
  document.getElementById("clock").textContent = new Date().toLocaleTimeString("pt-BR");
}
function updateTierIcon(id, badge, label) {
  var image = document.getElementById(id);
  var wrapper = document.getElementById(id + "-wrap");
  var iconUrl = badge && typeof badge.icon_url === "string" ? badge.icon_url : "";
  if (!iconUrl) {
    image.hidden = true;
    wrapper.hidden = true;
    image.removeAttribute("src");
    image.alt = "";
    return;
  }
  image.alt = label || "Emblema de nível";
  if (image.getAttribute("src") !== iconUrl) image.src = iconUrl;
  image.hidden = false;
  wrapper.hidden = false;
}
function decodeAdminLog(value) {
  var entities = {"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": "\\\"", "&#x27;": "'"};
  return String(value || "").replace(/&(?:amp|lt|gt|quot|#x27);/gi, function(entity) {
    return entities[entity.toLowerCase()] || entity;
  });
}
function formatLocalLogTime(rawTime) {
  var current = new Date();
  var match = String(rawTime || "").match(/^(\d{2}):(\d{2}):(\d{2})$/);
  if (!match) {
    return current.toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false});
  }
  // The hosted bot logs in UTC; show those timestamps in the browser's local timezone.
  var utcTime = new Date(Date.UTC(
    current.getUTCFullYear(), current.getUTCMonth(), current.getUTCDate(),
    Number(match[1]), Number(match[2]), Number(match[3])
  ));
  return utcTime.toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false});
}
function getLogParts(event) {
  var text = decodeAdminLog(event.msg);
  var timestamp = text.match(/^\s*(\d{2}:\d{2}:\d{2})\s+/);
  var rawTime = timestamp ? timestamp[1] : "";
  if (timestamp) text = text.slice(timestamp[0].length);
  if (!rawTime && /^\d{2}:\d{2}$/.test(event.ts || "")) rawTime = event.ts + ":00";
  return {time: formatLocalLogTime(rawTime), text: text.trim()};
}
function isTechnicalLog(text) {
  return /stream_rtc|media route ready|stream media connection active|ssrc\s*=|handshake|cookies?\\b|cf_clearance|\\brule\s*\d+\\b|streaming badge tiers|total stream hours|\\btier\s+\d+\s*[·.-]|traceback|^\s*file\s+["']|^\s*at\s+\S+|^[\s╔╗╚╝╠╣╦╩╬╟╢╤╧╪╫═─━]+$/i.test(text)
    || /[╔╗╚╝╠╣╦╩╬╟╢╤╧╪╫═─━]/.test(text);
}
function summarizeAdminError(text) {
  if (/token rejected|authentication failed|gateway auth failed|\\b4004\\b/i.test(text)) {
    return "Autenticação recusada; verificando a conexão da conta.";
  }
  if (/failed to join voice channel|unable to join voice|falha ao entrar no canal/i.test(text)) {
    return "Falha ao entrar no canal de voz.";
  }
  if (/all viewers left|viewer.*left voice channel|todos os espectadores saíram/i.test(text)) {
    return "Viewer saiu do canal de voz; a contagem de horas foi pausada.";
  }
  if (/timeout|timed out|sem resposta/i.test(text)) {
    return "Tempo limite excedido; tentando reconectar.";
  }
  if (/disconnect|reconnect|re-joining|rejoining|connection.*(?:closed|lost|reset|refused|failed)|gateway closed|queda|reconect|reiniciando|sessão encerrada|stream ended|stream stopped/i.test(text)) {
    return "Conexão interrompida; reconectando automaticamente.";
  }
  return "Falha detectada; verifique a conexão do serviço.";
}
function getImportantAdminEvent(event) {
  var parts = getLogParts(event);
  var text = parts.text.replace(/\s+/g, " ").trim();
  if (!text || isTechnicalLog(text) || /^[\s^~|]+$/.test(text)) return null;

  if (/transmissão parada manualmente pelo admin/i.test(text)) {
    return {kind: "warn", text: parts.time + " Transmissão parada manualmente pelo admin.", key: "manual-stop"};
  }
  if (/transmissão iniciada manualmente pelo admin/i.test(text)) {
    return {kind: "ok", text: parts.time + " Transmissão iniciada manualmente pelo admin.", key: "manual-start"};
  }

  var viewer = /\\b(?:viewer|alt|secondary|secund[aá]ria|visualizadora)\\b/i.test(text);
  var watching = /watching.{0,40}(?:stream|live)|stream_watch|assistindo.{0,40}(?:live|transmissão)|conta secundária assistindo/i.test(text);
  if (watching) {
    return {kind: "ok", text: parts.time + " Conta viewer confirmada assistindo à transmissão.", key: "viewer-watching"};
  }
  if (/viewer detected in voice channel|stream hour accumulation is active/i.test(text)) {
    return {kind: "ok", text: parts.time + " Viewer confirmado no canal de voz.", key: "viewer-present"};
  }
  if (/gateway authenticated|authenticated|autenticad[oa]|conta principal entrou no sistema|connected to discord successfully|conectado ao discord com sucesso|account connected|conta secundária conectada/i.test(text)) {
    return {
      kind: "ok",
      text: parts.time + (viewer ? " Conta viewer autenticada." : " Conta principal autenticada."),
      key: viewer ? "viewer-auth" : "main-auth"
    };
  }
  if (/transmitting real video|broadcasting live|go live created|transmissão ao vivo iniciada|live stream started/i.test(text)) {
    return {kind: "ok", text: parts.time + " Transmissão Go Live iniciada.", key: "live-start"};
  }
  if (/joining voice channel|joined voice channel|voice channel verified|voice channel connection detected|voice channel connected|entr(?:ou|ando) no canal de voz/i.test(text)) {
    return {
      kind: "ok",
      text: parts.time + (viewer ? " Conta viewer conectada ao canal de voz." : " Conta principal conectada ao canal de voz."),
      key: viewer ? "viewer-voice" : "main-voice"
    };
  }
  if (/viewer.*(?:left|disconnected)|all viewers left|user manually disconnected/i.test(text)) {
    return {kind: "err", text: parts.time + " " + summarizeAdminError(text), key: "viewer-connection"};
  }
  if (event.kind === "err" || /\\b\w*(?:Error|Exception):|\\b(?:error|failed|failure|disconnected|disconnect|reconnect|re-joining|rejoining|closed|reset|refused|ended|stopped|timeout|timed out|erro|falha|queda|reconect|reiniciando|moved to another voice channel)\\b/i.test(text)) {
    return {kind: "err", text: parts.time + " " + summarizeAdminError(text), key: "connection-error"};
  }
  return null;
}
function formatLiveStatus(event) {
  var text = getLogParts(event).text;
  var match = text.match(/Transmissão ativa\s*·\s*(\d+)\s+espectador(?:es)?\s*·\s*(\d{2})\s*h\s*(\d{2})\s*min\s*(\d{2})\s*s\s*·\s*(\d+(?:[.,]\d+)?)\s*h\s+contabilizadas/i);
  if (!match) return "🔴 LIVE · Transmissão ativa";
  var viewerLabel = Number(match[1]) === 1 ? "viewer" : "viewers";
  return "🔴 LIVE (" + match[1] + " " + viewerLabel + ") · " +
    match[2] + "h" + match[3] + "m" + match[4] + "s (" + match[5].replace(",", ".") + "h) counted";
}
function createEventCard(event, pinned) {
  var card = document.createElement("div");
  card.className = "ev " + event.kind + (pinned ? " live-pinned" : "");
  var message = document.createElement("span");
  message.className = "ev-msg";
  message.textContent = event.text;
  card.appendChild(message);
  return card;
}
var liveCardState = {nextUpdateAt: 0, time: "", text: ""};
var liveCardNode = null;
var botTogglePending = false;
function updateBotButton(stopped, label) {
  var button = document.getElementById("toggle-bot-btn");
  var action = stopped ? "Iniciar" : "Parar";
  var icon = stopped
    ? '<path d="M8 5.5v13l10.5-6.5z"/>'
    : '<rect x="7" y="7" width="10" height="10" rx="1.5"/>';
  button.className = "toggle-bot-btn" + (stopped ? " is-stopped" : "");
  button.setAttribute("aria-label", action + " transmissão");
  button.innerHTML = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">' + icon + '</svg><span>' + (label || action) + '</span>';
}
function renderBotState(stopped) {
  document.getElementById("status").textContent = stopped ? "PARADO" : "LIGANDO...";
  document.getElementById("pill").className = "live-pill wait";
  updateBotButton(stopped);
}
function getEventSecondOfDay(event) {
  var text = decodeAdminLog(event.msg);
  var timestamp = text.match(/^\\s*(\\d{2}):(\\d{2}):(\\d{2})\\s+/);
  if (timestamp) return Number(timestamp[1]) * 3600 + Number(timestamp[2]) * 60 + Number(timestamp[3]);
  var fallback = String(event.ts || "").match(/^(\\d{2}):(\\d{2})$/);
  return fallback ? Number(fallback[1]) * 3600 + Number(fallback[2]) * 60 : null;
}
function sync() {
  fetch("/api/admin/status", {cache: "no-store"})
    .then(function(r) {
      if (r.status === 401) {
        window.location.replace("/admin");
        return null;
      }
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(function(d) {
      if (!d) return;
      var stopped = d.stopped === true;
      document.getElementById("status").textContent = stopped ? "PARADO" : (d.online ? "AO VIVO" : (d.bot_process_running ? "PREPARANDO" : "OFFLINE"));
      document.getElementById("pill").className = !stopped && d.online ? "live-pill" : "live-pill wait";
      if (!botTogglePending) {
        var shuttingDown = stopped && d.bot_process_running;
        var toggleButton = document.getElementById("toggle-bot-btn");
        toggleButton.disabled = shuttingDown;
        toggleButton.style.opacity = shuttingDown ? "0.6" : "";
        toggleButton.style.cursor = shuttingDown ? "wait" : "";
        updateBotButton(stopped, shuttingDown ? "Parando..." : undefined);
      }
      document.getElementById("counted").textContent = d.counted || "00h 00m 00s";
      document.getElementById("hours-dec").textContent = Number(d.session_hours || 0).toLocaleString("pt-BR", {minimumFractionDigits: 2, maximumFractionDigits: 2}) + " h contabilizadas nesta sessão";
      var viewerCount = Number(d.viewers || 0);
      document.getElementById("viewers").textContent = viewerCount.toLocaleString("pt-BR");
      document.getElementById("viewer-sub").textContent = !d.online
        ? "Disponível durante uma transmissão"
        : (viewerCount === 1 ? "1 pessoa acompanhando agora" : (viewerCount > 1 ? "Pessoas acompanhando agora" : "Nenhum espectador no momento"));

      var rawGameStatus = d.game_status || "";
      var gStatus = rawGameStatus.indexOf("Cookie") !== -1
        ? "Autenticação necessária"
        : (rawGameStatus.indexOf("Ativa") === 0 ? "Registrando horas" : "Aguardando conexão");
      var gst = document.getElementById("game-st");
      gst.textContent = gStatus;
      gst.className = rawGameStatus.indexOf("Cookie") !== -1 ? "kpi-val warn" : "kpi-val ok";
      document.getElementById("game-nm").textContent = d.game_name || "Forza Horizon 5";

      document.getElementById("uptime").textContent = d.uptime || "0 min";
      var reconnects = Number(d.reconnects || 0);
      var reconnectLabel = reconnects === 0 ? "Sem reconexões" : reconnects === 1 ? "1 reconexão" : reconnects + " reconexões";
      var mediaLabel = d.media === "Vídeo Ativo" ? "Vídeo ativo" : (d.media === "Modo Silencioso" ? "Áudio de reserva" : "Mídia em preparação");
      document.getElementById("health-sub").textContent = reconnectLabel + " · " + mediaLabel;

      var currentTierLabel = d.curr_tier || "Sem nível";
      document.getElementById("curr-tier-name").textContent = currentTierLabel;
      updateTierIcon("curr-tier-icon", d.curr_badge || {}, currentTierLabel);
      document.getElementById("tier-name").textContent = "Próximo nível · " + (d.tier_name || "Nível 1");
      updateTierIcon("tier-icon", d.tier_badge || {}, d.tier_name || "Próximo nível");
      var tierPercent = Number(d.tier_pct || 0);
      var tierPct = document.getElementById("tier-pct");
      tierPct.textContent = tierPercent.toLocaleString("pt-BR", {maximumFractionDigits: 1}) + "%";
      document.getElementById("tier-goal").textContent = d.tier_goal || "0 h de 1 h";
      document.getElementById("tier-eta").textContent = d.tier_eta || "—";
      document.getElementById("bar-fill").style.width = (d.tier_pct || 0) + "%";

      var maxPercent = Number(d.max_pct || 0);
      document.getElementById("max-fill").style.width = maxPercent + "%";
      var maxPct = document.getElementById("max-pct");
      maxPct.textContent = maxPercent.toLocaleString("pt-BR", {maximumFractionDigits: 2}) + "%";
      updateTierIcon("max-tier-icon", d.max_badge || {}, "Nível 10 · Fenômeno");
      document.getElementById("max-eta").textContent = d.max_eta || "—";

      var feed = document.getElementById("feed");
      var list = (d.events || []).slice();
      var latestLive = null;
      var history = [];
      var seenHistory = Object.create(null);
      var previousSeconds = null;
      var previousChronology = null;
      var dayOffset = 0;
      for (var i = 0; i < list.length; i++) {
        var eventSeconds = getEventSecondOfDay(list[i]);
        if (eventSeconds !== null) {
          if (previousSeconds !== null && eventSeconds < previousSeconds - 43200) dayOffset += 86400;
          previousSeconds = eventSeconds;
        }
        var chronology = eventSeconds === null
          ? (previousChronology === null ? i : previousChronology)
          : eventSeconds + dayOffset;
        previousChronology = chronology;
        if (list[i].source === "stream_status") {
          latestLive = list[i];
          continue;
        }
        var importantEvent = getImportantAdminEvent(list[i]);
        if (!importantEvent) continue;
        var eventKey = importantEvent.key + "|" + importantEvent.text;
        var manualBotEvent = importantEvent.key === "manual-stop" || importantEvent.key === "manual-start";
        if (!manualBotEvent) {
          if (seenHistory[eventKey]) continue;
          seenHistory[eventKey] = true;
        }
        history.push({event: importantEvent, chronology: chronology, order: i});
      }

      history.sort(function(a, b) {
        return a.chronology - b.chronology || a.order - b.order;
      });
      var cards = document.createDocumentFragment();
      var recentHistory = history.slice(-40);
      for (var j = 0; j < recentHistory.length; j++) {
        cards.appendChild(createEventCard(recentHistory[j].event, false));
      }
      if (d.online && latestLive) {
        var now = Date.now();
        if (!liveCardNode || !liveCardState.text || now >= liveCardState.nextUpdateAt) {
          liveCardState.time = formatLocalLogTime("");
          liveCardState.text = formatLiveStatus(latestLive);
          liveCardState.nextUpdateAt = now + 10000;
        }
        if (!liveCardNode) liveCardNode = createEventCard({kind: "live", text: ""}, true);
        liveCardNode.querySelector(".ev-msg").textContent = liveCardState.time + " " + liveCardState.text;
        cards.appendChild(liveCardNode);
      } else {
        liveCardNode = null;
        liveCardState = {nextUpdateAt: 0, time: "", text: ""};
      }
      if (cards.childNodes.length) {
        feed.replaceChildren(cards);
      } else {
        feed.textContent = "Nenhuma atividade importante registrada recentemente.";
      }
      feed.scrollTop = feed.scrollHeight;
    })
    .catch(function() {
      document.getElementById("status").textContent = "Falha ao atualizar";
      document.getElementById("pill").className = "live-pill wait";
      var errorCard = createEventCard({
        kind: "err",
        text: formatLocalLogTime("") + " Não foi possível atualizar os registros do painel."
      }, false);
      var feed = document.getElementById("feed");
      feed.replaceChildren(errorCard);
      feed.scrollTop = feed.scrollHeight;
    });
}
function buildLogText() {
  var out = ["DiscordMission · log do painel · " + new Date().toLocaleString("pt-BR")];
  var nodes = document.querySelectorAll("#feed .ev");
  for (var i = 0; i < nodes.length; i++) {
    var msgEl = nodes[i].querySelector(".ev-msg");
    if (!msgEl) continue;
    out.push(msgEl.textContent);
  }
  return out.join("\\n");
}

function writeClipboard(text) {
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text);
  }
  return new Promise(function (resolve, reject) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy") ? resolve() : reject(new Error("execCommand"));
    } catch (e) {
      reject(e);
    } finally {
      document.body.removeChild(ta);
    }
  });
}

function flashCopyState(btn, label, text, ok) {
  btn.classList.toggle("ok", ok);
  label.textContent = text;
  clearTimeout(btn._t);
  btn._t = setTimeout(function () {
    btn.classList.remove("ok");
    label.textContent = "Copiar";
  }, 1600);
}

document.getElementById("copy-log").addEventListener("click", function () {
  var btn = this;
  var label = document.getElementById("copy-log-label");
  var text = buildLogText();
  if (text.split("\\n").length <= 1) {
    flashCopyState(btn, label, "Sem eventos", false);
    return;
  }
  writeClipboard(text)
    .then(function () { flashCopyState(btn, label, "Copiado!", true); })
    .catch(function () { flashCopyState(btn, label, "Falhou", false); });
});
document.getElementById("toggle-bot-btn").addEventListener("click", function () {
  if (botTogglePending) return;
  var button = this;
  var stopped = button.classList.contains("is-stopped");
  botTogglePending = true;
  button.disabled = true;
  button.style.opacity = "0.6";
  button.style.cursor = "wait";
  updateBotButton(stopped, stopped ? "Iniciando..." : "Parando...");
  fetch("/api/admin/toggle-stop", {method: "POST"})
    .then(function (response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    })
    .then(function (data) {
      if (typeof data.stopped !== "boolean") throw new Error("Resposta inválida");
      botTogglePending = false;
      button.disabled = false;
      button.style.opacity = "";
      button.style.cursor = "";
      renderBotState(data.stopped);
      if (data.stopped) {
        button.disabled = true;
        button.style.opacity = "0.6";
        button.style.cursor = "wait";
        updateBotButton(true, "Parando...");
      }
      sync();
    })
    .catch(function (error) {
      console.error("Não foi possível alterar o estado da transmissão:", error);
      botTogglePending = false;
      button.disabled = false;
      button.style.opacity = "";
      button.style.cursor = "";
      updateBotButton(stopped);
      sync();
      window.alert("Não foi possível alterar o estado da transmissão. Tente novamente.");
    });
});
updateClock();
setInterval(updateClock, 1000);
sync();
setInterval(sync, 3000);
</script>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def _send_html(self, status, body):
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _admin_login_page(self, message=""):
        error = f'<p class="error">{html.escape(message)}</p>' if message else ""
        return """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Mission Monitor · Acesso Admin</title>
<style>
  :root { color-scheme: dark; font-family: "Segoe UI", system-ui, sans-serif; background: #0b0e14; color: #f8fafc; }
  * { box-sizing: border-box; }
  body {
    min-height: 100vh; margin: 0; padding: 24px; display: grid; place-items: center;
    background: radial-gradient(ellipse at center top, #172033 0%, #0b0e14 62%);
  }
  .login-card {
    width: min(100%, 390px); padding: 36px 30px 32px; border: 1px solid rgba(255,255,255,.08);
    border-radius: 16px; background: #131822; box-shadow: 0 24px 70px rgba(0,0,0,.4);
  }
  .brand-icon {
    width: 64px; height: 64px; margin: 0 auto 18px; padding: 5px; overflow: hidden;
    border: 1px solid rgba(56,189,248,.3); border-radius: 16px; background: #1a2130;
    box-shadow: 0 0 24px rgba(56,189,248,.09);
  }
  .brand-icon img { width: 100%; height: 100%; display: block; object-fit: cover; border-radius: 11px; }
  h1 { margin: 0; text-align: center; font-size: 1.2rem; font-weight: 800; }
  .subtitle { margin: 8px 0 28px; text-align: center; color: #94a3b8; font-size: .85rem; }
  .error {
    margin: -10px 0 18px; padding: 10px 12px; border: 1px solid rgba(239,68,68,.35);
    border-radius: 8px; background: rgba(239,68,68,.08); color: #fca5a5; font-size: .85rem;
  }
  label { display: block; margin: 18px 0 8px; color: #e2e8f0; font-size: .85rem; font-weight: 650; }
  .field {
    height: 45px; display: flex; align-items: center; overflow: hidden;
    border: 1px solid rgba(255,255,255,.1); border-radius: 8px; background: #1a2130;
    transition: border-color .15s ease, box-shadow .15s ease;
  }
  .field:focus-within { border-color: #5865f2; box-shadow: 0 0 0 3px rgba(88,101,242,.16); }
  .field-icon, .toggle-password {
    width: 44px; height: 100%; flex: 0 0 44px; display: grid; place-items: center;
    color: #94a3b8; background: rgba(255,255,255,.025);
  }
  .field-icon { border-right: 1px solid rgba(255,255,255,.07); }
  .field-icon svg { width: 17px; height: 17px; }
  input {
    width: 100%; min-width: 0; height: 100%; padding: 0 12px; border: 0; outline: 0;
    background: transparent; color: #f8fafc; font: inherit; font-size: .9rem;
  }
  input::placeholder { color: #718096; }
  .toggle-password {
    border: 0; border-left: 1px solid rgba(255,255,255,.07); cursor: pointer;
  }
  .toggle-password:hover { color: #38bdf8; }
  .toggle-password svg { width: 17px; height: 17px; }
  .submit {
    width: 100%; height: 46px; margin-top: 18px; display: flex; align-items: center;
    justify-content: center; gap: 9px; border: 0; border-radius: 9px;
    background: #5865f2; color: #fff; font: inherit; font-size: .9rem; font-weight: 800;
    cursor: pointer; box-shadow: 0 7px 20px rgba(88,101,242,.25);
    transition: background .15s ease, transform .15s ease;
  }
  .submit:hover { background: #6875ff; transform: translateY(-1px); }
  .submit svg { width: 16px; height: 16px; }
  .footer { margin: 22px 0 0; text-align: center; color: #718096; font-size: .72rem; }
  @media (max-width: 420px) { .login-card { padding: 30px 22px 26px; } }
</style>
</head>
<body>
<main class="login-card">
  <div class="brand-icon">
    <img src="/logo.png" alt="Logo DiscordMission">
  </div>
  <h1>Mission Monitor</h1>
  <p class="subtitle">Acesso administrativo do DiscordMission</p>
  {{ERROR}}
  <form method="post" action="/admin/login" autocomplete="on">
    <label for="username">Usuário</label>
    <div class="field">
      <span class="field-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="8" r="3.2"/><path d="M5.5 20v-1.4a6.5 6.5 0 0 1 13 0V20Z"/>
        </svg>
      </span>
      <input id="username" name="username" autocomplete="username" placeholder="Digite seu usuário" required autofocus>
    </div>
    <label for="password">Senha</label>
    <div class="field">
      <span class="field-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="8" cy="15" r="4"/><path d="m11 12 8-8m-3 3 2 2m-5 1 2 2"/>
        </svg>
      </span>
      <input id="password" type="password" name="password" autocomplete="current-password" placeholder="Digite sua senha" required>
      <button class="toggle-password" type="button" id="toggle-password" aria-label="Mostrar senha" aria-pressed="false">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M2.5 12s3.2-6 9.5-6 9.5 6 9.5 6-3.2 6-9.5 6-9.5-6-9.5-6Z"/>
          <circle cx="12" cy="12" r="2.5"/>
        </svg>
      </button>
    </div>
    <button class="submit" type="submit">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M10 7 15 12l-5 5M15 12H4"/><path d="M13 4h5a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-5"/>
      </svg>
      Entrar no Painel
    </button>
  </form>
  <p class="footer">DiscordMission · Monitor 24/7 · Sessão protegida</p>
</main>
<script>
var passwordInput = document.getElementById("password");
var togglePassword = document.getElementById("toggle-password");
togglePassword.addEventListener("click", function() {
  var showPassword = passwordInput.type === "password";
  passwordInput.type = showPassword ? "text" : "password";
  togglePassword.setAttribute("aria-pressed", String(showPassword));
  togglePassword.setAttribute("aria-label", showPassword ? "Ocultar senha" : "Mostrar senha");
});
</script>
</body>
</html>""".replace("{{ERROR}}", error)

    def _status_payload(self, is_admin):
        mins = int((time.time() - START_TS) // 60)
        uptime = f"{mins // 60}h {mins % 60}m" if mins >= 60 else f"{mins} min"
        bot_process_running = bool(CURRENT_PROC and CURRENT_PROC.poll() is None)
        if not is_admin:
            telemetry_active = str(STATE["game_status"]).startswith("Ativa")
            if STATE["online"] and telemetry_active:
                farm_mode = "Live + Tempo de Jogo"
            elif STATE["online"]:
                farm_mode = "Go Live"
            elif telemetry_active:
                farm_mode = "Tempo de Jogo"
            else:
                farm_mode = "Preparando" if bot_process_running else "Em espera"
            return {
                "status": STATE["status"],
                "online": STATE["online"],
                "counted": STATE["counted"],
                "viewers": STATE["viewers"],
                "call_members": STATE["call_members"],
                "bot_process_running": bot_process_running,
                "uptime": uptime,
                "game_name": STATE["game_name"],
                "farm_mode": farm_mode,
            }

        total_hrs = STATE["base_hours"] + STATE["session_hours"]
        curr_t, t_name, t_goal, t_pct, t_eta, max_pct, max_eta = get_tier_info(
            total_hrs
        )
        current_level = get_tier_level(total_hrs)
        next_level = current_level + 1 if current_level < len(TIERS) else None
        return {
            "status": STATE["status"],
            "online": STATE["online"],
            "stopped": bot_is_stopped(),
            "counted": STATE["counted"],
            "session_hours": STATE["session_hours"],
            "viewers": STATE["viewers"],
            "media": STATE["media"],
            "game_status": STATE["game_status"],
            "game_name": STATE["game_name"],
            "reconnects": STATE["reconnects"],
            "curr_tier": curr_t,
            "curr_badge": get_tier_badge(current_level),
            "tier_name": t_name,
            "tier_badge": get_tier_badge(next_level),
            "tier_goal": t_goal,
            "tier_pct": t_pct,
            "tier_eta": t_eta,
            "max_pct": max_pct,
            "max_badge": get_tier_badge(10),
            "max_eta": max_eta,
            "uptime": uptime,
            "events": list(ADMIN_EVENTS),
        }

    def _render_public_page(self):
        data = self._status_payload(False)
        online = data["online"]
        running = data["bot_process_running"]
        values = {
            "STATUS_CLASS": "online" if online else ("preparing" if running else ""),
            "STATUS_TEXT": (
                "AO VIVO" if online else ("PREPARANDO" if running else "OFFLINE")
            ),
            "HERO_CLASS": "is-live" if online else "",
            "LIVE_STATE": (
                "A missão está no ar"
                if online
                else ("Preparando a transmissão" if running else "Transmissão offline")
            ),
            "LIVE_DESCRIPTION": (
                "A transmissão está acontecendo agora."
                if online
                else (
                    "O motor está ativo e iniciará uma nova sessão assim que estiver pronto."
                    if running
                    else "O monitor mostrará o estado da transmissão assim que o processo estiver ativo."
                )
            ),
            "COUNTED": data["counted"] if online else "—",
            "COUNT_NOTE": (
                "Tempo contado nesta transmissão"
                if online
                else "Disponível durante uma transmissão"
            ),
            "VIEWERS": data["viewers"] if online else "—",
            "VIEWERS_NOTE": (
                "Assistindo à transmissão ao vivo"
                if online
                else "Disponível durante uma transmissão"
            ),
            "CALL_MEMBERS": data["call_members"],
            "PROCESS_INDICATOR_CLASS": "online" if running else "",
            "PROCESS": "Operacional" if running else "Parado",
            "UPTIME": data["uptime"],
            "GAME_NAME": data["game_name"],
            "FARM_MODE": data["farm_mode"],
        }
        page = PUBLIC_HTML
        for key, value in values.items():
            page = page.replace("{{" + key + "}}", html.escape(str(value)))
        return page

    def _send_healthz(self, head_only=False):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "2")
        self.end_headers()
        if not head_only:
            self.wfile.write(b"ok")

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if path in ("/healthz", "/"):
            self._send_healthz(head_only=True)
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/healthz":
            self._send_healthz(head_only=False)
            return
        if path == "/":
            self._send_html(200, self._render_public_page())
            return

        if path == "/admin":
            if load_admin_credentials() is None:
                self._send_html(
                    503,
                    self._admin_login_page("Admin não configurado no session.json."),
                )
                return
            if not has_admin_session(self.headers.get("Cookie", "")):
                self._send_html(200, self._admin_login_page())
                return
            self._send_html(200, HTML)
        elif path == "/admin/logout":
            revoke_admin_session(self.headers.get("Cookie", ""))
            self.send_response(303)
            self.send_header("Location", "/admin")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Set-Cookie",
                "admin_session=; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=0",
            )
            self.end_headers()
        elif path == "/logo.png" and os.path.exists("assets/logo.png"):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            with open("assets/logo.png", "rb") as img_f:
                self.wfile.write(img_f.read())
        elif path == "/webhook-avatar.png" and os.path.exists(
            "assets/webhook-avatar.png"
        ):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            with open("assets/webhook-avatar.png", "rb") as img_f:
                self.wfile.write(img_f.read())
        elif path == "/api/admin/status":
            if load_admin_credentials() is None or not has_admin_session(
                self.headers.get("Cookie", "")
            ):
                payload = {"error": "admin session expired"}
                status = 401
            else:
                payload = self._status_payload(True)
                status = 200
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/status":
            payload = self._status_payload(False)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            body = json.dumps(payload).encode("utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/admin/toggle-stop":
            if load_admin_credentials() is None or not has_admin_session(
                self.headers.get("Cookie", "")
            ):
                payload = {"error": "admin session expired"}
                status = 401
            else:
                global BOT_STOPPED, MANUAL_START_PENDING
                with BOT_STOPPED_LOCK:
                    BOT_STOPPED = not BOT_STOPPED
                    stopped = BOT_STOPPED
                    MANUAL_START_PENDING = not stopped
                if stopped:
                    STATE["status"] = "PARADO"
                    STATE["online"] = False
                    STATE["counted"] = "00h 00m 00s"
                    STATE["session_hours"] = 0.0
                    STATE["viewers"] = "0"
                    STATE["call_members"] = "0"
                    add_admin_event("Transmissão parada manualmente pelo admin")
                    send_wh(
                        "manual_stop",
                        "⏹️ Transmissão Parada pelo Admin",
                        "Transmissão parada manualmente pelo Painel Admin (/admin), e não por queda ou reinício do Render. O auto-restart ficará suspenso até que a transmissão seja iniciada novamente pelo painel.",
                        0xEF4444,
                        live_status_fields(
                            GAME_NAME,
                            "Painel Admin (/admin) · Manual",
                            "Suspenso",
                            "Parada",
                            0,
                        ),
                        cooldown=0,
                    )
                    threading.Thread(
                        target=kill_bot,
                        kwargs={"graceful": True},
                        daemon=True,
                    ).start()
                else:
                    WH_COOLDOWNS.pop("live_ok", None)
                    add_admin_event("Transmissão iniciada manualmente pelo admin")
                payload = {"stopped": stopped}
                status = 200
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path != "/admin/login":
            self.send_error(404)
            return
        credentials = load_admin_credentials()
        if credentials is None:
            self._send_html(
                503, self._admin_login_page("Admin não configurado no session.json.")
            )
            return

        remote_ip = self.client_address[0]
        if admin_login_limited(remote_ip):
            self._send_html(
                429,
                self._admin_login_page(
                    "Muitas tentativas. Tente novamente mais tarde."
                ),
            )
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if content_length <= 0 or content_length > 4096:
            self.send_error(400)
            return
        form_data = self.rfile.read(content_length).decode("utf-8", "replace")
        form = parse_qs(form_data, keep_blank_values=True)
        submitted_username = form.get("username", [""])[0]
        submitted_password = form.get("password", [""])[0]
        username_valid = admin_username_matches(submitted_username, credentials[0])
        password_valid = hmac.compare_digest(
            submitted_password.encode("utf-8"),
            credentials[1].encode("utf-8"),
        )
        if not (username_valid and password_valid):
            record_admin_login_failure(remote_ip)
            self._send_html(401, self._admin_login_page("Usuário ou senha inválidos."))
            return

        with ADMIN_LOGIN_LOCK:
            ADMIN_LOGIN_FAILURES.pop(remote_ip, None)
        session_id = create_admin_session()
        session_cookie = SimpleCookie()
        session_cookie["admin_session"] = session_id
        session_cookie["admin_session"]["httponly"] = True
        session_cookie["admin_session"]["secure"] = True
        session_cookie["admin_session"]["samesite"] = "Strict"
        session_cookie["admin_session"]["path"] = "/"
        session_cookie["admin_session"]["max-age"] = ADMIN_SESSION_MAX_AGE
        self.send_response(303)
        self.send_header("Location", "/admin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", session_cookie.output(header="", sep="").strip())
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=watchdog_loop, daemon=True).start()
    threading.Thread(target=fetch_discord_base_hours, daemon=True).start()
    threading.Thread(target=run_bot, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
