"""Wording of KP results shared by the PDF report and the file for the visitor's
own AI. It works on the chart as /api/chart returns it, and needs no library."""

from typing import Any, Dict


def ruling_names(rp: Dict[str, Any]) -> str:
    """Rahu or Ketu is a ruling planet only on behalf of others: say of whom."""
    acts = rp.get("node_agents") or {}
    acts = acts if isinstance(acts, dict) else {}
    return ", ".join(n + (f" (for {', '.join(acts[n])})" if acts.get(n) else "")
                     for n in rp.get("ordered") or [])


def nodes_text(d: Dict[str, Any]) -> str:
    how = {"conjunction": "joined to it", "aspect": "aspecting it", "sign": "lord of its sign"}
    return " ".join(
        f"{n} acts for " + ", ".join(f"{x.get('planet')} ({how.get(x.get('by'), x.get('by'))})"
                                     for x in who) + "."
        for n, who in (d.get("nodes_act_for") or {}).items())


def margin(d: Dict[str, Any], house: Any) -> Dict[str, int]:
    m = d.get("time_margins") or {}
    return m.get(house) or m.get(str(house)) or {}


def birth_moment(t) -> str:
    """Date and time of birth; the seconds only when they were given."""
    return t.strftime("%Y-%m-%d %H:%M:%S" if t.second else "%Y-%m-%d %H:%M")


def clock(seconds: int) -> str:
    return "60:00 or more" if seconds >= 3600 else f"{seconds // 60}:{seconds % 60:02d}"


def birth_time_note(d: Dict[str, Any], house: Any) -> str:
    """Said when a verdict hangs on the birth time to within two minutes."""
    m = margin(d, house)
    near = [f"{clock(m[k])} (min:s) {k}" for k in ("earlier", "later") if m and m[k] < 120]
    return (f" The birth time matters here: this sub lord changes if the birth was "
            f"{' or '.join(near)}.") if near else ""


def trigger_text(w: Dict[str, Any], most: int = 8) -> str:
    """The Sun's days and the Moon's hours in one favourable period: the strong
    hours if there are any, else the first few."""
    t = w.get("triggers") or {}

    def span(x):
        return f"{x.get('start_display')} to {x.get('end_display')}"
    moon = t.get("windows") or []
    strong = [x for x in moon if x.get("quality") == "strong"]
    if not moon and not t.get("sun"):
        return ""
    out = ("the Sun is at such a point " + "; ".join(span(x) for x in t["sun"])
           if t.get("sun") else "the Sun is at no such point")
    show = strong[:most] or moon[:most]
    if show:
        total = int(t.get("strong_total" if strong else "total") or len(show))
        out += (". Moon, " + ("strong hours" if strong else "hours")
                + (f" (the first {len(show)} of {total})" if total > len(show) else "") + ": "
                + "; ".join(span(x) for x in show))
    return out + f". Times in {t.get('tz_label') or 'the time zone of the birth place'}."
