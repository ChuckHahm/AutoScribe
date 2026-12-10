// Clinical-insight panel (user page). Advisory only: reads the grid, never writes to it or to the Epic plan.
// Re-runs when the reviewer edits a value or the optional clinical GA. Values go to the local server only.
(() => {
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  let timer = null, seq = 0;
  const gather = () => {
    const values = {}, flagged = [];
    document.querySelectorAll('input.v').forEach(i => values[i.dataset.k] = i.value === '' ? null : Number(i.value));
    document.querySelectorAll('#grid tbody tr.error, #grid tbody tr.warn').forEach(tr => flagged.push(tr.querySelector('td.l').textContent));
    return { values, flagged, context: { clinical_ga_w: $('cgw').value, clinical_ga_d: $('cgd').value } };
  };
  const list = (a, cls) => a.length ? `<ul>${a.map(x => `<li${cls ? ` class="${cls(x)}"` : ''}>${esc(x.text ?? x)}</li>`).join('')}</ul>` : '';
  const finding = f => `<div class="fnd ${f.level}"><h3>${esc(f.title)}</h3><div>${esc(f.summary)}</div>
    ${f.caveat ? `<div class="cav">${esc(f.caveat)}</div>` : ''}
    ${f.evidence.length ? `<div class="msg">From this page: ${f.evidence.map(esc).join('; ')}</div>` : ''}
    <details open><summary>Criteria</summary>${list(f.criteria, c => 'cr ' + c.state)}</details>
    ${f.differential.length ? `<details><summary>Differential to keep in mind</summary>${list(f.differential)}</details>` : ''}
    <details open><summary>Suggested next steps</summary>${list(f.steps)}</details>
    <details><summary>Supporting literature</summary><ul>${f.refs.map(r => `<li>${esc(r.cite)} <span class="msg">${esc(r.claim)}</span>
      ${r.verified ? '' : '<span class="pill">unverified</span>'} <a href="${r.url}" target="_blank" rel="noreferrer noopener">PubMed search</a></li>`).join('')}</ul></details></div>`;
  function render(o) {
    const n = o.findings.length;
    $('insLimits').textContent = o.limits;
    $('insBody').className = '';
    $('insBody').innerHTML =
      (n ? `<b>${n} consideration${n > 1 ? 's' : ''} for your review</b>` : '<b>No biometry-based considerations.</b> This does not exclude an anomaly.') +
      o.findings.map(finding).join('') +
      `<h3 class="grp">What was checked</h3><div class="chk">${o.checks.map(c => `<span class="pill ${c.status}" title="${esc(c.why)}">${esc(c.label)}: ${c.status}${c.why ? ' (' + esc(c.why) + ')' : ''}</span>`).join('')}</div>` +
      (o.missing.length ? `<div class="msg">Would sharpen this: ${o.missing.map(esc).join('; ')}.</div>` : '') +
      `<h3 class="grp">Numbers behind it</h3><div class="mets">${o.metrics.map(m => `<div>${esc(m.label)}<b>${esc(m.value)}</b><span class="msg">${esc(m.note)}</span></div>`).join('')}</div>` +
      `<details><summary class="msg">Not on this page: standard second-trimester elements to consider</summary>${list(o.not_on_page)}</details>` +
      (o.refs_unverified ? '<div class="msg" style="margin-top:8px">References are marked unverified until a clinician has checked each citation.</div>' : '');
  }
  window.refreshInsight = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++seq;
      try {
        const r = await fetch('/api/insight', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(gather()) });
        if (!r.ok) return;                  // 404 = switched off; stay hidden
        const o = await r.json();
        if (mine !== seq) return;           // a newer edit already superseded this one
        $('insightCard').hidden = false; render(o);
      } catch { /* advisory panel: never interrupt the review */ }
    }, 250);
  };
  document.addEventListener('input', e => { if (e.target.matches('input.v, #cgw, #cgd')) window.refreshInsight(); });
})();
