"""Exact calculations for the reply prompt (anh Sơn, 07/12/2026: "giỏi tính toán, phân tích").

Language models are bad at arithmetic. Before the model answers, this module reads the
contact's latest messages, finds what they want computed (a sum, a bill split, a percentage,
interest, a loan instalment, days until a date...), computes it exactly with ``Decimal`` /
``datetime`` and hands the results to the prompt as a "Calculations" section. The model only
explains them; it never does the maths itself.

Everything here is pure (no database) so it is easy to test. Nothing is guessed: a message
without a clear calculation produces no result.
"""

from __future__ import annotations

import ast
import operator
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, getcontext

from . import safety

getcontext().prec = 40

MAX_RESULTS = 6
_MAX_VALUE = Decimal(10) ** 15  # beyond a million billion it is not a chat calculation

# --- numbers -------------------------------------------------------------------------------

_UNITS = {
    "ty": Decimal(10) ** 9,
    "ti": Decimal(10) ** 9,
    "trieu": Decimal(10) ** 6,
    "tr": Decimal(10) ** 6,
    "cu": Decimal(10) ** 6,
    "nghin": Decimal(1000),
    "ngan": Decimal(1000),
    "k": Decimal(1000),
}
_CURRENCY = ("vnd", "dong", "d")
_UNIT_RE = r"(?:ty|ti|trieu|tr|cu|nghin|ngan|k)"
_NUM_RE = r"\d+(?:[.,]\d+)*"
# "1tr2", "2 tỷ 3", "1k5", "500k", "1.200.000đ", "1,5 triệu", "300 nghìn đồng"
_AMOUNT = re.compile(
    rf"(?<![\w.,])(?P<num>{_NUM_RE})\s*(?:(?P<unit>{_UNIT_RE})(?:\s?(?P<tail>\d{{1,3}})(?![\d%]|[.,]\d))?"
    rf"(?![a-z]))?\s*(?P<cur>(?:vnd|dong|d)(?![a-z]))?"
)


def parse_number(text: str) -> Decimal | None:
    """'1.200.000' -> 1200000, '1,5' -> 1.5, '2.5' -> 2.5, '1,200' -> 1200."""
    text = text.strip()
    if not text:
        return None
    seps = re.findall(r"[.,]", text)
    if not seps:
        return Decimal(text)
    groups = re.split(r"[.,]", text)
    if len(seps) > 1 and len(set(seps)) == 1:
        if all(len(g) == 3 for g in groups[1:]):
            return Decimal("".join(groups))  # 1.200.000
        return None
    if len(set(seps)) == 2:  # 1.234,5 or 1,234.5: the last separator is the decimal one
        dec = text[max(text.rfind("."), text.rfind(","))]
        thou = "," if dec == "." else "."
        return _safe_decimal(text.replace(thou, "").replace(dec, "."))
    # one separator: 3 digits after it = thousands (1.200), otherwise a decimal (1,5 / 2.75)
    head, tail = groups
    if len(tail) == 3 and head != "0":
        return Decimal(head + tail)
    return _safe_decimal(f"{head}.{tail}")


def _safe_decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class Amount:
    value: Decimal
    money: bool  # had a money unit (k, triệu, tỷ, đ...)
    start: int
    end: int
    text: str


def amounts(text: str) -> list[Amount]:
    """Numbers in ``text`` with Vietnamese money shorthand resolved, in order."""
    folded = safety.fold(text or "")
    found: list[Amount] = []
    for m in _AMOUNT.finditer(folded):
        if re.match(r"[/:\-]\d", folded[m.end("num") : m.end("num") + 2]) and not m.group("unit"):
            continue  # a date (25/12), time (10:30) or range (2-3) piece
        if m.start() and folded[m.start() - 1] in "/:":
            continue
        value = parse_number(m.group("num"))
        if value is None:
            continue
        digits = re.sub(r"\D", "", m.group("num"))
        if len(digits) >= 9 and not m.group("unit"):
            continue  # phone / account number, not a quantity
        unit = m.group("unit")
        money = bool(unit or m.group("cur"))
        if unit:
            scale = _UNITS[unit]
            value *= scale
            tail = m.group("tail")
            if tail:
                value += Decimal(tail) / (Decimal(10) ** len(tail)) * scale
        found.append(Amount(value, money, m.start(), m.end(), m.group(0).strip()))
    return _merge_compound(folded, found)


def _merge_compound(folded: str, found: list[Amount]) -> list[Amount]:
    """'1 triệu 200 nghìn' is one amount, not two."""
    merged: list[Amount] = []
    for a in found:
        if (
            merged
            and merged[-1].money
            and a.money
            and folded[merged[-1].end : a.start].strip() == ""
            and a.value < _unit_of(merged[-1].text)
        ):
            prev = merged.pop()
            a = Amount(prev.value + a.value, True, prev.start, a.end, f"{prev.text} {a.text}")
        merged.append(a)
    return merged


def _unit_of(text: str) -> Decimal:
    m = re.search(_UNIT_RE, text)
    return _UNITS[m.group(0)] if m else Decimal(1)


# --- formatting ----------------------------------------------------------------------------


def _group(n: Decimal) -> str:
    sign = "-" if n < 0 else ""
    return sign + f"{abs(int(n)):,}".replace(",", ".")


def fmt_number(n: Decimal, places: int = 2) -> str:
    """Vietnamese style: 1.234.567,89 (dot thousands, comma decimals, no trailing zeros)."""
    q = n.quantize(Decimal(1) / (Decimal(10) ** places), rounding=ROUND_HALF_UP)
    whole = (
        q.to_integral_value(rounding="ROUND_DOWN")
        if q >= 0
        else -(-q).to_integral_value(rounding="ROUND_DOWN")
    )
    frac = abs(q - whole)
    out = _group(whole) if whole or q >= 0 else "-0"
    if frac:
        out += "," + f"{frac:f}"[2:].rstrip("0")
    return out


def fmt_money(n: Decimal) -> str:
    """'1.200.000đ (1,2 triệu)'; rounded to the đồng, marked ≈ when rounding changed it."""
    exact = n.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    approx = "≈ " if exact != n else ""
    out = f"{approx}{_group(exact)}đ"
    a = abs(exact)
    for scale, word in ((Decimal(10) ** 9, "tỷ"), (Decimal(10) ** 6, "triệu")):
        if a >= scale:
            short = fmt_number(exact / scale, 3)
            if (exact / scale) != (exact / scale).quantize(Decimal("0.001")):
                short = "≈ " + short
            return f"{out} ({short} {word})"
    if a >= 1000 and exact % 1000 == 0:
        return f"{out} ({_group(exact / 1000)}k)"
    return out


def _fmt(n: Decimal, money: bool) -> str:
    return fmt_money(n) if money else fmt_number(n)


# --- arithmetic ----------------------------------------------------------------------------

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def evaluate(expr: str) -> Decimal:
    """Safely evaluate + - * / and parentheses over Decimal numbers. Raises ValueError."""
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(expr) from exc

    def ev(node) -> Decimal:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ValueError("division by zero")
            result = _OPS[type(node.op)](left, right)
            if abs(result) > _MAX_VALUE:
                raise ValueError("too large")
            return result
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -ev(node.operand)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return Decimal(node.value)
        raise ValueError(expr)

    return ev(tree)


_WORD_OPS = (
    (r"\s+(?:cong|cong voi|cong them)\s+", " + "),
    (r"\s+(?:tru|tru di)\s+", " - "),
    (r"\s+(?:nhan|nhan voi|nhan cho)\s+", " * "),
    (r"\s+(?:chia|chia cho)\s+", " / "),
)
_CALC_CUE = re.compile(
    r"=|\?|\b(?:tinh|bang|bao nhieu|bn|la may|may|tong|het|cong|tru|nhan|chia)\b"
)
_TOKEN = re.compile(
    rf"\d+(?:[.,]\d+)*\s*(?:{_UNIT_RE}(?:\s?\d{{1,3}}(?![\d%]|[.,]\d))?)?"
    r"(?:\s*(?:vnd|dong|d)\b)?"
)


def _arithmetic(folded: str) -> list[str]:
    if not _CALC_CUE.search(folded):
        return []
    text = folded
    for pattern, sym in _WORD_OPS:
        text = re.sub(pattern, sym, text)
    text = re.sub(r"(?<=\d)\s*[x×]\s*(?=\d)", " * ", text)
    text = re.sub(r"(?<=[\dk])\s+x\s+(?=\d)", " * ", text)
    text = text.replace("÷", "/").replace("×", "*")
    text = re.sub(r"\b\d{1,2}:\d{2}\b", " ", text)  # clock times
    text = re.sub(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b", " ", text)  # dates
    text = re.sub(r"(?<=[\dk])\s*:\s*(?=\d)", " / ", text)
    text = re.sub(r"(?<=\d)-(?=\d)", " ~ ", text)  # "2-3 ngày" is a range, not a minus
    term = rf"\(?\s*{_TOKEN.pattern}\s*\)?"
    expr_re = re.compile(rf"{term}(?:\s*[+\-*/]\s*{term})+")
    out = []
    for m in expr_re.finditer(text):
        raw = m.group(0)
        if raw.count("(") != raw.count(")"):
            continue
        money = False
        pieces = []
        pos = 0
        ok = True
        for t in _TOKEN.finditer(raw):
            parsed = amounts(t.group(0))
            if len(parsed) != 1:
                ok = False
                break
            money = money or parsed[0].money
            pieces.append(raw[pos : t.start()])
            pieces.append(f"'{parsed[0].value}'")
            pos = t.end()
        if not ok:
            continue
        pieces.append(raw[pos:])
        expr = "".join(pieces)
        if not re.fullmatch(r"[\s'\d.()+\-*/]+", expr):
            continue
        try:
            value = evaluate(expr.replace("'", '"'))
        except (ValueError, InvalidOperation, ZeroDivisionError):
            continue
        shown = re.sub(r"\s+", " ", raw.strip())
        out.append(f"{shown} = {_fmt(value, money)}")
    return out


# --- splitting a bill ----------------------------------------------------------------------

_PEOPLE = r"(?:nguoi|ban|dua|phan|nhom|anh em|ae|thang|ky|lan|dot)"
_PEOPLE_VI = {
    "nguoi": "người",
    "ban": "bạn",
    "dua": "đứa",
    "phan": "phần",
    "nhom": "nhóm",
    "anh em": "người",
    "ae": "người",
    "thang": "tháng",
    "ky": "kỳ",
    "lan": "lần",
    "dot": "đợt",
}


def _split(folded: str) -> list[str]:
    if not re.search(r"\b(?:chia|moi nguoi|moi dua|moi ban|moi phan|gop|share|cua moi)\b", folded):
        return []
    m = re.search(rf"\b(\d{{1,3}})\s*{_PEOPLE}\b", folded)
    if not m:
        return []
    count = int(m.group(1))
    money = [a for a in amounts(folded) if a.money and not (a.start <= m.start() < a.end)]
    if count < 2 or not money:
        return []
    total = money[0] if len(money) == 1 else None
    if total is None:
        return []
    per = total.value / count
    unit = _PEOPLE_VI.get(re.search(_PEOPLE, m.group(0)).group(0), "phần")
    return [f"{fmt_money(total.value)} chia {count} {unit} = {fmt_money(per)} mỗi {unit}"]


# --- percentages ---------------------------------------------------------------------------

_PCT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|phan tram)")


def _percent(folded: str) -> list[str]:
    pcts = [parse_number(m.group(1)) for m in _PCT.finditer(folded)]
    pcts = [p for p in pcts if p is not None]
    spans = [m.span() for m in _PCT.finditer(folded)]
    nums = [
        a
        for a in amounts(folded)
        if not any(s <= a.start < e for s, e in spans) and not re.search(r"\blai\b", folded)
    ]
    money = [a for a in nums if a.money] or nums
    out: list[str] = []
    if len(pcts) == 1 and len(money) == 1:
        p, base = pcts[0], money[0]
        part = base.value * p / 100
        is_money = base.money
        out.append(f"{fmt_number(p)}% của {_fmt(base.value, is_money)} = {_fmt(part, is_money)}")
        down = re.search(r"\b(?:giam|sale|off|chiet khau|bot|khuyen mai|km)\b", folded)
        up = re.search(r"\b(?:tang|them|vat|thue|phi|cong)\b", folded)
        if down or not up:
            after = _fmt(base.value - part, is_money)
            out.append(f"{_fmt(base.value, is_money)} giảm {fmt_number(p)}% = {after}")
        if up or not down:
            after = _fmt(base.value + part, is_money)
            out.append(f"{_fmt(base.value, is_money)} tăng {fmt_number(p)}% = {after}")
    elif not pcts and len(money) == 2 and re.search(r"%|phan tram", folded):
        a, b = money[0].value, money[1].value
        if a:
            change = (b - a) / a * 100
            word = "tăng" if change >= 0 else "giảm"
            out.append(
                f"Từ {_fmt(a, money[0].money)} lên/xuống {_fmt(b, money[1].money)}: {word} "
                f"{fmt_number(abs(change))}% (chênh {_fmt(abs(b - a), money[0].money)})"
            )
            out.append(
                f"{_fmt(a, money[0].money)} bằng {fmt_number(a / b * 100)}% của "
                f"{_fmt(b, money[1].money)}"
                if b
                else ""
            )
    return [o for o in out if o]


# --- averages ------------------------------------------------------------------------------


def _average(folded: str) -> list[str]:
    if not re.search(r"\btrung binh\b|\btb\b|\bbinh quan\b", folded):
        return []
    nums = [a for a in amounts(folded) if not re.match(r"\s*%", folded[a.end : a.end + 2])]
    if len(nums) < 2:
        return []
    money = all(a.money for a in nums)
    total = sum((a.value for a in nums), Decimal(0))
    shown = " + ".join(fmt_number(a.value) for a in nums)
    return [f"Trung bình ({shown}) : {len(nums)} = {_fmt(total / len(nums), money)}"]


# --- interest and instalments --------------------------------------------------------------

_RATE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%\s*(?:/|mot|moi|1|trong)?\s*(nam|thang)?")
_TERM = re.compile(r"(\d+(?:[.,]\d+)?)\s*(nam|thang)\b(?!\s*%)")


def _interest(folded: str) -> list[str]:
    if not re.search(r"\blai\b|lai suat|tra gop|gop moi thang", folded):
        return []
    rate_m = _RATE.search(folded)
    if not rate_m:
        return []
    rate = parse_number(rate_m.group(1))
    rate_unit = rate_m.group(2) or "nam"
    rest = folded[: rate_m.start()] + " " * (rate_m.end() - rate_m.start()) + folded[rate_m.end() :]
    term_m = next((m for m in _TERM.finditer(rest) if not rest[m.end() : m.end() + 1] == "%"), None)
    principal = next((a for a in amounts(rest) if a.money), None)
    if rate is None or principal is None or term_m is None:
        return []
    term = parse_number(term_m.group(1))
    if term is None or term <= 0:
        return []
    months = term * 12 if term_m.group(2) == "nam" else term
    monthly = rate / 100 / 12 if rate_unit == "nam" else rate / 100
    p = principal.value
    simple = p * monthly * months
    term_txt = f"{fmt_number(term)} {'năm' if term_m.group(2) == 'nam' else 'tháng'}"
    rate_txt = f"{fmt_number(rate)}%/{'năm' if rate_unit == 'nam' else 'tháng'}"
    out = [
        f"Lãi đơn: {fmt_money(p)} × {rate_txt} × {term_txt} = tiền lãi {fmt_money(simple)}, "
        f"cả gốc lẫn lãi {fmt_money(p + simple)}"
    ]
    if months == months.to_integral_value() and months <= 600:
        n = int(months)
        compound = p * (1 + monthly) ** n
        out.append(
            f"Lãi kép nhập gốc hằng tháng: sau {term_txt} được {fmt_money(compound)} "
            f"(lãi {fmt_money(compound - p)})"
        )
        if re.search(r"tra gop|gop moi thang|moi thang tra|tra moi thang|vay", folded) and monthly:
            payment = p * monthly / (1 - (1 + monthly) ** -n)
            out.append(
                f"Trả góp đều (dư nợ giảm dần, gốc + lãi bằng nhau mỗi tháng): {fmt_money(payment)}"
                f"/tháng trong {n} tháng, tổng lãi {fmt_money(payment * n - p)}"
            )
    return out


# --- per-period comparison -----------------------------------------------------------------

_PERIOD = re.compile(
    rf"({_NUM_RE}\s*{_UNIT_RE}?(?:\s?\d{{1,3}})?\s*(?:vnd|dong|d)?)\s*/\s*(ngay|tuan|thang|nam)\b"
)
_PER_MONTH = {
    "ngay": Decimal(365) / 12,
    "tuan": Decimal(52) / 12,
    "thang": Decimal(1),
    "nam": Decimal(1) / 12,
}


def _periods(folded: str) -> list[str]:
    found = []
    for m in _PERIOD.finditer(folded):
        parsed = amounts(m.group(1))
        if len(parsed) == 1 and parsed[0].money:
            found.append((parsed[0].value, m.group(2)))
    if len({unit for _, unit in found}) < 2:
        return []
    names = {"ngay": "ngày", "tuan": "tuần", "thang": "tháng", "nam": "năm"}
    return [
        f"{fmt_money(v)}/{names[u]} = {fmt_money(v * _PER_MONTH[u])}/tháng = "
        f"{fmt_money(v * _PER_MONTH[u] * 12)}/năm"
        for v, u in found
    ]


# --- dates ---------------------------------------------------------------------------------

WEEKDAYS = ("Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật")
# Lunar New Year (Tết Nguyên đán), first day, in Vietnam.
TET = {
    2026: date(2026, 2, 17),
    2027: date(2027, 2, 6),
    2028: date(2028, 1, 26),
    2029: date(2029, 2, 13),
    2030: date(2030, 2, 3),
}
_DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b")
_SHIFT = re.compile(r"\b(\d{1,3})\s*(ngay|tuan|thang)\s*(?:nua|sau|toi)\b")


def weekday(d: date) -> str:
    return WEEKDAYS[d.weekday()]


def fmt_date(d: date) -> str:
    return f"{weekday(d)}, {d.day:02d}/{d.month:02d}/{d.year}"


def _named_dates(folded: str, today: date) -> list[tuple[str, date]]:
    named = []
    if re.search(r"\btet\b(?! duong)", folded) and "tet duong" not in folded:
        tet = next((d for y, d in sorted(TET.items()) if d >= today), None)
        if tet:
            named.append(("Tết Nguyên đán (mùng 1)", tet))
    if re.search(r"\b(?:noel|giang sinh)\b", folded):
        d = date(today.year, 12, 25)
        named.append(("Giáng sinh", d if d >= today else date(today.year + 1, 12, 25)))
    if re.search(r"\b(?:tet duong|nam moi duong lich)\b", folded):
        named.append(("Tết Dương lịch", date(today.year + 1, 1, 1)))
    return named


def _parse_date(m: re.Match, today: date) -> date | None:
    day, month = int(m.group(1)), int(m.group(2))
    year = m.group(3)
    try:
        if year:
            y = int(year)
            return date(y + 2000 if y < 100 else y, month, day)
        d = date(today.year, month, day)
        return d if d >= today - timedelta(days=60) else date(today.year + 1, month, day)
    except ValueError:
        return None


def _dates(folded: str, today: date) -> list[str]:
    out: list[str] = []
    dated = [(m.group(0), d) for m in _DATE.finditer(folded) if (d := _parse_date(m, today))]
    named = _named_dates(folded, today)
    asks_days = re.search(r"bao nhieu ngay|may ngay|bao lau|con .*ngay|dem nguoc", folded)
    asks_weekday = re.search(r"thu may|thu gi|ngay may|ngay nao|la ngay|ngay bao nhieu", folded)
    if len(dated) >= 2 and re.search(r"\btu\b|\bden\b|\btoi\b|->|–", folded):
        (_, a), (_, b) = dated[0], dated[1]
        out.append(
            f"Từ {fmt_date(a)} đến {fmt_date(b)}: {abs((b - a).days)} ngày "
            f"(tính cả hai đầu là {abs((b - a).days) + 1} ngày)"
        )
    else:
        for label, d in [(t, d) for t, d in dated] + named:
            if asks_days or named:
                delta = (d - today).days
                when = f"còn {delta} ngày" if delta >= 0 else f"đã qua {-delta} ngày"
                out.append(f"Hôm nay {fmt_date(today)}; {label} là {fmt_date(d)}: {when}")
            elif asks_weekday:
                out.append(f"{label} là {fmt_date(d)}")
    for m in _SHIFT.finditer(folded):
        n, unit = int(m.group(1)), m.group(2)
        if unit == "thang":
            month = today.month - 1 + n
            year = today.year + month // 12
            month = month % 12 + 1
            day = min(today.day, _days_in_month(year, month))
            target = date(year, month, day)
            label = f"{n} tháng nữa"
        else:
            target = today + timedelta(days=n * (7 if unit == "tuan" else 1))
            label = f"{n} {'tuần' if unit == 'tuan' else 'ngày'} nữa"
        out.append(f"{label} (tính từ hôm nay {fmt_date(today)}) là {fmt_date(target)}")
    return out


def _days_in_month(year: int, month: int) -> int:
    nxt = date(year + month // 12, month % 12 + 1, 1)
    return (nxt - timedelta(days=1)).day


# --- entry point ---------------------------------------------------------------------------


def find(texts: list[str], today: date) -> list[str]:
    """Exact results for what the contact's latest messages ask to compute (may be empty)."""
    results: list[str] = []
    for text in texts:
        folded = safety.fold(safety.mask_sensitive(text or ""))
        if not re.search(r"\d", folded) and not _named_dates(folded, today):
            continue
        split = _split(folded)
        parts = split + _interest(folded)
        if not parts:
            parts += _percent(folded)
        if not split:
            parts += _arithmetic(folded)
        parts += _average(folded) + _periods(folded) + _dates(folded, today)
        for p in parts:
            if p not in results:
                results.append(p)
    return results[:MAX_RESULTS]


def money_values(text: str) -> set[Decimal]:
    """Every money amount in ``text`` as a number, whatever way it was written."""
    values = {a.value for a in amounts(text) if a.money}
    # "300.000đ (300k)" and "≈ 333.333đ" lines from find(): plain grouped numbers too
    for m in re.finditer(r"\d{1,3}(?:\.\d{3})+", text or ""):
        values.add(Decimal(m.group(0).replace(".", "")))
    return values
