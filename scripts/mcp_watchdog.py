"""anta-mcp 探活守护（Windows 部署机，start_anta_mcp.bat 控制台形态）。

背景（2026-10/11 反馈日志）：MCP 进程两次应用层挂起——TCP 可达、HTTP 空响应（curl 52 /
RemoteDisconnected）。10-23 18:32 起持续约 62 小时，靠人工重启才恢复；期间十几个定时任务停摆，
submit_feedback 也发不出，维护者毫无实时信号。症状是进程卡死而非退出，所以「端口通」不算存活，
必须看 HTTP 层。

做什么：每 --interval 秒 GET http://127.0.0.1:<port>/health，拿得到任何 HTTP 响应（含 401）
即存活；连续 --fail-threshold 次无响应 → 留现场 → 杀掉占端口的启动链 → 新控制台窗口重启
start_anta_mcp.bat → 等待恢复并记录。进程自己退出（端口没人监听）同样走这条恢复路径。

用法（项目根目录）：
  python scripts/mcp_watchdog.py                     # 常驻
  python scripts/mcp_watchdog.py --once --dry-run    # 探测一次并打印判定，不动作（退出码 0=存活 1=挂起）
  python scripts/mcp_watchdog.py --port 8011 --bat D:\\path\\to\\other.bat

前提：ANTA_MCP_API_KEY 已是用户级持久环境变量——否则守护拉起的新窗口会卡在
「Enter API key」提示上，服务起不来（本脚本启动与重启前都会检查并告警）。
开机自启见 docs/SCHEDULED_REPORTS.md「SOP 4」。
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

DEFAULT_PORT = 8002
DEFAULT_BAT = Path(__file__).resolve().parent.parent / "start_anta_mcp.bat"
STATE_DIR = Path(os.path.expanduser("~")) / ".anta_scrap" / "watchdog"

log = logging.getLogger("mcp_watchdog")


# ---------- 探活 ----------

class Probe:
    def __init__(self, url: str, key: str, timeout: float):
        self.url, self.key, self.timeout = url, key, timeout

    def alive(self) -> tuple[bool, str]:
        """(是否存活, 说明)。任何 HTTP 响应（含 401/5xx）= 存活；连接失败/超时/空响应 = 挂起。"""
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        req = urllib.request.Request(self.url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read(400).decode("utf-8", "replace").strip()
                return True, f"HTTP {resp.status} {body[:200]}"
        except urllib.error.HTTPError as e:
            return True, f"HTTP {e.code}（进程在服务）"
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", None) or e
            return False, f"{type(reason).__name__}: {reason}"


# ---------- 进程定位（仅故障时调用） ----------

def pids_on_port(port: int) -> list[int]:
    """netstat 里监听该端口的 PID（IPv4/IPv6 都算）。"""
    out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, timeout=30).stdout
    pids = []
    for line in out.decode("mbcs", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING":
            if parts[1].endswith(f":{port}") and parts[4].isdigit():
                pids.append(int(parts[4]))
    return sorted(set(pids))


_PS_PROCS = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-CimInstance Win32_Process | ForEach-Object {"
    " '{0}|{1}|{2}|{3}|{4}' -f $_.ProcessId,$_.ParentProcessId,$_.Name,$_.CreationDate,$_.CommandLine }"
)


def process_table() -> dict[int, dict]:
    """全部进程的 {pid: {ppid, name, created, cmdline}}（PowerShell CIM，wmic 在新系统已弃用）。"""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_PROCS],
        capture_output=True, timeout=60,
    ).stdout.decode("mbcs", "replace")
    table = {}
    for line in out.splitlines():
        parts = line.split("|", 4)
        if len(parts) == 5 and parts[0].strip().isdigit():
            pid, ppid = int(parts[0]), int(parts[1].strip() or 0)
            table[pid] = {"pid": pid, "ppid": ppid, "name": parts[2].strip(), "created": parts[3].strip(), "cmdline": parts[4].strip()}
    return table


_LAUNCHER_NAMES = ("anta-mcp.exe", "python.exe", "py.exe", "pythonw.exe")


def launch_root(pid: int, table: dict[int, dict]) -> int:
    """沿父链找到本次启动链的根，用于整树结束。

    实际链路（2026-12-03 实测）：
        cmd.exe（跑 start_anta_mcp.bat）← anta-mcp.exe ← python.exe（venv 转发器）← python.exe（真正监听的进程）
    监听端口的是最内层；只杀它会残留外层启动器与停在 pause 上的 cmd 窗口。只认三类可信的父进程，
    到跑 bat 的 cmd.exe 为止，绝不越过它（再往上是用户的终端或守护脚本自己）：
      - anta-mcp.exe（子进程命令行里带 anta-mcp）
      - 命令行与子进程完全相同的 python.exe（venv 转发器）
      - 命令行里带 .bat 的 cmd.exe（父子关系本身已证明它是启动窗口，不再核对脚本名——
        守护用的重启脚本可能与当初启动的不是同一个）
    找不到可信父链就用监听进程本身。
    """
    root = pid
    cur = table.get(pid)
    seen = {pid}
    while cur and cur["ppid"] in table and cur["ppid"] not in seen:
        parent = table[cur["ppid"]]
        seen.add(parent["pid"])
        pname = parent["name"].lower()
        pcmd = (parent["cmdline"] or "").lower()
        ccmd = (cur["cmdline"] or "").lower()
        trusted = (
            (pname == "anta-mcp.exe" and "anta-mcp" in ccmd)
            or (pname in _LAUNCHER_NAMES and pcmd == ccmd)
            or (pname == "cmd.exe" and ".bat" in pcmd)
        )
        if not trusted:
            break
        root = parent["pid"]
        if pname == "cmd.exe":
            break
        cur = parent
    return root


def describe(pid: int, table: dict[int, dict], depth: int = 4) -> list[str]:
    lines, cur, seen = [], table.get(pid), set()
    while cur and cur["pid"] not in seen and depth > 0:
        seen.add(cur["pid"])
        lines.append(
            f"  pid={cur['pid']} ppid={cur['ppid']} name={cur['name']} created={cur['created']}\n"
            f"    cmdline={cur['cmdline'][:300]}"
        )
        cur, depth = table.get(cur["ppid"]), depth - 1
    return lines


# ---------- 恢复动作 ----------

def save_incident(port: int, failures: list[str], dry_run: bool, state_dir: Path) -> Path:
    """重启前留现场：占端口的进程链 + 探测失败记录，供事后查挂起原因。"""
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / f"incident-{dt.datetime.now():%Y%m%d-%H%M%S}.txt"
    lines = [
        f"anta-mcp 端口 {port} 连续 {len(failures)} 次探测无 HTTP 响应（dry_run={dry_run}）",
        f"时间: {dt.datetime.now():%Y-%m-%d %H:%M:%S}",
        "", "[探测失败记录]", *[f"  {f}" for f in failures], "",
    ]
    try:
        table = process_table()
        for pid in pids_on_port(port):
            root = launch_root(pid, table)
            lines += ["", f"[监听进程 {pid} 及启动链（将结束的根 pid={root}）", *describe(root, table)]
    except Exception as e:  # 留现场失败不能挡住恢复
        lines += ["", f"[进程信息采集失败] {type(e).__name__}: {e}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def restart(port: int, bat: Path, dry_run: bool, key_missing: bool) -> None:
    if not bat.is_file():
        raise FileNotFoundError(f"找不到启动脚本: {bat}")
    if dry_run:
        log.warning("[dry-run] 将结束占端口的进程树并以新窗口重启 %s", bat)
        return
    table = process_table()
    for pid in pids_on_port(port):
        root = launch_root(pid, table)
        log.warning("结束进程树 root pid=%s（监听 pid=%s）", root, pid)
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(root)], capture_output=True, timeout=30)
    for _ in range(15):  # 等端口释放
        if not pids_on_port(port):
            break
        time.sleep(1)
    if key_missing:
        log.error("环境里没有 ANTA_MCP_API_KEY：新窗口会卡在「Enter API key」提示，需人工输入")
    # CREATE_NEW_CONSOLE：与手动双击 bat 一样留一个可见窗口（出错时 pause 能看到报错）
    subprocess.Popen(
        ["cmd.exe", "/c", str(bat)], cwd=str(bat.parent), env=os.environ.copy(),
        creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True,
    )
    log.warning("已以新控制台窗口重启 %s", bat)


def notify(webhook: Optional[str], text: str) -> None:
    """可选：钉钉群机器人 webhook（TEXT 消息）。未配置则跳过；失败只记日志。"""
    if not webhook:
        return
    try:
        data = json.dumps({"msgtype": "text", "text": {"content": f"[anta-mcp 守护] {text}"}}).encode("utf-8")
        req = urllib.request.Request(webhook, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read(200)
    except Exception as e:
        log.warning("webhook 通知失败: %s: %s", type(e).__name__, e)


def wait_recovered(probe: Probe, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        ok, why = probe.alive()
        if ok:
            log.warning("服务已恢复：%s", why)
            return True
        time.sleep(5)
    log.error("重启后 %.0fs 内仍未恢复，下一轮继续判定", timeout)
    return False


# ---------- 主循环 ----------

def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="mcp_watchdog", description="anta-mcp 探活守护：HTTP 层无响应即重启")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--interval", type=float, default=60.0, help="探测间隔秒（默认 60）")
    p.add_argument("--timeout", type=float, default=10.0, help="单次探测超时秒（默认 10）")
    p.add_argument("--fail-threshold", type=int, default=3, help="连续失败几次才动作（默认 3）")
    p.add_argument("--cooldown", type=float, default=300.0, help="两次重启的最小间隔秒（默认 300，防重启风暴）")
    p.add_argument("--recover-timeout", type=float, default=120.0, help="重启后等待恢复秒（默认 120）")
    p.add_argument("--bat", default=str(DEFAULT_BAT), help="重启用的启动脚本（默认项目根 start_anta_mcp.bat）")
    p.add_argument("--state-dir", default=str(STATE_DIR), help="日志与现场文件目录（默认 ~/.anta_scrap/watchdog）")
    p.add_argument("--once", action="store_true", help="只探测一次：退出码 0=存活 1=挂起")
    p.add_argument("--dry-run", action="store_true", help="判定挂起时只留现场并打印将执行的动作，不结束进程、不重启")
    args = p.parse_args(argv)

    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = RotatingFileHandler(state_dir / "watchdog.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    log.addHandler(sh)
    log.setLevel(logging.INFO)

    key = (os.environ.get("ANTA_MCP_API_KEY") or "").strip()
    probe = Probe(f"http://{args.host}:{args.port}/health", key, args.timeout)
    log.info("守护启动：%s interval=%.0fs fail-threshold=%d bat=%s%s", probe.url, args.interval,
             args.fail_threshold, args.bat, " [dry-run]" if args.dry_run else "")
    if not key:
        log.error("环境里没有 ANTA_MCP_API_KEY：探测仍可进行（401 也算存活），但重启后的窗口会卡在输入 key 的提示上")

    if args.once:
        ok, why = probe.alive()
        log.info("存活=%s %s", ok, why)
        if not ok and not pids_on_port(args.port):
            log.info("端口 %d 当前无监听进程（服务未启动）", args.port)
        return 0 if ok else 1

    failures: list[str] = []
    last_restart = 0.0
    while True:
        ok, why = probe.alive()
        if ok:
            if failures:
                log.info("服务恢复（连续失败 %d 次后）：%s", len(failures), why)
            failures = []
        else:
            failures.append(f"{dt.datetime.now():%H:%M:%S} {why}")
            log.warning("探测失败 %d/%d：%s", len(failures), args.fail_threshold, why)
            if len(failures) >= args.fail_threshold:
                if time.time() - last_restart < args.cooldown:
                    log.error("距上次重启不足 %.0fs，本轮不重启", args.cooldown)
                else:
                    incident = save_incident(args.port, failures[-10:], args.dry_run, state_dir)
                    log.warning("已留现场：%s", incident)
                    restart(args.port, Path(args.bat), args.dry_run, not key)
                    notify(os.environ.get("ANTA_WATCHDOG_WEBHOOK"),
                           f"{dt.datetime.now():%m-%d %H:%M} 端口 {args.port} 连续 {len(failures)} 次无响应，"
                           f"{'[dry-run] ' if args.dry_run else ''}已重启。现场：{incident.name}")
                    last_restart = time.time()
                    failures = []
                    if not args.dry_run:
                        wait_recovered(probe, args.recover_timeout)
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
