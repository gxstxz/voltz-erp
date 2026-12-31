"""Resume o relatório do ZAP e reprova se houver risco médio ou alto, ou erro 500 no sistema."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

RISKS = {"0": "informativo", "1": "baixo", "2": "médio", "3": "alto"}

report, log = (Path(name) for name in sys.argv[1:3])
if not report.exists():
    sys.exit("::error::O ZAP não gerou o relatório.")

requests = re.findall(r'"([A-Z]+) (\S+) HTTP/[\d.]+" (\d{3})', log.read_text(errors="replace"))
statuses = Counter(status for _, _, status in requests)
inside = {url.split("?")[0] for _, url, status in requests if status == "200"}
summary = ", ".join(f"{status}: {count}" for status, count in sorted(statuses.items()))
print(f"::notice::{len(requests)} acessos, {len(inside)} endereços abertos. Respostas: {summary}")
failed = False
if len(inside) < 40:
    print("::error::O ataque alcançou poucas páginas: o acesso pode ter falhado.")
    failed = True

alerts = [alert for site in json.loads(report.read_text())["site"] for alert in site["alerts"]]
for alert in sorted(alerts, key=lambda item: item["riskcode"], reverse=True):
    serious = alert["riskcode"] in {"2", "3"}
    failed |= serious
    example = alert["instances"][0] if alert["instances"] else {}
    print(
        f"::{'error' if serious else 'notice'}::Risco {RISKS[alert['riskcode']]}: {alert['name']} "
        f"({alert['count']}x) {example.get('method', '')} {example.get('uri', '')} "
        f"{example.get('param', '')} {example.get('evidence', '')[:80]}"
    )

errors = Counter(
    f"{method} {url.split('?')[0]}" for method, url, status in requests if status.startswith("5")
)
for address, count in errors.most_common(8):
    print(f"::error::Erro interno {count}x em {address}")
    failed = True
sys.exit(failed)
