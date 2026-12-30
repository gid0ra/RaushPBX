"""Contrast of the text a page really shows (WCAG 2: at least 4.5, large text 3).

The frontend's own test checks the colours of the themes in pairs; this one finds text that
stands on a colour nobody thought of, faded text, and text over a picture of a chart.
"""

JS = r"""() => {
  const ctx = Object.assign(document.createElement('canvas'), {width: 1, height: 1})
    .getContext('2d', {willReadFrequently: true});
  const seen = new Map();
  // The browser knows every way to write a colour: let it paint one point.
  const rgba = (colour) => {
    if (!seen.has(colour)) {
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = colour;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      seen.set(colour, [r, g, b, a / 255]);
    }
    return seen.get(colour);
  };
  const over = (top, under) => top.slice(0, 3).map((c, i) => c * top[3] + under[i] * (1 - top[3]));
  const luminance = (rgb) => {
    const [r, g, b] = rgb.map((c) => c / 255)
      .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => {
    const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
  };
  const found = [];
  let checked = 0;
  const check = (el, text, style) => {
    let opacity = 1;
    const fills = [];
    for (let p = el; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      opacity *= Number(s.opacity);
      const fill = rgba(s.backgroundColor);
      if (fill[3]) fills.unshift(fill);
    }
    const back = fills.reduce((under, fill) => over(fill, under), [255, 255, 255]);
    const [r, g, b, a] = rgba(style.color);
    const front = over([r, g, b, a * opacity], back);
    const size = parseFloat(style.fontSize);
    const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
    const value = ratio(front, back);
    checked++;
    if (value < (large ? 3 : 4.5) - 0.01) found.push(`"${text.trim().slice(0, 30)}" ${value.toFixed(2)}`);
  };
  for (const el of document.querySelectorAll('body *')) {
    // WCAG leaves out what cannot be used.
    if (el.closest('[inert], :disabled, script, style') || !el.checkVisibility({visibilityProperty: true})) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 2 || box.height < 2) continue;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data).join('');
    if (own.trim()) check(el, own, getComputedStyle(el));
    if (el.placeholder && !el.value) check(el, el.placeholder, getComputedStyle(el, '::placeholder'));
  }
  return {checked, found: [...new Set(found)].slice(0, 5)};
}"""
