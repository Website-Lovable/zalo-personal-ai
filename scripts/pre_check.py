"""Pre-check 0-token cho Sổ nhịp tim (SESSION_QUEUE.md) — ZALO PERSONAL AI.

Mục đích: chạy bằng cron/Celery beat/webhook, KHÔNG gọi AI/LLM. Chỉ đọc bảng
PENDING trong SESSION_QUEUE.md (tối đa vài chục dòng) và báo có việc mới hay
không. Chỉ khi có ít nhất 1 dòng PENDING khớp bộ lọc, nhịp gọi AI thật
(LLMProvider) mới được kích hoạt ở bước sau (ngoài phạm vi script này).

Không đọc PROGRESS.md/MASTER_ROADMAP.md/archive/ — các file đó là nguồn
sự thật về tiến độ nghiệp vụ, không liên quan tới cơ chế heartbeat này.

Dùng:
    python -m scripts.pre_check                 # liệt kê mọi việc PENDING
    python -m scripts.pre_check --agent zalo_bot # chỉ việc PENDING gửi tới agent/kênh này
    python -m scripts.pre_check --quiet          # chỉ echo exit code (0=có việc, 1=không)

Exit code: 0 nếu có ít nhất 1 việc PENDING khớp bộ lọc, 1 nếu không có gì
(để script gọi ngoài, ví dụ cron, quyết định có gọi AI tiếp hay dừng).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

QUEUE_FILE = Path(__file__).resolve().parent.parent / "SESSION_QUEUE.md"
MAX_ROWS_TO_READ = 60  # chặn đọc file phình to ngoài ý muốn


def _parse_pending_rows(text: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    lines = text.splitlines()[:MAX_ROWS_TO_READ]
    in_table = False
    for line in lines:
        if line.strip().startswith("| ID "):
            in_table = True
            continue
        if in_table and line.strip().startswith("|") and "---" not in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 6:
                continue
            row_id, from_agent, to_agent, task, attachment, status = cells[:6]
            if row_id.startswith("_(") or not row_id:
                continue
            if status.upper() == "PENDING":
                rows.append(
                    {
                        "id": row_id,
                        "from": from_agent,
                        "to": to_agent,
                        "task": task,
                        "attachment": attachment,
                    }
                )
        elif in_table and not line.strip().startswith("|"):
            break
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", default=None, help="Chỉ lọc việc PENDING gửi tới agent/kênh này")
    parser.add_argument("--quiet", action="store_true", help="Không in gì, chỉ trả exit code")
    args = parser.parse_args(argv)

    if not QUEUE_FILE.exists():
        if not args.quiet:
            print(f"[pre_check] Không tìm thấy {QUEUE_FILE}", file=sys.stderr)
        return 1

    text = QUEUE_FILE.read_text(encoding="utf-8")
    rows = _parse_pending_rows(text)
    if args.agent:
        rows = [r for r in rows if r["to"].strip().lower() == args.agent.strip().lower()]

    if not rows:
        if not args.quiet:
            print("[pre_check] Không có việc PENDING. Dừng, không gọi AI/LLM.")
        return 1

    if not args.quiet:
        print(f"[pre_check] Có {len(rows)} việc PENDING:")
        for r in rows:
            print(f"  - {r['id']}: {r['from']} → {r['to']} | {r['task']} ({r['attachment']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
