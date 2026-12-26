// The front door used on every customer-facing page. State comes from data-door on a parent element.
const doorSVG = () => {
  const flower = (x, y, r, c) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}"/><circle cx="${x}" cy="${y}" r="${r * .45}" fill="#fff" opacity=".28"/>`;
  let toran = '<path d="M92 47Q180 70 268 47" fill="none" stroke="#2f6b3f" stroke-width="2.5"/>';
  for (let i = 0; i <= 10; i++) {
    const x = 92 + i * 17.6, y = 47 + 11.5 * (1 - ((i - 5) / 5) ** 2);
    toran += i % 2 ? `<path d="M${x} ${y}q-7 13 0 27q7-14 0-27" fill="#3f8a4f"/>` : flower(x, y + 5, 7, '#dd4f1c') + flower(x, y + 17, 5.5, '#ee7a23');
  }
  const panel = (y, h) => `<rect x="117" y="${y}" width="126" height="${h}" rx="3" fill="var(--door-in)"/><path d="M117 ${y + h}V${y}H243" fill="none" stroke="#fff" stroke-opacity=".18" stroke-width="2"/>`;
  const petals = [[110, -14, 0], [140, 20, .25], [165, -18, .5], [190, 14, .1], [215, 24, .4], [245, -20, .65]]
    .map(([x, dx, t], i) => `<ellipse class="petal" style="--dx:${dx}px;animation-delay:${t}s" cx="${x}" cy="62" rx="5" ry="3" fill="${i % 2 ? '#ee7a23' : '#dd4f1c'}"/>`).join('');
  const dots = Array.from({ length: 9 }, (_, i) => `<circle cx="${132 + i * 12}" cy="${273 + (i % 2) * 7}" r="1.7" fill="#fff"/>`).join('');
  return `<svg class="door" viewBox="20 10 320 280" preserveAspectRatio="xMidYMax meet" aria-hidden="true" focusable="false">
<rect x="-900" y="252" width="2200" height="60" fill="var(--ground)"/>
<path d="M92 38H268V252H92Z" fill="var(--frame)"/><path d="M268 38l9 7V252h-9Z" fill="#000" opacity=".14"/>
<rect x="104" y="50" width="152" height="202" fill="#3a2412"/><g class="glow"><rect x="104" y="50" width="152" height="202" fill="#ffd98a"/><path d="M104 252L150 190H256V252Z" fill="#e8a94e"/><circle cx="205" cy="92" r="9" fill="#fff6dc"/><path d="M205 50V84" stroke="#a3631b" stroke-width="2"/></g>
<g class="leaf"><rect x="104" y="50" width="152" height="202" fill="var(--door)"/>${panel(86, 58)}${panel(156, 80)}<circle cx="238" cy="150" r="5.5" fill="#f3c65a"/><circle cx="236.5" cy="148.5" r="2" fill="#fff" opacity=".7"/></g>
<g class="slip"><path d="M156 104l45-4 4 45-45 4Z" fill="#fff"/><path d="M165 116l29-2.600M166 125l29-2.600M167 134l17-1.500" stroke="#8a97a5" stroke-width="3" stroke-linecap="round"/><circle cx="179" cy="103" r="3.500" fill="#b4372a"/></g>
<rect x="80" y="246" width="200" height="16" rx="2" fill="var(--frame)"/><rect x="80" y="257" width="200" height="5" fill="#000" opacity=".12"/><path d="M130 283Q180 264 230 283" fill="none" stroke="#fff" stroke-width="1.500" opacity=".7"/>${dots}
<rect x="286" y="112" width="30" height="24" rx="3" fill="var(--frame)"/><text x="301" y="129" text-anchor="middle" font-size="14" font-weight="700" fill="#12527a" font-family="inherit">12</text>
<g class="box"><path d="M196 208h58v40h-58Z" fill="#c08a52"/><path d="M196 208l9-9h58l-9 9Z" fill="#d9a871"/><path d="M254 208l9-9v40l-9 9Z" fill="#96663a"/><path d="M219 208l9-9h10l-9 9v40h-10Z" fill="#efd9b4"/><rect x="236" y="231" width="13" height="10" fill="#fff"/></g>
<g class="toran">${toran}</g>${petals}</svg>`;
};
for (const e of document.querySelectorAll('[data-draw=door]')) e.innerHTML = doorSVG();
