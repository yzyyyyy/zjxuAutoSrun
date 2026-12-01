#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""深澜(Srun)校园网自动认证

  python3 srun_auth.py            掉线才认证
  python3 srun_auth.py --force    强制重新认证
  python3 srun_auth.py --status   查看在线信息
  python3 srun_auth.py --logout   主动下线
  python3 srun_auth.py --loop 60  常驻模式，每 60 秒检查一次
  python3 srun_auth.py --quiet    减少输出

配置从同目录的 srun.conf 读取，格式见 srun.conf.example。
"""
import base64
import hashlib
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
CONF_FILE = os.environ.get("SRUN_CONF") or os.path.join(_HERE, "srun.conf")
LOG_FILE = os.environ.get("SRUN_LOG", "")
LOCK_FILE = "/tmp/srun.lock"

TIMEOUT = 12
RETRY = 3
PROBE_URL = "http://connect.rom.miui.com/generate_204"

CONF = {}


def load_conf(path=CONF_FILE):
    conf = {}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                conf[key.strip().upper()] = val.strip().strip('"').strip("'")
    except OSError:
        sys.stderr.write("找不到配置文件: %s\n" % path)
        sys.exit(2)

    for key in ("PORTAL", "USERNAME", "PASSWORD"):
        if not conf.get(key):
            sys.stderr.write("配置项 %s 不能为空: %s\n" % (key, path))
            sys.exit(2)

    conf.setdefault("AC_ID", "1")
    conf.setdefault("DOMAIN", "")
    conf.setdefault("NIGHT_START", "23:30")
    conf.setdefault("NIGHT_END", "06:00")
    conf["PORTAL"] = conf["PORTAL"].rstrip("/")
    return conf


# ---------------- HTTP ----------------
try:
    import urllib.parse as _uparse
    import urllib.request as _urequest
    _HAS_URLLIB = True
except ImportError:
    _uparse = None
    _HAS_URLLIB = False

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _quote(text, safe=""):
    if _uparse is not None:
        return _uparse.quote(text, safe=safe)
    out = []
    for byte in text.encode("utf-8"):
        ch = chr(byte)
        if ch.isalnum() or ch in "-_.~" or ch in safe:
            out.append(ch)
        else:
            out.append("%%%02X" % byte)
    return "".join(out)


def _urlencode(pairs):
    if _uparse is not None:
        return _uparse.urlencode(pairs)
    return "&".join("%s=%s" % (_quote(str(k)), _quote(str(v))) for k, v in pairs)


def _which(name):
    for path in os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin").split(os.pathsep):
        full = os.path.join(path, name)
        if os.path.isfile(full) and os.access(full, os.X_OK):
            return full
    return None


_DOWNLOADER = []


def _downloader():
    if not _DOWNLOADER:
        for name, args in (
            ("curl", ["-s", "-m", str(TIMEOUT), "--noproxy", "*"]),
            ("wget", ["-q", "-O", "-", "-T", str(TIMEOUT)]),
            ("uclient-fetch", ["-q", "-O", "-", "-T", str(TIMEOUT)]),
        ):
            found = _which(name)
            if found:
                _DOWNLOADER.append([found] + args)
                break
        else:
            _DOWNLOADER.append(None)
    return _DOWNLOADER[0]


def http_get(url, timeout=TIMEOUT):
    """取回响应正文，优先用 urllib，OpenWrt 上退化为 curl/wget"""
    if _HAS_URLLIB:
        opener = _urequest.build_opener(_urequest.ProxyHandler({}))
        req = _urequest.Request(url, headers={
            "User-Agent": _UA, "Accept": "*/*", "Connection": "close"})
        with opener.open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")

    downloader = _downloader()
    if downloader is None:
        raise RuntimeError("没有可用的下载工具（urllib / curl / wget）")
    import subprocess
    proc = subprocess.run(downloader + [url], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=timeout + 5)
    return proc.stdout.decode("utf-8", "replace")


def _jsonp(text):
    start, end = text.find("("), text.rfind(")")
    if start != -1 and end > start:
        text = text[start + 1:end]
    return json.loads(text)


def _ts():
    return int(time.time() * 1000)


# ---------------- 加密 ----------------
_STD_ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_SRUN_ALPHA = "LVoJPiCN2R8G90yg+hmFHuacZ1OWMnrsSTXkYpUq/3dlbfKwv6xztjI7DeBE45QA"
_B64_MAP = dict(zip(_STD_ALPHA.encode(), _SRUN_ALPHA.encode()))
MASK = 0xFFFFFFFF


def _ordat(msg, index):
    return ord(msg[index]) if len(msg) > index else 0


def _sencode(msg, with_len):
    words = []
    for i in range(0, len(msg), 4):
        words.append(_ordat(msg, i) | (_ordat(msg, i + 1) << 8) |
                     (_ordat(msg, i + 2) << 16) | (_ordat(msg, i + 3) << 24))
    if with_len:
        words.append(len(msg))
    return words


def _lencode(words, with_len):
    count = len(words)
    limit = (count - 1) << 2
    if with_len:
        tail = words[count - 1]
        if tail < limit - 3 or tail > limit:
            return None
        limit = tail
    chars = []
    for i in range(count):
        word = words[i] & MASK
        chars.append(chr(word & 0xFF))
        chars.append(chr((word >> 8) & 0xFF))
        chars.append(chr((word >> 16) & 0xFF))
        chars.append(chr((word >> 24) & 0xFF))
    text = "".join(chars)
    return text[:limit] if with_len else text


def xencode(msg, key):
    """XXTEA，与门户 JS 的 encode() 等价"""
    if msg == "":
        return ""
    words = _sencode(msg, True)
    keys = _sencode(key, False)
    if len(keys) < 4:
        keys = keys + [0] * (4 - len(keys))

    last = len(words) - 1
    z, y = words[last], words[0]
    delta = 0x86014019 | 0x183639A0
    total = int(6 + 52 // (last + 1))
    rounds = 0
    e = p = 0

    while total > 0:
        total -= 1
        rounds = (rounds + delta) & MASK
        e = (rounds >> 2) & 3
        p = 0
        while p < last:
            y = words[p + 1]
            mix = ((z >> 5) ^ (y << 2)) & MASK
            mix = (mix + (((y >> 3) ^ (z << 4)) ^ (rounds ^ y))) & MASK
            mix = (mix + (keys[(p & 3) ^ e] ^ z)) & MASK
            words[p] = (words[p] + mix) & MASK
            z = words[p]
            p += 1
        y = words[0]
        mix = ((z >> 5) ^ (y << 2)) & MASK
        mix = (mix + (((y >> 3) ^ (z << 4)) ^ (rounds ^ y))) & MASK
        mix = (mix + (keys[(p & 3) ^ e] ^ z)) & MASK
        words[last] = (words[last] + mix) & MASK
        z = words[last]

    return _lencode(words, False)


def srun_base64(text):
    raw = base64.b64encode(text.encode("latin-1"))
    return bytes(_B64_MAP.get(byte, byte) for byte in raw).decode("ascii")


# ---------------- 接口 ----------------
def full_user():
    return CONF["USERNAME"] + CONF.get("DOMAIN", "")


def get_challenge(user, ip=""):
    url = "%s/cgi-bin/get_challenge?callback=cb&username=%s&ip=%s&_=%d" % (
        CONF["PORTAL"], _quote(user), _quote(ip), _ts())
    data = _jsonp(http_get(url))
    token = data.get("challenge") or data.get("token")
    if not token:
        raise RuntimeError("获取 token 失败: %s" % json.dumps(data, ensure_ascii=False)[:200])
    return token, data.get("client_ip", "")


def login(ip=""):
    user = full_user()
    token, client_ip = get_challenge(user, ip)
    ip = ip or client_ip
    ac_id = CONF["AC_ID"]

    hmd5 = hashlib.md5((CONF["PASSWORD"] + token).encode()).hexdigest()
    info = json.dumps({
        "username": user,
        "password": CONF["PASSWORD"],
        "ip": ip,
        "acid": ac_id,
        "enc_ver": "srun_bx1",
    }, separators=(",", ":"))
    info_enc = "{SRBX1}" + srun_base64(xencode(info, token))

    checksum = hashlib.sha1((token + user + token + hmd5 + token + ac_id +
                             token + ip + token + "200" + token + "1" +
                             token + info_enc).encode()).hexdigest()

    params = [
        ("action", "login"), ("username", user), ("password", "{MD5}" + hmd5),
        ("os", "Windows NT"), ("name", "Windows"), ("double_stack", "0"),
        ("chksum", checksum), ("info", info_enc), ("ac_id", ac_id),
        ("ip", ip), ("n", "200"), ("type", "1"),
        ("callback", "cb"), ("_", str(_ts())),
    ]
    url = "%s/cgi-bin/srun_portal?%s" % (CONF["PORTAL"], _urlencode(params))
    try:
        return _jsonp(http_get(url))
    except Exception as exc:
        return {"error": "parse_error", "error_msg": str(exc)}


def status():
    try:
        url = "%s/cgi-bin/rad_user_info?callback=cb&_=%d" % (CONF["PORTAL"], _ts())
        return _jsonp(http_get(url))
    except Exception as exc:
        return {"error": "exception", "error_msg": str(exc)}


def logout():
    params = [("action", "logout"), ("username", full_user()), ("ip", ""),
              ("ac_id", CONF["AC_ID"]), ("callback", "cb"), ("_", str(_ts()))]
    url = "%s/cgi-bin/srun_portal?%s" % (CONF["PORTAL"], _urlencode(params))
    try:
        return _jsonp(http_get(url))
    except Exception as exc:
        return {"error": "parse_error", "error_msg": str(exc)}


def is_online():
    """以门户 rad_user_info 为准，门户不可达时再看外网"""
    info = status()
    if info.get("error") == "ok":
        return True
    if info.get("error") == "exception":
        try:
            return http_get(PROBE_URL, timeout=5).strip() == ""
        except Exception:
            return False
    return False


# ---------------- 夜间静默 ----------------
def _to_minutes(text):
    hour, minute = text.strip().split(":")
    return int(hour) * 60 + int(minute)


def night_window():
    return _to_minutes(CONF["NIGHT_START"]), _to_minutes(CONF["NIGHT_END"])


def is_night(now=None):
    current = now or time.localtime()
    cur = current.tm_hour * 60 + current.tm_min
    start, end = night_window()
    if start == end:
        return False
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def window_text():
    start, end = night_window()
    return "%02d:%02d-%02d:%02d" % (start // 60, start % 60, end // 60, end % 60)


# ---------------- 并发锁 ----------------
def lock_acquire(timeout=30):
    if os.name == "nt":
        return True
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(fd, str(os.getpid()).encode())
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(LOCK_FILE) > 120:
                    os.remove(LOCK_FILE)      # 上次异常退出留下的死锁
                    continue
            except OSError:
                pass
            if time.time() >= deadline:
                return False
            time.sleep(2)
        except OSError:
            return True


def lock_release():
    if os.name == "nt":
        return
    try:
        os.remove(LOCK_FILE)
    except OSError:
        pass


# ---------------- 认证流程 ----------------
def log(msg, quiet=False):
    if quiet:
        return
    line = "[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    sys.stdout.write(line)
    sys.stdout.flush()
    if LOG_FILE:
        try:
            if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 64 * 1024:
                os.remove(LOG_FILE)
            with open(LOG_FILE, "a") as fh:
                fh.write(line)
        except OSError:
            pass


def do_login(force=False, quiet=False, log_online=True):
    if not lock_acquire():
        log("另一个认证进程正在运行，跳过本次", quiet)
        return 1
    try:
        return _login_locked(force, quiet, log_online)
    finally:
        lock_release()


def _login_locked(force=False, quiet=False, log_online=True):
    if not force:
        if is_online():
            log("在线，无需认证", quiet or not log_online)
            return 0
        log("掉线，开始认证 (%s)" % full_user(), quiet)
    else:
        log("强制认证 (%s)" % full_user(), quiet)

    for attempt in range(1, RETRY + 1):
        result = login()
        error = str(result.get("error", ""))
        message = str(result.get("suc_msg") or "")
        if "ip_already_online" in message or "ip_already_online" in error:
            log("已在线（无需重复认证）", quiet)
            return 0
        if error == "ok":
            log("认证成功: %s" % (result.get("ploy_msg") or message or "ok"), quiet)
            return 0
        log("认证失败(%d/%d) error=%s error_msg=%s ecode=%s" % (
            attempt, RETRY, error, result.get("error_msg", ""), result.get("ecode", "")), quiet)
        time.sleep(5)
    return 1


def main():
    global CONF
    CONF = load_conf()

    args = sys.argv[1:]
    quiet = "--quiet" in args

    if "--status" in args:
        print(json.dumps(status(), ensure_ascii=False, indent=2))
        return 0
    if "--logout" in args:
        print(json.dumps(logout(), ensure_ascii=False))
        return 0

    loop = None
    if "--loop" in args:
        try:
            loop = int(args[args.index("--loop") + 1])
        except (IndexError, ValueError):
            loop = 60

    if loop:
        log("常驻模式，检查间隔 %ds；夜间 %s 静默不认证" % (loop, window_text()), quiet)
        silent = False
        while True:
            if is_night():
                if not silent:
                    log("进入夜间静默时段（%s），暂停认证" % window_text(), quiet)
                    silent = True
                time.sleep(60)            # 只等时钟，不发请求
                continue
            if silent:
                log("夜间静默结束，恢复检查", quiet)
                silent = False
            try:
                do_login("--force" in args, quiet, log_online=False)
            except Exception as exc:
                log("异常: %r" % (exc,), quiet)
            time.sleep(max(20, loop))

    return do_login("--force" in args, quiet)


if __name__ == "__main__":
    sys.exit(main())
