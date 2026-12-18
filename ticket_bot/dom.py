"""Matn bo'yicha element topish yordamchilari.

Sayt sinflari (class) noma'lum bo'lgani uchun kartochkalarni "matnni o'z ichiga olgan eng kichik
ko'rinadigan element" sifatida topamiz va unga data-atribut qo'yib, keyin oddiy Playwright locator
orqali ishlaymiz. Koordinata bilan bosish ishlatilmaydi.
"""
from __future__ import annotations

from playwright.sync_api import Locator, Page

_MARK_MINIMAL_JS = r"""
([pat, must, attr, useContent]) => {
  const re = new RegExp(pat, 'i');
  const re2 = must ? new RegExp(must, 'i') : null;
  document.querySelectorAll('[' + attr + ']').forEach(e => e.removeAttribute(attr));
  const hits = [];
  for (const e of document.body.querySelectorAll('*')) {
    if (['SCRIPT', 'STYLE', 'NOSCRIPT', 'HEAD'].includes(e.tagName)) continue;
    // textContent yashirin yorliqlarni ham ko'radi (masalan, kichik ekranda yashirilgan "Ketish")
    const t = useContent ? (e.textContent || '').replace(/\s+/g, ' ') : e.innerText;
    if (!t || !re.test(t)) continue;
    if (re2 && !re2.test(t)) continue;
    const r = e.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    hits.push(e);
  }
  const minimal = hits.filter(e => !hits.some(o => o !== e && e.contains(o)));
  minimal.forEach((e, i) => e.setAttribute(attr, String(i)));
  return minimal.map(e => e.innerText);
}
"""


def mark_minimal(page: Page, pattern: str, must: str | None = None, attr: str = "data-tb",
                 use_content: bool = False) -> list[tuple[Locator, str]]:
    """pattern (va must) matnini o'z ichiga olgan eng kichik elementlar: [(locator, innerText)]."""
    texts = page.evaluate(_MARK_MINIMAL_JS, [pattern, must, attr, use_content])
    return [(page.locator(f"[{attr}='{i}']"), t) for i, t in enumerate(texts)]


# Joylar xaritasi: matni faqat raqam (1..60) bo'lgan elementlar; bo'sh/band holatini
# class/disabled/cursor bo'yicha, bo'lmasa rang bo'yicha (ko'k = bo'sh, kulrang = band) aniqlaymiz.
_SCAN_SEATS_JS = r"""
([attr, exclude]) => {
  document.querySelectorAll('[' + attr + ']').forEach(e => e.removeAttribute(attr));
  const BUSY = /(busy|occupied|reserved|sold|disabled|unavailable|booked|taken|inactive|zanyat|band\b)/i;
  const FREE = /(\bfree|available|vacant|svobod|bosh\b|empty)/i;
  const rgb = c => {
    const m = c && c.match(/rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/);
    if (!m) return null;
    if (m[4] !== undefined && parseFloat(m[4]) < 0.15) return null;
    return [+m[1], +m[2], +m[3]];
  };
  const isBlue = c => c && c[2] > 110 && c[2] > c[0] + 40 && c[2] >= c[1] - 10;
  const isGrey = c => c && Math.max(...c) - Math.min(...c) < 25 && Math.max(...c) < 245;
  const colorsOf = el => {
    const st = getComputedStyle(el);
    const out = [st.backgroundColor, st.fill, st.borderTopColor];
    for (const s of el.querySelectorAll(':scope > rect, :scope > path, :scope > circle')) {
      out.push(getComputedStyle(s).fill);
    }
    return out.map(rgb).filter(Boolean);
  };
  const excl = exclude ? new RegExp(exclude, 'i') : null;
  const seats = [];
  for (const e of document.body.querySelectorAll('*')) {
    const own = Array.from(e.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
    if (!/^\d{1,2}$/.test(own)) continue;
    const num = parseInt(own, 10);
    if (num < 1 || num > 60) continue;
    const r = e.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (e.closest('[data-tb-car], button')) continue;
    // Vagon kartalari ("09 vagon 7 joy"), narx va h.k. ichidagi raqamlarni chiqarib tashlash
    const ctx = (e.parentElement && e.parentElement.innerText) || '';
    if (excl && excl.test(ctx)) continue;

    let free = null, why = '';
    // 1-o'tish: klass/disabled (masalan <g class="free|busy"><text>6</text></g>) — eng ishonchli
    let el = e;
    for (let k = 0; k < 4 && el && el !== document.body; k++, el = el.parentElement) {
      const cls = String(el.getAttribute('class') || '');
      if (el.hasAttribute('disabled') || el.getAttribute('aria-disabled') === 'true') { free = false; why = 'disabled'; break; }
      if (BUSY.test(cls)) { free = false; why = 'class:' + cls; break; }
      if (FREE.test(cls)) { free = true; why = 'class:' + cls; break; }
    }
    // 2-o'tish: cursor va rang (ko'k = bo'sh, kulrang = band)
    if (free === null) {
      el = e;
      for (let k = 0; k < 4 && el && el !== document.body; k++, el = el.parentElement) {
        if (getComputedStyle(el).cursor === 'not-allowed') { free = false; why = 'cursor'; break; }
        const cols = colorsOf(el);
        if (cols.some(isBlue)) { free = true; why = 'color:blue'; break; }
        if (cols.some(isGrey)) { free = false; why = 'color:grey'; break; }
      }
    }
    seats.push({ el, num, free, why });
  }
  seats.forEach((s, i) => s.el.setAttribute(attr, String(i)));
  return seats.map((s, i) => ({ idx: i, num: s.num, free: s.free, why: s.why }));
}
"""


def scan_seats(page: Page, attr: str = "data-tb-seat") -> list[dict]:
    """[{idx, num, free, why, locator}] — free: True/False/None (aniqlanmadi)."""
    seats = page.evaluate(_SCAN_SEATS_JS, [attr, r"vagon|joy\b|so.?m|ta joy"])
    for s in seats:
        s["locator"] = page.locator(f"[{attr}='{s['idx']}']")
    return seats


def body_text(page: Page) -> str:
    try:
        return page.locator("body").inner_text(timeout=5_000)
    except Exception:
        return ""
