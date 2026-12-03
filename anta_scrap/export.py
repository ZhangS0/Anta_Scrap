"""异步导出三步走：trigger → poll → download（仅 CSV）。

HAR 验证：
  POST /api/write/file/{cardId}?typeOp=CSV  body=查询体  → {taskId, status:PROCESSING}
  GET  /api/task/{taskId}                   → {response: {status: PROCESSING|SUCCESS|FAILED, ...}}
  POST /api/export/file/common/{taskId}
       body={downloadFileName, time, fileNameWithTime}  → 二进制流
"""

from __future__ import annotations

import datetime as dt
import sys
import time
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

import httpx

from anta_scrap.client import AntaAPIError, AntaClient
from anta_scrap.models import QueryParams
from anta_scrap.reports.base import BaseReport

EXPORT_CSV = "CSV"

_POLL_INTERVAL = 2.0
_POLL_TIMEOUT = 300.0

_TASK_OK_STATUSES = ("SUCCESS", "SUCCESSFUL", "OK", "DONE", "FINISHED")
_TASK_FAILED_STATUSES = ("FAILED", "ERROR", "FAILURE")

# 下载阶段瞬时错误（5xx「找不到导出文件」、断连、IncompleteRead）对同一 task 重试；
# 仍失败则重新触发一次导出（BI 侧文件偶发没生成，新任务即可）。
# 2026-11 反馈这类错误约 36 次、集中在周一上午的周报高峰；此前下载阶段一错即抛，只能人工重跑。
_DOWNLOAD_ATTEMPTS = 3
_DOWNLOAD_BACKOFF = (2.0, 5.0)
_RETRIGGER_BUDGET = 240.0  # 已耗时超过此值就不再重触发（守住使用端 600s 的客户端超时）


def trigger_export(report: BaseReport, params: QueryParams) -> str:
    """触发 CSV 导出，返回 taskId。"""
    payload = report.build_payload(params)
    client: AntaClient = report.client
    # 注意：trigger 接口要直接拿原始 JSON（不走 _check_ok），因为响应结构是
    #   {result:"ok", response:{taskId, status, fileName, postBody}}
    resp = client.post_json(
        f"/api/write/file/{report.card_id}",
        params={"typeOp": EXPORT_CSV},
        body=payload,
        headers={
            "raw-backend-response": "TRUE",
            "referer": f"https://datav.anta.com/page/{report.page_id}",
        },
    )
    data = resp.json()
    task_id = data.get("taskId") or (data.get("response") or {}).get("taskId")
    if not task_id:
        raise AntaAPIError(f"导出未返回 taskId: {data}")
    return task_id


def _is_transient(err: AntaAPIError) -> bool:
    """5xx 与无状态码的下载错误（传输层断连包装而来）算瞬时；4xx 是确定性失败。"""
    code = getattr(err, "status_code", None)
    return code is None or code >= 500


def poll_task(client: AntaClient, task_id: str, *, interval: float = _POLL_INTERVAL, timeout: float = _POLL_TIMEOUT) -> str:
    """轮询任务直到完成，返回最终 status。

    兼容两种响应：
      - 带 raw-backend-response 头：{result:"ok", response:{status,...}}
      - 不带头：{taskId, status, ...}（status 在顶层）

    轮询中的传输层断连 / HTTP 5xx 不立即失败，歇一个间隔继续问到 deadline（任务本身还在 BI 侧跑）；
    任务 FAILED 由 _check_ok 直接抛出（无 status_code），照常上抛。
    """
    deadline = time.time() + timeout
    last_status = ""
    while time.time() < deadline:
        try:
            data = client.get_json(f"/api/task/{task_id}")
        except httpx.TransportError as e:
            print(f"[anta-scrap] 轮询 {task_id} 传输层错误（继续轮询）: {type(e).__name__}: {e}", file=sys.stderr)
            time.sleep(interval)
            continue
        except AntaAPIError as e:
            if (getattr(e, "status_code", None) or 0) < 500:
                raise
            print(f"[anta-scrap] 轮询 {task_id} 瞬时错误（继续轮询）: {e}", file=sys.stderr)
            time.sleep(interval)
            continue
        # 优先取 response.status，回退到顶层 status
        if isinstance(data, dict):
            inner = data.get("response")
            if isinstance(inner, dict):
                status = inner.get("status", "")
            else:
                status = data.get("status", "")
        else:
            status = ""
        last_status = status
        if status and status != "PROCESSING":
            return status
        time.sleep(interval)
    raise AntaAPIError(f"导出任务 {task_id} 轮询超时（{timeout}s），最后状态: {last_status}")


def trigger_and_poll(report: BaseReport, params: QueryParams, *, attempts: int = 2) -> tuple[str, str]:
    """触发导出并轮询到完成，返回 (task_id, status)。

    BI 导出任务偶发 FAILED（如 cmp_kolon 模板，重发一次即成功，2026-09 实测），
    默认自动重发 1 次——查询幂等。只重试任务级失败；触发阶段的 1004/字段错误
    属确定性失败，由 trigger_export 直接抛出不重试。

    任务接口裸 schema（status 在顶层）的 FAILED 会被 _check_ok 直接抛出而非作为 status 返回，
    这里同样按任务级失败处理，保证两种响应形态都能自动重发。
    """
    client: AntaClient = report.client
    task_id, status = "", ""
    for attempt in range(1, max(attempts, 1) + 1):
        task_id = trigger_export(report, params)
        try:
            status = poll_task(client, task_id)
        except AntaAPIError as e:
            if getattr(e, "status_code", None) is not None or "任务失败" not in str(e):
                raise
            status = "FAILED"
            if attempt >= attempts:
                raise
        if status not in _TASK_FAILED_STATUSES or attempt >= attempts:
            return task_id, status
        print(
            f"[anta-scrap] 导出任务 {status}（task {task_id}），自动重发 {attempt}/{attempts - 1}",
            file=sys.stderr,
        )
    return task_id, status


def download(
    client: AntaClient,
    task_id: str,
    download_file_name: str,
    *,
    time_str: Optional[str] = None,
    file_name_with_time: bool = True,
) -> tuple:
    """触发下载，返回 (bytes, resolved_filename)。

    瞬时错误（5xx、传输层断连）对同一 task 自动重试 _DOWNLOAD_ATTEMPTS 次，退避 2s/5s；
    4xx 等确定性失败直接抛。
    """
    if time_str is None:
        time_str = dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.000+08:00")
    body = {
        "downloadFileName": download_file_name,
        "time": time_str,
        "fileNameWithTime": file_name_with_time,
    }
    last: Optional[BaseException] = None
    for attempt in range(1, _DOWNLOAD_ATTEMPTS + 1):
        try:
            # 注意：此接口返回二进制流，不能用 post_json_ok（它要求 JSON）
            resp = client.post_json(f"/api/export/file/common/{task_id}", body=body)
        except AntaAPIError as e:
            if not _is_transient(e) or attempt == _DOWNLOAD_ATTEMPTS:
                raise
            last = e
        except httpx.TransportError as e:
            if attempt == _DOWNLOAD_ATTEMPTS:
                raise AntaAPIError(
                    f"下载失败（传输层错误，已重试 {attempt} 次）: {type(e).__name__}: {e}"
                ) from e
            last = e
        else:
            if resp.status_code != 200:
                err = AntaAPIError(f"下载失败: {resp.status_code} {resp.text[:200]}")
                err.status_code = resp.status_code
                raise err
            disp = resp.headers.get("content-disposition", "")
            resolved = _parse_filename(disp) or f"{download_file_name}.bin"
            return resp.content, resolved
        backoff = _DOWNLOAD_BACKOFF[min(attempt - 1, len(_DOWNLOAD_BACKOFF) - 1)]
        print(
            f"[anta-scrap] 下载瞬时错误（已失败 {attempt} 次，最多尝试 {_DOWNLOAD_ATTEMPTS} 次），"
            f"{backoff:.0f}s 后重试: {last}",
            file=sys.stderr,
        )
        time.sleep(backoff)
    raise last  # type: ignore[misc]  # 循环必然 return/raise，此行不可达


def fetch_content(
    report: BaseReport,
    params: QueryParams,
    download_file_name: Optional[str] = None,
) -> tuple:
    """触发 → 轮询 → 下载，返回 (文件字节, 文件名)：MCP 与 CLI 共用的导出入口。

    下载阶段瞬时错误先对同一 task 重试（见 download），仍失败且未超预算则重新触发一次导出。
    """
    client: AntaClient = report.client
    name = download_file_name or params.card_name or report.name
    t0 = time.time()
    for round_no in (1, 2):
        task_id, status = trigger_and_poll(report, params)
        # 有些后端用非标准状态名，拿到文件流就算成功；这里只在明确失败时报错
        if status in _TASK_FAILED_STATUSES:
            raise AntaAPIError(f"导出任务失败: status={status}（已自动重试）")
        try:
            return download(client, task_id, name)
        except AntaAPIError as e:
            if not _is_transient(e) or round_no == 2 or time.time() - t0 > _RETRIGGER_BUDGET:
                raise
            print(
                f"[anta-scrap] 下载阶段瞬时失败（{e}），重新触发导出后重试",
                file=sys.stderr,
            )
    raise AntaAPIError("导出失败（不应到达此处）")


def export_csv(
    report: BaseReport,
    params: QueryParams,
    out_dir: Path,
    download_file_name: Optional[str] = None,
) -> Path:
    """完整三步走导出 CSV，落盘到 out_dir，返回写入的文件路径。"""
    content, resolved = fetch_content(report, params, download_file_name)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Windows 文件名不能含 \ / : * ? " < > |，统一替换为 _
    import re
    safe_name = re.sub(r'[\\/:*?"<>|]', "_", resolved).strip()
    out_path = out_dir / safe_name
    out_path.write_bytes(content)
    return out_path


def _parse_filename(disp: str) -> Optional[str]:
    """从 content-disposition 抠 filename*（RFC 5987）或 filename。"""
    if not disp:
        return None
    import re

    m = re.search(r"filename\*\s*=\s*([^;]+)", disp)
    if m:
        raw = m.group(1).strip().strip('"')
        if raw.startswith("UTF-8''") or raw.startswith("utf-8''"):
            return unquote(raw.split("''", 1)[1])
        return unquote(raw)
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', disp)
    if m:
        return unquote(m.group(1))
    return None
